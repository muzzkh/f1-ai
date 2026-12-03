"""Data files for the static website (docs/data/*.json).

Each function turns loaded sessions into a plain JSON-ready dict. The site's
JavaScript does all the drawing; nothing here knows about presentation.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.ndimage import uniform_filter1d

from . import analysis as an
from . import data, track


def clean(obj):
    """Make a nested structure JSON-safe: NaN -> None, numpy -> Python."""
    if isinstance(obj, dict):
        return {str(k): clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [clean(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return [clean(v) for v in obj.tolist()]
    if isinstance(obj, (np.floating, float)):
        return None if not np.isfinite(obj) else float(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.bool_):
        return bool(obj)
    if obj is pd.NaT or obj is pd.NA:
        return None
    return obj


def r(a, n=1):
    return [None if not np.isfinite(v) else round(float(v), n) for v in a]


def styles(ses: data.Session) -> dict[str, dict]:
    """Team colour per driver; the second driver of each team is flagged so
    charts can dash their line (team-mates are never told apart by colour)."""
    seen: dict[str, int] = {}
    out = {}
    for _, d in ses.drivers.sort_values("DriverNumber").iterrows():
        k = seen.get(d["Team"], 0)
        seen[d["Team"]] = k + 1
        out[d["Driver"]] = {"code": d["Driver"], "name": d["FullName"], "team": d["Team"],
                            "color": d["TeamColor"], "second": k > 0, "number": int(d["DriverNumber"])}
    return out


def event_meta(ses: data.Session) -> dict:
    return {"year": ses.year, "round": ses.round, "name": ses.event_name, "circuit": ses.circuit,
            "country": ses.country, "date": ses.date_start.strftime("%d %b %Y"), "laps": ses.total_laps,
            "weather": an.weather_summary(ses)}


def track_payload(trk: dict, sectors=None, pit=None) -> dict:
    out = {"length": trk["length"], "step": round(trk["step"], 4), "x": r(trk["x"]), "y": r(trk["y"]),
           "z": r(trk["z"]), "sectors": r(sectors or []), "gps": trk.get("gps", True), "surveyed": trk.get("surveyed", True),
           "corners": [{"label": c["label"], "i": c["i"], "ax": round(c["ax"], 3), "ay": round(c["ay"], 3)}
                       for c in trk["corners"]]}
    if pit:
        out["pit"] = {"x": r(pit["x"]), "y": r(pit["y"])}
    return out


def lap_payload(ses: data.Session, lap: pd.DataFrame, on: dict, st: dict) -> dict:
    drv = lap.attrs["driver"]
    row = ses.laps[(ses.laps["Driver"] == drv) & (ses.laps["LapNumber"] == lap.attrs["lap_number"])].iloc[0]
    return {**st[drv], "lap": lap.attrs["lap_number"], "time": round(on["lap_time"], 3),
            "compound": lap.attrs["compound"], "tyre_life": lap.attrs["tyre_life"],
            "sector_times": [row["Sector1"], row["Sector2"], row["Sector3"]],
            "t": r(on["time"], 3), "speed": r(on["speed"], 0), "gear": [int(v) for v in on["gear"]],
            "throttle": r(on["throttle"], 0), "brake": [int(v > 0) for v in on["brake"]],
            "rpm": r(on["rpm"], 0), "g": r(on["g"], 2), "rpm_max": float(np.percentile(lap["RPM"], 99.5))}


def _sectors(ses, lap):
    row = ses.laps[(ses.laps["Driver"] == lap.attrs["driver"]) & (ses.laps["LapNumber"] == lap.attrs["lap_number"])].iloc[0]
    if pd.isna(row["Sector1"]) or pd.isna(row["Sector2"]):
        return None
    return float(row["Sector1"]), float(row["Sector2"])


def race_payload(race: data.Session) -> dict:
    res = an.results_frame(race)
    st = styles(race)
    laps = an.laps_frame(race)

    results = [
        {**st.get(x.Driver, {"code": x.Driver, "name": x.Name, "team": x.Team, "color": "#888888", "second": False}),
         "pos": x.Pos, "grid": x.Grid, "gap": x.Gap_s, "status": x.Status, "points": x.Points, "best": x.BestLap_s,
         "laps": x.Laps}
        for x in res.itertuples()
    ]

    # showcase lap: the fastest lap of the race, on the real circuit
    best = res.dropna(subset=["BestLap_s"]).sort_values("BestLap_s").iloc[0]
    lap = an.lap_telemetry(race, best["Driver"])
    trk = track.build_track(race, lap)
    on = track.lap_on_track(trk, lap, _sectors(race, lap))
    try:
        pit = track.pit_lane(race, trk)
    except data.DataError:
        pit = None

    # race story: position and gap to the leader at the end of every lap
    order = [d for d in data.driver_list(race) if d in st]
    pos = an.position_chart(race)
    lap_numbers = list(range(1, race.total_laps + 1))
    end = laps["LapStart"] + pd.to_timedelta(laps["LapTime"], unit="s")
    nxt = laps.groupby("Driver")["LapStart"].shift(-1)  # a lap with no start time ends when the next begins
    laps = laps.assign(End=end.fillna(nxt))
    ends = laps.pivot_table(index="LapNumber", columns="Driver", values="End", aggfunc="first")
    leader = ends.min(axis=1)
    times = laps.pivot_table(index="LapNumber", columns="Driver", values="LapTime", aggfunc="first")
    pitted = laps[laps["PitIn"]].groupby("Driver")["LapNumber"].apply(list).to_dict()
    story = []
    for d in order:
        p = pos[d].reindex(lap_numbers) if d in pos else pd.Series(np.nan, index=lap_numbers)
        gap = (ends[d] - leader).dt.total_seconds().reindex(lap_numbers) if d in ends else pd.Series(np.nan, index=lap_numbers)
        lap_t = times[d].reindex(lap_numbers) if d in times else pd.Series(np.nan, index=lap_numbers)
        story.append({"code": d, "pos": r(p.values, 0), "gap": r(gap.values, 2), "lap": r(lap_t.values, 3),
                      "pits": [int(x) for x in pitted.get(d, [])]})

    # neutralised periods, by lap
    status = laps.groupby("LapNumber")["TrackStatus"].agg(lambda s: s.mode().iloc[0] if len(s.mode()) else "GREEN")
    flags, cur = [], None
    for n in lap_numbers:
        k = status.get(n, "GREEN")
        if k != "GREEN" and cur and cur["kind"] == k and cur["to"] == n - 1:
            cur["to"] = n
        elif k != "GREEN":
            cur = {"kind": k, "from": n, "to": n}
            flags.append(cur)

    cl = an.clean_laps(laps)
    pace = an.race_pace(race)
    pace_rows = [
        {"code": x.Driver, "median": x.Median, "best": x.Best, "gap": x.GapToBest, "laps": int(x.Laps),
         "times": r(cl[cl["Driver"] == x.Driver]["LapTime"].values, 3)}
        for x in pace.itertuples() if x.Driver in st
    ]

    stint_rows = []
    for d, g in an.stints(race).groupby("Driver", sort=False):
        stint_rows.append({"code": d, "stints": [
            {"compound": s.Compound, "from": s.StartLap, "to": s.EndLap, "laps": s.Laps,
             "age": None if pd.isna(s.StartTyreLife) else int(s.StartTyreLife) - 1, "pace": s.MedianPace}
            for s in g.itertuples()]})

    # pit stops, quickest first: time stationary where the feed has it, else time in the pit lane
    pit_rows = []
    if len(race.pits):
        measure = "Stop" if race.pits["Stop"].notna().sum() >= 3 else "Lane"
        ok = race.pits.dropna(subset=[measure])
        ok = ok[(ok[measure] > 1.5) & (ok[measure] < 60)].sort_values(measure)
        pit_rows = [{"code": p.Driver, "lap": None if pd.isna(p.LapNumber) else int(p.LapNumber),
                     "seconds": round(float(getattr(p, measure)), 2), "measure": measure.lower()}
                    for p in ok.itertuples() if p.Driver in st]

    strategy: dict = {"available": False}
    if race.code == "R":
        try:
            model = an.fit_pace_model(race)
            sim = an.simulate_strategies(race, model)
            loss = an.pit_loss(race)
            strategy = {"available": True, "fuel_ms": model.fuel_effect * 1000, "fuel_fitted": model.fuel_fitted,
                        "r2": model.r2, "error": model.residual_std, "laps_used": model.n_laps,
                        "deg": model.degradation, "offset": model.compound_offset,
                        "reference": model.reference_compound, "pit_loss": loss["seconds"],
                        "stops_measured": loss["stops_measured"], "options": sim["strategies"][:6],
                        "winner": sim["winner"], "actual": sim["winner_actual"], "total_laps": sim["total_laps"]}
        except ValueError as exc:
            strategy = {"available": False, "reason": str(exc)}

    return clean({
        "event": event_meta(race), "drivers": st, "results": results,
        "track": track_payload(trk, on.get("sectors"), pit), "lap": lap_payload(race, lap, on, st),
        "story": {"laps": lap_numbers, "series": story, "flags": flags},
        "pace": pace_rows, "stints": stint_rows, "strategy": strategy, "pits": pit_rows,
    })


def duel_payload(quali: data.Session, a: str | None = None, b: str | None = None, mini: int = 25) -> dict:
    """Two laps on one circuit, point for point: the top two of the session by default."""
    drivers = data.driver_list(quali)
    a, b = a or drivers[0], b or drivers[1]
    st = styles(quali)
    la, lb = an.lap_telemetry(quali, a), an.lap_telemetry(quali, b)
    trk = track.build_track(quali, la)
    oa = track.lap_on_track(trk, la, _sectors(quali, la))
    ob = track.lap_on_track(trk, lb, _sectors(quali, lb))
    n, ds = len(trk["x"]), trk["step"]

    # gap: B's elapsed time minus A's at the same point; positive = A ahead.
    # Timestamps jitter by ~0.1 s, so average over ~150 m and pin the end to
    # the official lap-time difference.
    raw = uniform_filter1d(ob["time"] - oa["time"], size=max(3, int(150 / ds)), mode="nearest")
    official = ob["lap_time"] - oa["lap_time"]
    frac = np.arange(n) / (n - 1)
    delta = raw - raw[0] * (1 - frac) + (official - raw[-1]) * frac

    half = int(round(75 / ds))
    corners = []
    for c in trk["corners"]:
        lo, hi = max(0, c["i"] - half), min(n - 1, c["i"] + half)
        corners.append({"label": c["label"], "i": c["i"], "from": lo, "to": hi,
                        "min_a": float(oa["speed"][lo:hi + 1].min()), "min_b": float(ob["speed"][lo:hi + 1].min()),
                        "gain_a": float(delta[hi] - delta[lo])})
    edges = np.linspace(0, n - 1, mini + 1).round().astype(int)
    minis = [{"from": int(edges[i]), "to": int(edges[i + 1]), "gain_a": float(delta[edges[i + 1]] - delta[edges[i]])}
             for i in range(mini)]

    def side(lap, on):
        p = lap_payload(quali, lap, on, st)
        p.update(line_x=r(on["line_x"]), line_y=r(on["line_y"]), top=float(on["speed"].max()),
                 full_throttle=float((on["throttle"] >= 98).mean() * 100), braking=float((on["brake"] > 0).mean() * 100))
        return p

    return clean({"event": event_meta(quali), "session": quali.name,
                  "track": track_payload(trk, oa.get("sectors")), "a": side(la, oa), "b": side(lb, ob),
                  "delta": r(delta, 3), "gap": round(float(official), 3), "corners": corners, "minis": minis})


def season_payload(year: int, built: set[int], colors: dict[str, str] | None = None) -> dict:
    """Calendar with circuit shapes, championship progression and standings."""
    sched = data.schedule(year)
    done = set(data.completed_events(year)["RoundNumber"])
    winners = data.season_winners(year)
    colors = colors or {}
    rounds = []
    for ev in sched.itertuples():
        shape = track.outline(ev.CircuitKey, year)
        rounds.append({
            "round": int(ev.RoundNumber), "name": ev.EventName, "circuit": ev.Circuit, "country": ev.Country,
            "date": ev.EventDate.strftime("%d %b"), "start": ev.RaceStart.isoformat(), "done": int(ev.RoundNumber) in done,
            "built": int(ev.RoundNumber) in built, "sprint": "S" in ev.Sessions,
            "winner": winners.get(int(ev.RoundNumber)),
            "outline": None if shape is None else {"x": r(shape["x"], 0), "y": r(shape["y"], 0),
                                                    "km": round(shape["length"] / 1000, 2)},
        })

    table: dict[str, dict] = {}
    last = max(done) if done else 0
    for rnd in range(1, last + 1):
        for row in data.standings_after(year, rnd):
            d = table.setdefault(row["code"], {"code": row["code"], "name": row["driver"], "team": row["team"],
                                               "points": [None] * last})
            d["points"][rnd - 1] = row["points"]
            d["team"] = row["team"]
    for d in table.values():  # a driver absent from an early table had no points yet
        filled, prev = [], 0.0
        for p in d["points"]:
            prev = prev if p is None else p
            filled.append(prev)
        d["points"] = filled
        d["color"] = colors.get(d["code"], "#888888")
    drivers = sorted(table.values(), key=lambda d: -d["points"][-1] if d["points"] else 0)
    final = data.standings(year)
    return clean({"year": year, "last_round": last, "rounds": rounds, "drivers": drivers,
                  "constructors": final["constructors"]})


def _deltas(values: np.ndarray) -> list[int]:
    """First value then successive differences: small numbers compress well."""
    v = np.round(values).astype(int)
    return [int(v[0])] + np.diff(v).astype(int).tolist()


def replay_payload(race: data.Session, hz: float = 2.0) -> dict:
    """Every car's position through the whole race, for the replay.

    Positions are in the circuit's display frame, whole metres, sampled
    `hz` times a second and delta-encoded. Times are seconds from the start.
    """
    laps = race.laps
    lap1 = laps[laps["LapNumber"] == 1].set_index("Driver")["LapTime"]
    lap2 = laps[laps["LapNumber"] == 2].set_index("Driver")["LapStart"]
    starts = (lap2 - pd.to_timedelta(lap1, unit="s")).dropna()
    if starts.empty:
        raise ValueError("Cannot place the start of this race in time.")
    t0 = starts.min()
    end = laps["LapStart"] + pd.to_timedelta(laps["LapTime"], unit="s")
    nxt = laps.groupby("Driver")["LapStart"].shift(-1)
    laps = laps.assign(End=end.fillna(nxt))
    duration = float((laps["End"].max() - t0).total_seconds()) + 15.0
    grid = np.arange(0.0, duration, 1.0 / hz)
    rot = float(data.circuit_info(race).get("rotation", 0.0))

    cars, lap_ends = [], {}
    for code in data.driver_list(race):
        row = race.drivers[race.drivers["Driver"] == code]
        if row.empty:
            continue
        loc = data.location(race, int(row.iloc[0]["DriverNumber"]))
        if len(loc) < 100:
            continue
        tt = (loc["date"] - t0).dt.total_seconds().values
        x, y = track.rotate(loc["X"].values, loc["Y"].values, rot)
        cars.append({"code": code, "x": _deltas(np.interp(grid, tt, x)), "y": _deltas(np.interp(grid, tt, y)),
                     "last": round(float(min(tt.max(), duration)), 1)})
        ends = laps[laps["Driver"] == code].sort_values("LapNumber")["End"]
        lap_ends[code] = r((ends - t0).dt.total_seconds().dropna().values, 1)
    if len(cars) < 2:
        raise ValueError("No position data was recorded for this race.")

    flags = [{"kind": k, "from": round(max(0.0, (a - t0).total_seconds()), 1),
              "to": round(min(duration, (b - t0).total_seconds()), 1)}
             for a, b, k in data.neutralised(race) if (b - t0).total_seconds() > 0 and (a - t0).total_seconds() < duration]
    numbers = dict(zip(race.drivers["DriverNumber"].astype(int), race.drivers["Driver"]))
    passes = [{"t": round(float((o.date - t0).total_seconds()), 1), "by": numbers.get(o.by), "on": numbers.get(o.on),
               "pos": None if pd.isna(o.position) else int(o.position)}
              for o in data.overtakes(race).itertuples()
              if numbers.get(o.by) and numbers.get(o.on) and 0 <= (o.date - t0).total_seconds() <= duration]
    return clean({"hz": hz, "duration": round(duration, 1), "samples": len(grid), "cars": cars,
                  "lap_ends": lap_ends, "flags": flags, "overtakes": passes})


def video_payload(ses: data.Session, driver: str, assets, seconds: float = 24.0,
                  size: tuple[int, int] = (960, 540)) -> dict:
    """Run the video round trip on a real lap and export it for the video lab.

    The clip is a view from the car of the real circuit with the instrument
    cluster, written as WebM so browsers can play it. The reader then reads
    that same file, and its readings are exported next to the telemetry the
    clip was drawn from.
    """
    import cv2

    from . import video
    from .video import cluster, render, scene

    lap = an.lap_telemetry(ses, driver)
    trk = track.build_track(ses, lap)
    on = track.lap_on_track(trk, lap, _sectors(ses, lap))
    st = styles(ses)[lap.attrs["driver"]]
    assets.mkdir(parents=True, exist_ok=True)
    clip = assets / "onboard.webm"
    code, number = lap.attrs["driver"], lap.attrs["lap_number"]
    info = video.render_onboard(
        lap, clip, cluster.NAME, max_seconds=seconds, size=size,
        scene=lambda w, h: scene.TrackScene(trk, on, w, h, st["color"]),
        caption=f"{code}  {ses.event_name} {ses.year}  {ses.name}  lap {number}")
    read = video.extract_telemetry(clip, cluster.NAME)
    acc = video.accuracy(read, lap)
    truth = render.frame_values(lap, info["fps"], seconds)
    cv2.imwrite(str(assets / "onboard-poster.jpg"), video.grab_frame(clip, min(6.0, seconds / 2)), [cv2.IMWRITE_JPEG_QUALITY, 82])

    def col(df, name, n=0):
        return r(df[name].values, n) if name in df else []

    return clean({
        "event": event_meta(ses), "session": ses.name, "driver": st,
        "lap": number, "lap_time": lap.attrs["lap_time"],
        "clip": {"src": "assets/onboard.webm", "poster": "assets/onboard-poster.jpg", "fps": info["fps"],
                 "frames": info["frames"], "seconds": info["duration_s"], "size": info["size"],
                 "kb": clip.stat().st_size // 1024},
        "regions": cluster.profile()["elements"], "accuracy": acc, "track": track_payload(trk, on.get("sectors")),
        "t": r(read["Time"].values, 2),
        "read": {"speed": col(read, "Speed"), "gear": col(read, "nGear"), "throttle": col(read, "Throttle"),
                 "brake": col(read, "Brake"), "rpm": col(read, "RPM"), "distance": col(read, "Distance", 1),
                 "g": col(read, "LongG", 2)},
        "truth": {"speed": col(truth, "Speed"), "gear": col(truth, "nGear"), "throttle": col(truth, "Throttle"),
                  "brake": col(truth, "Brake"), "rpm": col(truth, "RPM")},
        "rpm_max": float(np.percentile(lap["RPM"], 99.5)),
    })


def about_payload() -> dict:
    """The MCP tools, for the about page."""
    import asyncio

    from . import mcp_server

    tools = asyncio.run(mcp_server.mcp.list_tools())
    return {"tools": [{"name": t.name, "about": " ".join((t.description or "").split())} for t in tools]}


def laps_payload(quali: data.Session) -> dict:
    """Every driver's fastest lap of a session on one circuit, plus the
    classification, so any two drivers can be compared on the lap duel page."""
    st = styles(quali)
    trk, drivers = None, []
    for code in data.driver_list(quali):
        try:
            lap = an.lap_telemetry(quali, code)
        except data.DataError:
            continue
        if trk is None:
            try:
                trk = track.build_track(quali, lap)
                first_sectors = _sectors(quali, lap)
            except track.TrackError:
                continue
        on = track.lap_on_track(trk, lap, _sectors(quali, lap))
        row = lap_payload(quali, lap, on, st)
        row.update(line_x=r(on["line_x"]), line_y=r(on["line_y"]), top=float(on["speed"].max()),
                   full_throttle=float((on["throttle"] >= 98).mean() * 100), braking=float((on["brake"] > 0).mean() * 100))
        drivers.append(row)
    if trk is None or len(drivers) < 2:
        raise ValueError("Fewer than two laps with telemetry in this session.")
    first = an.lap_telemetry(quali, drivers[0]["code"])
    sectors = track.lap_on_track(trk, first, first_sectors).get("sectors")
    res = an.results_frame(quali)
    order = [{"pos": x.Pos, "code": x.Driver, "q1": getattr(x, "Q1_s", None), "q2": getattr(x, "Q2_s", None),
              "q3": getattr(x, "Q3_s", None), "best": x.BestLap_s} for x in res.itertuples() if x.Driver in st]
    return clean({"event": event_meta(quali), "session": quali.name, "track": track_payload(trk, sectors),
                  "drivers": drivers, "styles": st, "results": order})


def drivers_payload(races: list[dict], season: dict) -> dict:
    """Season form for every driver and team-mate head-to-heads, worked out
    from the race files already built (no new downloads)."""
    races = sorted(races, key=lambda p: p["event"]["round"])
    official = {d["code"]: d["points"][-1] if d["points"] else 0 for d in season["drivers"]}
    info: dict[str, dict] = {}
    for p in races:
        rnd = p["event"]["round"]
        pace = {x["code"]: x["median"] for x in p["pace"]}
        for res in p["results"]:
            d = info.setdefault(res["code"], {"code": res["code"], "results": []})
            d.update(name=res["name"], team=res["team"], color=res["color"], number=p["drivers"].get(res["code"], {}).get("number"))
            d["results"].append({"round": rnd, "pos": res["pos"], "grid": res["grid"], "points": res["points"] or 0,
                                 "status": res["status"], "pace": pace.get(res["code"])})

    def mean(vals):
        vals = [v for v in vals if v is not None]
        return round(sum(vals) / len(vals), 2) if vals else None

    for d in info.values():
        rs = d["results"]
        finishes = [x["pos"] for x in rs if x["pos"]]
        d.update(
            points=official.get(d["code"], sum(x["points"] for x in rs)), starts=len(rs),
            wins=sum(1 for v in finishes if v == 1), podiums=sum(1 for v in finishes if v <= 3),
            best=min(finishes) if finishes else None, avg_grid=mean([x["grid"] for x in rs]),
            avg_finish=mean(finishes),
            gained=sum(x["grid"] - x["pos"] for x in rs if x["grid"] and x["pos"]))

    teams: dict[str, list] = {}
    for d in info.values():
        teams.setdefault(d["team"], []).append(d)
    out = []
    for team, members in teams.items():
        members.sort(key=lambda d: (-d["starts"], -d["points"]))
        a, b = (members + [None])[:2]
        h2h = None
        if b:
            ra = {x["round"]: x for x in a["results"]}
            rb = {x["round"]: x for x in b["results"]}
            both = sorted(set(ra) & set(rb))

            def score(key):
                pairs = [(ra[n][key], rb[n][key]) for n in both if ra[n][key] and rb[n][key]]
                return [sum(1 for x, y in pairs if x < y), sum(1 for x, y in pairs if y < x)]

            gaps = [ra[n]["pace"] - rb[n]["pace"] for n in both if ra[n]["pace"] and rb[n]["pace"]]
            h2h = {"a": a["code"], "b": b["code"], "rounds": len(both), "race": score("pos"), "grid": score("grid"),
                   "pace_gap": round(float(np.median(gaps)), 3) if gaps else None, "pace_rounds": len(gaps)}
        members.sort(key=lambda d: -d["points"])
        out.append({"team": team, "color": members[0]["color"], "points": sum(d["points"] for d in members),
                    "drivers": members, "h2h": h2h})
    table = {t["team"]: t["points"] for t in season.get("constructors", [])}
    out.sort(key=lambda t: -t["points"])
    return clean({"year": season["year"], "rounds": [{"round": p["event"]["round"], "name": p["event"]["name"]} for p in races],
                  "teams": out, "constructors": table})


_TYRE = {"SOFT": "softs", "MEDIUM": "mediums", "HARD": "hards", "INTERMEDIATE": "intermediates", "WET": "wets"}


def _notice(message: str) -> str | None:
    """A race-control notice about a car, in plain words. None if it is not one worth showing."""
    import re

    m = message.upper()
    hit = re.search(r"TIME ([\d:.]+) DELETED - TRACK LIMITS AT TURN (\d+)", m)
    if hit:
        return f"Lap time {hit.group(1)} deleted for track limits at turn {hit.group(2)}"
    hit = re.search(r"(\d+) SECOND TIME PENALTY", m)
    if hit:
        return f"{hit.group(1)}-second time penalty"
    for key, text in (("DRIVE THROUGH PENALTY", "Drive-through penalty"), ("STOP/GO PENALTY", "Stop-go penalty"),
                      ("BLACK AND WHITE FLAG", "Black-and-white warning flag"), ("NO FURTHER", "Stewards: no further action"),
                      ("UNDER INVESTIGATION", "Placed under investigation")):
        if key in m:
            return text
    hit = re.search(r"NOTED - ([A-Z /-]+)", m)
    if hit:
        return "Noted by race control: " + hit.group(1).strip(" -").lower()
    return None


def engineer_payload(race: data.Session, transcripts: dict[str, str] | None = None) -> dict:
    """Each driver's race as their engineer would log it: the radio messages
    that were broadcast (as recordings; the feed has no transcripts), pit
    stops and what they were trying to do, passes, safety cars and
    race-control notices, each with the situation at that moment.

    The strategy readings (undercut, covering a rival) are inferred from
    timing data, not taken from the teams.

    `transcripts` maps a recording's URL to its automatic transcript (see
    `radio.py`): "" means the model could not make the clip out.
    """
    import re

    st = styles(race)
    res = an.results_frame(race)
    laps = an.laps_frame(race)
    end = laps["LapStart"] + pd.to_timedelta(laps["LapTime"], unit="s")
    laps = laps.assign(End=end.fillna(laps.groupby("Driver")["LapStart"].shift(-1)))
    lap1 = laps[laps["LapNumber"] == 1].set_index("Driver")["LapTime"]
    lap2 = laps[laps["LapNumber"] == 2].set_index("Driver")["LapStart"]
    starts = (lap2 - pd.to_timedelta(lap1, unit="s")).dropna()
    if starts.empty:
        raise ValueError("Cannot place the start of this race in time.")
    t0 = starts.min()
    ends = laps.pivot_table(index="LapNumber", columns="Driver", values="End", aggfunc="first")
    pos = an.position_chart(race)
    total = race.total_laps
    by_driver = {d: g.set_index("LapNumber") for d, g in laps.groupby("Driver")}
    stint_rows = {d: list(g.itertuples()) for d, g in an.stints(race).groupby("Driver")}
    pit_laps = {d: sorted(int(x) for x in g.index[g["PitIn"]]) for d, g in by_driver.items()}
    stop_time = {(p.Driver, int(p.LapNumber)): p for p in race.pits.itertuples() if not pd.isna(p.LapNumber)}
    neutral = []  # (first lap, last lap, kind)
    status = laps.groupby("LapNumber")["TrackStatus"].agg(lambda x: x.mode().iloc[0] if len(x.mode()) else "GREEN")
    for n in range(1, total + 1):
        k = status.get(n, "GREEN")
        if k != "GREEN" and neutral and neutral[-1][2] == k and neutral[-1][1] == n - 1:
            neutral[-1][1] = n
        elif k != "GREEN":
            neutral.append([n, n, k])

    def place(d, n):
        """Position at the end of lap n (grid before the start)."""
        if n <= 0:
            row = res[res["Driver"] == d]
            return None if row.empty or pd.isna(row.iloc[0]["Grid"]) else int(row.iloc[0]["Grid"])
        if d in pos and n in pos.index and pd.notna(pos.at[n, d]):
            return int(pos.at[n, d])
        return None

    def lap_at(d, when):
        col = ends[d].dropna() if d in ends else pd.Series(dtype="datetime64[ns, UTC]")
        return int((col <= when).sum()) + 1

    def situation(d, n):
        """Where the driver stood going into lap n."""
        out = {"pos": place(d, n - 1)}
        if d in by_driver and n in by_driver[d].index:
            row = by_driver[d].loc[n]
            if row["Compound"] in _TYRE:
                out["tyre"], out["age"] = row["Compound"], None if pd.isna(row["TyreLife"]) else int(row["TyreLife"])
        p = out["pos"]
        if p and p > 1 and n - 1 in pos.index:
            ahead = [c for c in pos.columns if pd.notna(pos.at[n - 1, c]) and int(pos.at[n - 1, c]) == p - 1]
            if ahead and d in ends and ahead[0] in ends and pd.notna(ends.at[n - 1, d]) and pd.notna(ends.at[n - 1, ahead[0]]):
                gap = (ends.at[n - 1, d] - ends.at[n - 1, ahead[0]]).total_seconds()
                if 0 <= gap < 120:
                    out["ahead"], out["gap"] = ahead[0], round(gap, 1)
        return out

    def rival(d, n, offset):
        p = place(d, n)
        if not p or n not in pos.index:
            return None
        hit = [c for c in pos.columns if pd.notna(pos.at[n, c]) and int(pos.at[n, c]) == p + offset]
        return hit[0] if hit else None

    def ahead_of(d, other, n):
        a, b = place(d, min(n, total)), place(other, min(n, total))
        return None if a is None or b is None else a < b

    radio = data.team_radio(race)
    passes = data.overtakes(race)
    numbers = dict(zip(race.drivers["DriverNumber"].astype(int), race.drivers["Driver"]))
    rc = race.race_control.copy()
    if len(rc):
        rc["date"] = pd.to_datetime(rc["date"], utc=True, format="ISO8601")

    drivers = []
    for d in data.driver_list(race):
        if d not in st or d not in by_driver:
            continue
        ev = []

        def add(n, kind, title, detail="", when=None, **extra):
            ev.append({"lap": int(n), "t": None if when is None else round(float((when - t0).total_seconds()), 1),
                       "kind": kind, "title": title, "detail": detail, **situation(d, max(1, int(n))), **extra})

        row = res[res["Driver"] == d].iloc[0]
        stints_d = stint_rows.get(d, [])
        if stints_d:
            first = stints_d[0]
            fresh = "new" if not first.StartTyreLife or first.StartTyreLife <= 1 else f"{int(first.StartTyreLife - 1)} lap{'' if int(first.StartTyreLife - 1) == 1 else 's'} old"
            add(0, "start", f"Started P{place(d, 0) or '-'} on {_TYRE.get(first.Compound, 'unknown tyres')}", f"A {fresh} set.")

        g0, p1 = place(d, 0), place(d, 1)
        if g0 and p1 and g0 != p1:
            k = abs(g0 - p1)
            add(1, "pass" if p1 < g0 else "lost", f"{'Gained' if p1 < g0 else 'Lost'} {k} place{'s' if k > 1 else ''} on the first lap",
                f"P{g0} on the grid, P{p1} at the end of lap 1.")

        # pit stops: what changed, what it cost, and what it was up against
        for a, b in zip(stints_d, stints_d[1:]):
            n = int(a.EndLap)
            before, after = place(d, n - 1), place(d, min(n + 2, total))
            parts = [f"From {_TYRE.get(a.Compound, 'the old set')} after {int(a.Laps)} lap{'' if int(a.Laps) == 1 else 's'} to "
                     f"{'new' if not b.StartTyreLife or b.StartTyreLife <= 1 else 'used'} {_TYRE.get(b.Compound, 'tyres')}."]
            stop = stop_time.get((d, n))
            if stop is not None and pd.notna(stop.Stop):
                parts.append(f"Stationary for {stop.Stop:.1f} s.")
            elif stop is not None and pd.notna(stop.Lane):
                parts.append(f"{stop.Lane:.1f} s in the pit lane.")
            calm = next((k for lo, hi, k in neutral if lo <= n <= hi or lo <= n + 1 <= hi), None)
            if calm:
                parts.append({"SC": "Taken under the safety car, when a stop costs far less time.",
                              "VSC": "Taken under the virtual safety car, when a stop costs less time.",
                              "RED": "Taken around the red flag."}[calm])
            reads = []
            front, back = rival(d, n - 1, -1), rival(d, n - 1, 1)
            if front and not calm:
                theirs = pit_laps.get(front, [])
                later = [x for x in theirs if n < x <= n + 4]
                earlier = [x for x in theirs if n - 4 <= x < n]
                if later:
                    won = ahead_of(d, front, later[0] + 2)
                    k = later[0] - n
                    reads.append(f"Stopped {k} lap{'s' if k > 1 else ''} before {front}, the car ahead: "
                                 + ("the undercut worked and they came out in front." if won else "the undercut did not come off." if won is False else "the result is unclear."))
                elif earlier:
                    won = ahead_of(d, front, n + 2)
                    k = n - earlier[-1]
                    reads.append(f"Stayed out {k} lap{'s' if k > 1 else ''} longer than {front}, the car ahead: "
                                 + ("came out in front (an overcut)." if won else "still behind after the stops." if won is False else "the result is unclear."))
            if back and not calm:
                earlier = [x for x in pit_laps.get(back, []) if n - 4 <= x < n]
                if earlier:
                    kept = ahead_of(d, back, n + 2)
                    k = n - earlier[-1]
                    reads.append(f"Covering {back}, who had stopped {k} lap{'s' if k > 1 else ''} earlier from behind: "
                                 + ("kept the place." if kept else "lost the place to the undercut." if kept is False else "the result is unclear."))
            if before and after:
                parts.append(f"P{before} before the stop, P{after} two laps after it.")
            when = by_driver[d].loc[n, "End"] if n in by_driver[d].index else None
            add(n, "pit", f"Pit stop: {_TYRE.get(b.Compound, 'tyres')}", " ".join(parts + reads),
                when if pd.notna(when) else None, reads=reads)

        # safety cars the driver did not use
        for lo, hi, kind in neutral:
            if kind in ("SC", "VSC") and not any(lo <= x <= hi for x in pit_laps.get(d, [])) and place(d, lo - 1):
                name = "safety car" if kind == "SC" else "virtual safety car"
                add(lo, "flag", f"Stayed out under the {name}", f"Laps {lo} to {hi}. Others used it for a cheaper stop; this car kept track position.")

        # passes, ignoring the reshuffles of a pit stop
        def pitting(code, n):
            return any(x in (n, n - 1) for x in pit_laps.get(code, []))

        seen = set()
        for o in passes.itertuples():
            by, on = numbers.get(o.by), numbers.get(o.on)
            if d not in (by, on) or not by or not on:
                continue
            n = lap_at(d, o.date)
            other = on if by == d else by
            if n <= 1 or n > total or pitting(by, n) or pitting(on, n) or (other, n, by == d) in seen:
                continue
            seen.add((other, n, by == d))
            spot = "" if pd.isna(o.position) else f" for P{int(o.position)}"
            add(n, "pass" if by == d else "lost", f"Passed {other}{spot}" if by == d else f"Passed by {other}", "", o.date, other=other)

        # race-control notices about this car
        for m in rc.itertuples() if len(rc) else []:
            text = str(m.message)
            if f"({d})" not in text:
                continue
            words = _notice(text)
            if words and (m.date - t0).total_seconds() > -60:
                others = [c for c in re.findall(r"\(([A-Z]{3})\)", text) if c != d]
                add(lap_at(d, m.date), "control", words, f"With {' and '.join(others)}." if others else "", m.date)

        # radio that was broadcast
        mine = radio[radio["Driver"] == d]
        for m in mine.itertuples():
            n = lap_at(d, m.date)
            if (m.date - t0).total_seconds() < -900 or n > total + 1:
                continue  # long before the start, or well after the flag
            add(min(n, total), "radio", "Team radio", "", m.date, url=m.url, after=n > total,
                text=None if transcripts is None else transcripts.get(m.url))

        if pd.notna(row["Pos"]):
            gap = "" if pd.isna(row.get("Gap_s")) or not row.get("Gap_s") else f" {float(row['Gap_s']):.1f} s behind the winner."
            add(total + 1, "finish", f"Finished P{int(row['Pos'])}", f"From P{place(d, 0) or '-'} on the grid.{gap}")
        else:
            last = int(by_driver[d].index.max())
            add(last + 1, "finish", f"Did not finish ({row['Status']})", f"Stopped after {last} lap{'s' if last != 1 else ''}.")

        order = {"start": 0, "flag": 1, "pit": 2, "control": 3, "pass": 4, "lost": 4, "radio": 5, "finish": 9}
        ev.sort(key=lambda e: (e["lap"], e["t"] if e["t"] is not None else -1, order[e["kind"]]))
        best = by_driver[d]["LapTime"].where(by_driver[d]["IsAccurate"]).idxmin() if by_driver[d]["IsAccurate"].any() else None
        drivers.append({
            **st[d], "grid": place(d, 0), "pos": row["Pos"], "status": row["Status"], "points": row["Points"],
            "radio": int(len([e for e in ev if e["kind"] == "radio"])), "stops": len(pit_laps.get(d, [])),
            "best_lap": None if best is None else {"lap": int(best), "time": float(by_driver[d].at[best, "LapTime"])},
            "places": [place(d, n) for n in range(0, total + 1)],
            "stints": [{"compound": s.Compound, "from": s.StartLap, "to": s.EndLap, "laps": s.Laps} for s in stints_d],
            "events": ev,
        })
    return clean({"event": event_meta(race), "laps": total,
                  "neutral": [{"from": lo, "to": hi, "kind": k} for lo, hi, k in neutral], "drivers": drivers})
