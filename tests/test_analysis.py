"""Offline tests: a made-up race with known parameters that the analysis must recover."""

import numpy as np
import pandas as pd
import pytest

from f1ai import analysis as an
from f1ai.data import Session

FUEL = -0.05
DEG = {"MEDIUM": 0.09, "HARD": 0.04}
OFFSET = {"MEDIUM": -0.5, "HARD": 0.0}
PIT_LOSS = 21.0
TOTAL = 56


def make_race(seed: int = 0) -> Session:
    rng = np.random.default_rng(seed)
    names = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF"]
    base = {n: 90.0 + 0.15 * i for i, n in enumerate(names)}
    plans = [(["MEDIUM", "HARD"], [20]), (["HARD", "MEDIUM"], [34]), (["MEDIUM", "HARD"], [24]),
             (["MEDIUM", "HARD", "MEDIUM"], [15, 40]), (["HARD", "MEDIUM"], [30]), (["MEDIUM", "HARD"], [18])]
    rows = []
    t0 = pd.Timestamp("2025-06-01T13:00:00Z")
    for num, (name, (comps, stops)) in enumerate(zip(names, plans), start=1):
        clock, stint, age = t0, 1, 0
        for lap in range(1, TOTAL + 1):
            comp = comps[stint - 1]
            age += 1
            t = base[name] + OFFSET[comp] + DEG[comp] * age + FUEL * lap + rng.normal(0, 0.12)
            pit_in, pit_out = lap in stops, (lap - 1) in stops
            if lap == 1:
                t += 6.0
            if pit_in:
                t += PIT_LOSS * 0.55
            if pit_out:
                t += PIT_LOSS * 0.45
            rows.append({"DriverNumber": num, "Driver": name, "Team": f"Team {(num + 1) // 2}", "LapNumber": lap,
                         "LapTime": t, "Sector1": t * 0.3, "Sector2": t * 0.4, "Sector3": t * 0.3, "SpeedTrap": 320.0,
                         "PitOut": pit_out, "PitIn": pit_in, "LapStart": clock, "Compound": comp, "Stint": stint,
                         "TyreLife": age, "FreshTyre": True, "TrackStatus": "GREEN", "Position": num,
                         "IsAccurate": lap > 1 and not pit_out})
            clock += pd.Timedelta(seconds=t)
            if pit_in:
                stint, age = stint + 1, 0
    laps = pd.DataFrame(rows)
    drivers = pd.DataFrame({"DriverNumber": range(1, 7), "Driver": names, "FullName": names,
                            "Team": [f"Team {(i + 1) // 2}" for i in range(1, 7)], "TeamColor": ["#888888"] * 6})
    results = pd.DataFrame({"Pos": range(1, 7), "Driver": names, "Name": names, "Team": drivers["Team"],
                            "Grid": range(1, 7), "Laps": TOTAL, "Status": "Finished", "Gap_s": 0.0, "Points": 0,
                            "BestLap_s": laps.groupby("Driver")["LapTime"].min().reindex(names).values})
    return Session(year=2025, round=1, event_name="Test Grand Prix", name="Race", code="R", session_key=1,
                   meeting_key=1, circuit_key=None, circuit="Nowhere", country="Nowhere", date_start=t0,
                   date_end=t0 + pd.Timedelta(hours=2), drivers=drivers, laps=laps, results=results,
                   weather=pd.DataFrame(), race_control=pd.DataFrame(), total_laps=TOTAL)


@pytest.fixture(scope="module")
def race() -> Session:
    return make_race()


def test_clean_laps_drop_pit_and_first_lap(race):
    clean = an.clean_laps(an.laps_frame(race))
    assert not clean["PitIn"].any() and not clean["PitOut"].any()
    assert (clean["LapNumber"] > 1).all()


def test_pace_model_recovers_known_parameters(race):
    m = an.fit_pace_model(race)
    assert m.fuel_fitted
    assert m.fuel_effect == pytest.approx(FUEL, abs=0.01)
    assert m.degradation["MEDIUM"] == pytest.approx(DEG["MEDIUM"], abs=0.015)
    assert m.degradation["HARD"] == pytest.approx(DEG["HARD"], abs=0.015)
    assert m.compound_offset["MEDIUM"] - m.compound_offset["HARD"] == pytest.approx(-0.5, abs=0.2)
    assert m.r2 > 0.9
    assert min(m.driver_base, key=m.driver_base.get) == "AAA"


def test_pit_loss_is_measured(race):
    loss = an.pit_loss(race)
    assert loss["measured"]
    assert loss["seconds"] == pytest.approx(PIT_LOSS, abs=0.6)


def test_race_pace_orders_drivers(race):
    pace = an.race_pace(race)
    assert pace.iloc[0]["GapToBest"] == 0
    assert set(pace["Driver"]) == set(race.drivers["Driver"])


def test_stints_match_plans(race):
    st = an.stints(race)
    ddd = st[st["Driver"] == "DDD"]
    assert ddd["Compound"].tolist() == ["MEDIUM", "HARD", "MEDIUM"]
    assert ddd["Laps"].tolist() == [15, 25, 16]


def test_strategy_simulation_is_consistent(race):
    sim = an.simulate_strategies(race)
    best = sim["strategies"][0]
    assert best["gap_to_best_s"] == 0
    assert sum(best["stint_laps"]) == TOTAL
    assert len(set(best["compounds"])) >= 2
    gaps = [s["gap_to_best_s"] for s in sim["strategies"]]
    assert gaps == sorted(gaps)


def test_projection_onto_path():
    s = np.linspace(0, 1000, 201)
    x, y = s.copy(), np.zeros_like(s)
    out = an._project_onto_path(np.array([102.0, 498.0]), np.array([3.0, -2.0]), x, y, s)
    assert out == pytest.approx([102.0, 498.0], abs=1e-6)


def test_format_laptime():
    assert an.format_laptime(87.47) == "1:27.470"
    assert an.format_laptime(float("nan")) == "-"


def test_drivers_page_head_to_head():
    from f1ai import sitedata

    def race(rnd, rows, pace):
        return {"event": {"round": rnd, "name": f"Race {rnd}"},
                "drivers": {r[0]: {"number": i} for i, r in enumerate(rows, start=1)},
                "results": [{"code": c, "name": c, "team": t, "color": "#111111", "pos": p, "grid": g, "points": pts,
                             "status": "Finished" if p else "DNF"} for c, t, p, g, pts in rows],
                "pace": [{"code": c, "median": m} for c, m in pace.items()]}

    races = [
        race(1, [("AAA", "Red", 1, 2, 25), ("BBB", "Red", 2, 1, 18), ("CCC", "Blue", 3, 3, 15)], {"AAA": 90.0, "BBB": 90.4}),
        race(2, [("BBB", "Red", 1, 1, 25), ("AAA", "Red", None, 2, 0), ("CCC", "Blue", 2, 3, 18)], {"BBB": 91.0}),
        race(3, [("AAA", "Red", 1, 1, 25), ("BBB", "Red", 3, 2, 15), ("CCC", "Blue", 2, 3, 18)], {"AAA": 89.0, "BBB": 89.2}),
    ]
    season = {"year": 2025, "drivers": [{"code": "AAA", "points": [25, 25, 50]}, {"code": "BBB", "points": [18, 43, 58]}],
              "constructors": [{"team": "Red", "points": 108}]}
    out = sitedata.drivers_payload(races, season)
    red = next(t for t in out["teams"] if t["team"] == "Red")
    h = red["h2h"]
    a_first = h["a"] == "AAA"
    assert sorted([h["a"], h["b"]]) == ["AAA", "BBB"]
    assert h["grid"] == ([1, 2] if a_first else [2, 1])          # AAA started ahead once in three
    assert h["race"] == ([2, 0] if a_first else [0, 2])          # the retirement is not counted
    assert h["pace_gap"] == pytest.approx(-0.3 if a_first else 0.3, abs=1e-6) and h["pace_rounds"] == 2
    aaa = next(d for d in red["drivers"] if d["code"] == "AAA")
    assert (aaa["wins"], aaa["podiums"], aaa["starts"], aaa["points"]) == (2, 2, 3, 50)   # official points win over summed ones
    assert aaa["gained"] == 1 and aaa["avg_finish"] == 1.0
    assert out["teams"][0]["team"] == "Red" and out["constructors"]["Red"] == 108


def test_engineer_log(race, monkeypatch):
    from f1ai import data, sitedata

    start = race.laps["LapStart"].min()
    monkeypatch.setattr(data, "team_radio", lambda ses: pd.DataFrame(
        {"date": [start + pd.Timedelta(seconds=600)], "Driver": ["AAA"], "url": ["https://example.test/clip.mp3"]}))
    monkeypatch.setattr(data, "overtakes", lambda ses: pd.DataFrame(columns=["date", "by", "on", "position"]))
    out = sitedata.engineer_payload(race)
    log = {d["code"]: d for d in out["drivers"]}
    kinds = [e["kind"] for e in log["AAA"]["events"]]
    assert kinds[0] == "start" and kinds[-1] == "finish" and kinds.count("pit") == 1
    radio = next(e for e in log["AAA"]["events"] if e["kind"] == "radio")
    assert radio["url"].endswith("clip.mp3") and radio["lap"] == 7        # 600 s at about 90 s a lap
    assert radio["tyre"] == "MEDIUM" and radio["pos"] == 1                # the situation at that moment
    assert log["AAA"]["radio"] == 1 and log["BBB"]["radio"] == 0
    stop = next(e for e in log["AAA"]["events"] if e["kind"] == "pit")
    assert stop["lap"] == 20 and "mediums" in stop["detail"] and "hards" in stop["title"]
    assert [e["lap"] for e in log["DDD"]["events"] if e["kind"] == "pit"] == [15, 40]
    assert len(log["AAA"]["places"]) == TOTAL + 1


def test_race_control_notices_are_put_in_plain_words():
    from f1ai.sitedata import _notice

    assert _notice("CAR 44 (HAM) TIME 1:23.456 DELETED - TRACK LIMITS AT TURN 4 LAP 12 15:01:02") == \
        "Lap time 1:23.456 deleted for track limits at turn 4"
    assert _notice("FIA STEWARDS: 5 SECOND TIME PENALTY FOR CAR 1 (VER) - SPEEDING IN THE PIT LANE") == "5-second time penalty"
    assert _notice("INCIDENT INVOLVING CAR 12 (ANT) NOTED - UNSAFE RELEASE") == "Noted by race control: unsafe release"
    assert _notice("WAVED BLUE FLAG FOR CAR 44 (HAM) TIMED AT 15:01:47") is None


def test_radio_transcript_filtering():
    from f1ai import radio

    sure = {"text": " Box this lap, box. ", "avg_logprob": -0.3, "no_speech_prob": 0.05}
    noise = {"text": " something inaudible", "avg_logprob": -1.6, "no_speech_prob": 0.2}
    silent = {"text": " Thank you.", "avg_logprob": -0.4, "no_speech_prob": 0.9}
    assert radio.keep([sure, noise, silent]) == "Box this lap, box."      # only the confident segment survives
    assert radio.keep([noise, silent]) == ""                               # nothing sure enough: no transcript
    assert radio.keep([{"text": "Thank you.", "avg_logprob": -0.2, "no_speech_prob": 0.1}]) == ""   # a stock phrase over noise
    assert radio.transcribe_all([], {}) == {}
    assert radio.transcribe_all(["u1"], {"u1": "kept"}) == {"u1": "kept"}  # known transcripts are reused, no model needed
