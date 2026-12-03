#!/usr/bin/env python3
"""Derive streaks.json: wins, podiums, points finishes, and poles streaks with start and end races."""

from __future__ import annotations

import collections
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DERIVED_DIR, get_official_pole_driver_id, iter_season_races, iter_seasons, write_deterministic_json


def _extract_streaks(events_by_driver: dict[str, list[dict]], flag_key: str, min_len: int = 3) -> list[dict]:
    streaks = []
    for did, evs in events_by_driver.items():
        cur_start = None
        cur_end = None
        cur_len = 0
        cur_races = []
        for ev in evs:
            if ev[flag_key]:
                if cur_len == 0:
                    cur_start = ev
                cur_end = ev
                cur_len += 1
                cur_races.append(f"{ev['season']} R{ev['round']}")
            else:
                if cur_len >= min_len:
                    streaks.append({
                        "driver_id": did,
                        "driver": cur_start["driver"],
                        "length": cur_len,
                        "start_season": cur_start["season"],
                        "start_round": cur_start["round"],
                        "start_race": cur_start["race"],
                        "start_date": cur_start["date"],
                        "end_season": cur_end["season"],
                        "end_round": cur_end["round"],
                        "end_race": cur_end["race"],
                        "end_date": cur_end["date"],
                        "races": cur_races,
                    })
                cur_len = 0
                cur_start = None
                cur_end = None
                cur_races = []
        if cur_len >= min_len and cur_start and cur_end:
            streaks.append({
                "driver_id": did,
                "driver": cur_start["driver"],
                "length": cur_len,
                "start_season": cur_start["season"],
                "start_round": cur_start["round"],
                "start_race": cur_start["race"],
                "start_date": cur_start["date"],
                "end_season": cur_end["season"],
                "end_round": cur_end["round"],
                "end_race": cur_end["race"],
                "end_date": cur_end["date"],
                "races": cur_races,
            })
    streaks.sort(key=lambda x: (-x["length"], x["start_date"], x["driver_id"]))
    return streaks


def build() -> dict:
    seasons = iter_seasons()
    # Track per-driver starts chronologically (each race the driver participated in)
    driver_events: dict[str, list[dict]] = collections.defaultdict(list)
    # Track consecutive championship rounds (a missed round breaks the streak)
    round_seq = []
    rounds_covered_by_season = {}

    for yr in seasons:
        races = iter_season_races(yr)
        rounds_covered_by_season[yr] = [int(r["round"]) for r in races]
        for race in races:
            rnd = int(race["round"])
            pole_id, _ = get_official_pole_driver_id(race)
            race_map = {}
            for r in race.get("Results", []):
                did = r["Driver"]["driverId"]
                dname = f"{r['Driver']['givenName']} {r['Driver']['familyName']}"
                pos_txt = str(r.get("positionText", ""))
                pos_int = int(r["position"]) if str(r.get("position", "")).isdigit() else 999
                pts = float(r.get("points", 0) or 0)
                ev = {
                    "season": yr,
                    "round": rnd,
                    "race": race["raceName"],
                    "date": race["date"],
                    "driver": dname,
                    "win": pos_int == 1,
                    "podium": pos_txt.isdigit() and pos_int <= 3,
                    "points_finish": pts > 0 and pos_txt.isdigit(),
                    "pole": did == pole_id,
                }
                driver_events[did].append(ev)
                race_map[did] = ev
            round_seq.append((yr, rnd, race["raceName"], race["date"], race_map))

    # Build consecutive championship-round sequences (breaks if driver absent)
    champ_events: dict[str, list[dict]] = collections.defaultdict(list)
    active_drivers: set[str] = set()
    for yr, rnd, rname, dt, rmap in round_seq:
        active_drivers.update(rmap.keys())
        for did in active_drivers:
            if did in rmap:
                champ_events[did].append(rmap[did])
            else:
                champ_events[did].append({
                    "season": yr,
                    "round": rnd,
                    "race": rname,
                    "date": dt,
                    "driver": did,
                    "win": False,
                    "podium": False,
                    "points_finish": False,
                    "pole": False,
                })

    return {
        "table": "streaks",
        "season_range": f"{seasons[0]}-{seasons[-1]}",
        "rounds_covered_by_season": rounds_covered_by_season,
        "consecutive_championship_rounds": {
            "wins": _extract_streaks(champ_events, "win", 3)[:25],
            "podiums": _extract_streaks(champ_events, "podium", 5)[:25],
            "points_finishes": _extract_streaks(champ_events, "points_finish", 10)[:25],
            "poles": _extract_streaks(champ_events, "pole", 3)[:25],
        },
        "consecutive_driver_starts": {
            "wins": _extract_streaks(driver_events, "win", 3)[:25],
            "podiums": _extract_streaks(driver_events, "podium", 5)[:25],
            "points_finishes": _extract_streaks(driver_events, "points_finish", 10)[:25],
            "poles": _extract_streaks(driver_events, "pole", 3)[:25],
        },
    }


def main() -> int:
    data = build()
    write_deterministic_json(DERIVED_DIR / "streaks.json", data)
    top_win = data["consecutive_championship_rounds"]["wins"][0] if data["consecutive_championship_rounds"]["wins"] else {}
    print(f"Wrote derived/streaks.json (longest win streak: {top_win.get('driver')} {top_win.get('length')})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
