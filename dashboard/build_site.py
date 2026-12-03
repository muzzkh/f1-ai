"""Build the data behind the static website.

The site itself (docs/*.html, docs/css, docs/js) is hand-written. This script
only writes docs/data/: one folder per race weekend plus the season file.
GitHub Pages serves docs/ as it is.

    python dashboard/build_site.py                 latest weekend (+ season)
    python dashboard/build_site.py --if-new        do nothing if already built
    python dashboard/build_site.py --round 12      one specific weekend
    python dashboard/build_site.py --all           every finished weekend not built yet
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from f1ai import data, sitedata  # noqa: E402
from f1ai.config import ROOT  # noqa: E402

MARKER = "build.json"  # which race weekend the built site shows


def write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    print(f"  {path.relative_to(path.parents[2]) if len(path.parents) > 2 else path}  {path.stat().st_size // 1024} KB")


def round_dir(out: Path, rnd: int) -> Path:
    return out / "data" / f"r{rnd:02d}"


TRANSCRIBE = True  # turned off by --no-transcripts


def engineer_log(race, folder: Path) -> dict:
    """The engineer's log, with radio transcripts when speech recognition is
    installed. Transcripts already on the site are reused, so only new clips
    are run through the model."""
    from f1ai import radio

    texts = None
    if TRANSCRIBE and radio.available():
        known = {}
        try:
            old = json.loads((folder / "engineer.json").read_text(encoding="utf-8"))
            known = {e["url"]: e["text"] for d in old["drivers"] for e in d["events"] if e.get("url") and e.get("text") is not None}
        except (OSError, json.JSONDecodeError, KeyError):
            pass
        again = os.environ.get("F1AI_RETRANSCRIBE") == "1"  # run every clip again (used to test the workflow)
        urls = data.team_radio(race)["url"].tolist()
        fresh = len([u for u in urls if again or u not in known])
        if fresh:
            print(f"  transcribing {fresh} radio clips")
        radio.errors.clear()
        texts = radio.transcribe_all(urls, {} if again else known)
        failed = len([u for u in dict.fromkeys(urls) if u not in texts])
        if failed:  # say so: a clip that fails is otherwise just a recording with no words
            why = max(set(radio.errors), key=radio.errors.count) if radio.errors else "no reason recorded"
            print(f"  {failed} of {len(set(urls))} radio clips could not be transcribed ({why})")
            if os.environ.get("GITHUB_ACTIONS"):
                print(f"::warning title=Team radio::{failed} clips could not be transcribed ({why})")
            if again and failed == len(set(urls)):
                raise SystemExit("speech recognition test failed: no clip could be transcribed")
        texts = {**known, **texts}  # a clip that failed this time keeps the transcript it already had
    return sitedata.engineer_payload(race, texts)


def is_current(out: Path) -> bool:
    """True when the built site already shows the latest finished race weekend."""
    try:
        built = json.loads((out / MARKER).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    year, rnd, _ = data.latest_completed_event()
    return (built.get("year"), built.get("round")) == (year, rnd) and (round_dir(out, rnd) / "race.json").exists()


def build_round(out: Path, year: int, rnd: int, replay: bool = True, laps: bool = True, only: str | None = None) -> dict:
    race = data.load_session(year, rnd, "R")
    print(f"{race.title}")
    folder = round_dir(out, race.round)
    if only == "engineer":  # just this one file, for a quick backfill
        write(folder / "engineer.json", engineer_log(race, folder))
        return sitedata.styles(race)
    write(folder / "race.json", sitedata.race_payload(race))
    try:
        quali = data.load_session(year, race.round, "Q")
        write(folder / "duel.json", sitedata.duel_payload(quali))
        if laps:
            write(folder / "laps.json", sitedata.laps_payload(quali))
    except (data.DataError, ValueError, RuntimeError) as exc:
        print(f"  no lap duel for this weekend: {exc}")
    try:
        write(folder / "engineer.json", engineer_log(race, folder))
    except (data.DataError, ValueError, RuntimeError) as exc:
        print(f"  no engineer log for this weekend: {exc}")
    if replay:
        try:
            write(folder / "replay.json", sitedata.replay_payload(race))
        except (data.DataError, ValueError, RuntimeError) as exc:
            print(f"  no replay for this weekend: {exc}")
    return sitedata.styles(race)


def build(out: Path, year: int | None, rounds: list[int] | None, everything: bool, repo_url: str,
          replay: bool = True, laps: bool = True, refresh: bool = False, only: str | None = None) -> None:
    latest_year, latest_round, _ = data.latest_completed_event()
    year = year or latest_year
    done = sorted(int(x) for x in data.completed_events(year)["RoundNumber"])
    if refresh:  # rebuild every weekend already on the site (after a change to what the files hold)
        rounds = [x for x in done if (round_dir(out, x) / "race.json").exists()]
        keep = {x for x in rounds if (round_dir(out, x) / "replay.json").exists()}
    elif everything:
        rounds = [x for x in done if not (round_dir(out, x) / "race.json").exists()]
    elif not rounds:
        rounds = [latest_round if year == latest_year else done[-1]]

    st: dict = {}
    for rnd in rounds:
        try:
            st = build_round(out, year, rnd, replay and (not refresh or rnd in keep), laps, only)
        except (data.DataError, ValueError, RuntimeError) as exc:
            print(f"  round {rnd} skipped: {exc}")

    built = {x for x in done if (round_dir(out, x) / "race.json").exists()}
    if not st and built:
        st = sitedata.styles(data.load_session(year, max(built), "R"))
    print("season")
    season = sitedata.season_payload(year, built, {k: v["color"] for k, v in st.items()})
    for x in season["rounds"]:  # a circuit with no survey borrows the shape traced for its race page
        if x["outline"] is None and x["built"]:
            trk = json.loads((round_dir(out, x["round"]) / "race.json").read_text(encoding="utf-8"))["track"]
            pick = slice(None, None, max(1, len(trk["x"]) // 180))
            x["outline"] = {"x": [round(v) for v in trk["x"][pick]], "y": [round(v) for v in trk["y"][pick]],
                            "km": round(trk["length"] / 1000, 2)}
    for x in season["rounds"]:  # which optional pages exist for each weekend
        x["replay"] = (round_dir(out, x["round"]) / "replay.json").exists()
        x["duel"] = (round_dir(out, x["round"]) / "duel.json").exists()
        x["laps"] = (round_dir(out, x["round"]) / "laps.json").exists()
        x["engineer"] = (round_dir(out, x["round"]) / "engineer.json").exists()
    season["latest"] = max(built) if built else None
    season["repo"] = repo_url
    season["generated"] = datetime.now(timezone.utc).strftime("%d %B %Y")
    write(out / "data" / "season.json", season)
    races = [json.loads((round_dir(out, x) / "race.json").read_text(encoding="utf-8")) for x in sorted(built)]
    if races:
        write(out / "data" / "drivers.json", sitedata.drivers_payload(races, season))

    # site-wide files: the shared instrument cluster, the video lab, the tool list
    from f1ai.video import cluster

    write(out / "data" / "cluster.json", cluster.SPEC)
    write(out / "data" / "about.json", sitedata.about_payload())
    if built:
        try:
            quali = data.load_session(year, max(built), "Q")
            print("video lab")
            write(out / "data" / "video.json", sitedata.video_payload(quali, data.driver_list(quali)[0], out / "assets"))
        except (data.DataError, ValueError, RuntimeError) as exc:
            print(f"  video lab skipped: {exc}")

    (out / ".nojekyll").write_text("", encoding="utf-8")
    if built:
        name = next(x["name"] for x in season["rounds"] if x["round"] == max(built))
        (out / MARKER).write_text(json.dumps({"year": year, "round": max(built), "event": name}), encoding="utf-8")


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description="Build the website's data into docs/data/")
    p.add_argument("--year", type=int)
    p.add_argument("--round", type=int, action="append", help="build this round (repeatable)")
    p.add_argument("--all", action="store_true", help="build every finished weekend that has no data yet")
    p.add_argument("--if-new", action="store_true", help="do nothing if the latest weekend is already built")
    p.add_argument("--no-replay", action="store_true", help="skip the race replay (22 large downloads per race)")
    p.add_argument("--no-laps", action="store_true", help="skip every driver's qualifying lap (about 40 downloads per weekend)")
    p.add_argument("--refresh", action="store_true", help="rebuild every weekend already on the site")
    p.add_argument("--only", choices=["engineer"], help="with --refresh or --round: rebuild just this file")
    p.add_argument("--no-transcripts", action="store_true", help="skip speech recognition on new team radio clips")
    p.add_argument("--out", default=str(ROOT / "docs"))
    p.add_argument("--repo-url", default="https://github.com/muzzkh/f1-ai")
    args = p.parse_args()
    global TRANSCRIBE
    TRANSCRIBE = not args.no_transcripts
    out = Path(args.out)
    if args.if_new and not (args.round or args.all or args.refresh) and is_current(out):
        print("site already shows the latest race weekend; nothing to do")
        return
    build(out, args.year, args.round, args.all, args.repo_url, not args.no_replay, not args.no_laps, args.refresh, args.only)


if __name__ == "__main__":
    main()
