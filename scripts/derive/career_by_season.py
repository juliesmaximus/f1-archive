#!/usr/bin/env python3
"""Derive career_by_season.json: per driver per season stats and championship position."""

from __future__ import annotations

import collections
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DERIVED_DIR, REPO_ROOT, get_official_pole_driver_id, iter_season_races, iter_seasons, load_json, write_deterministic_json


def build() -> dict:
    seasons = iter_seasons()
    rows = []
    seasons_covered = {}

    for yr in seasons:
        races = iter_season_races(yr)
        seasons_covered[yr] = [int(r["round"]) for r in races]

        sbr_path = REPO_ROOT / "seasons" / yr / "standings_by_round.json"
        standings_map = {}
        if sbr_path.exists():
            sbr = load_json(sbr_path)
            for srow in sbr.get("final_driver_standings", []):
                standings_map[srow["driver_id"]] = srow

        drv_stats: dict[str, dict] = {}
        for race in races:
            rnd = int(race["round"])
            pole_id, _ = get_official_pole_driver_id(race)
            fl_doc = race.get("_fastest_lap") or {}
            fl_ids = {d.get("driver_id") for d in fl_doc.get("drivers", []) if d.get("driver_id")}
            if not fl_ids:
                for r in race.get("Results", []):
                    if r.get("FastestLap", {}).get("rank") == "1":
                        fl_ids.add(r["Driver"]["driverId"])

            seen_in_race = set()
            for r in race.get("Results", []):
                did = r["Driver"]["driverId"]
                dname = f"{r['Driver']['givenName']} {r['Driver']['familyName']}"
                rec = drv_stats.setdefault(did, {
                    "driver_id": did,
                    "driver": dname,
                    "season": yr,
                    "rounds_covered": seasons_covered[yr],
                    "starts": 0,
                    "wins": 0,
                    "poles": 0,
                    "podiums": 0,
                    "fastest_laps": 0,
                    "race_points": 0.0,
                    "sprint_points": 0.0,
                    "points": 0.0,
                    "championship_position": None,
                    "constructors": [],
                    "source_files": [],
                })
                if r["Constructor"]["name"] not in rec["constructors"]:
                    rec["constructors"].append(r["Constructor"]["name"])
                src_file = f"seasons/{yr}/races/{race['_slug']}/results.json"
                if src_file not in rec["source_files"]:
                    rec["source_files"].append(src_file)

                pos_txt = str(r.get("positionText", ""))
                pos_int = int(r["position"]) if str(r.get("position", "")).isdigit() else 999
                if did not in seen_in_race and pos_txt not in ("F", "W", "N"):
                    # Count start if not DNQ/DNS/WD
                    if str(r.get("status", "")).lower() not in ("did not qualify", "did not prequalify", "did not start", "withdrew"):
                        rec["starts"] += 1
                        seen_in_race.add(did)
                if pos_int == 1:
                    rec["wins"] += 1
                if pos_txt.isdigit() and pos_int <= 3:
                    rec["podiums"] += 1
                rec["race_points"] = round(rec["race_points"] + float(r.get("points", 0) or 0), 4)

            if pole_id and pole_id in drv_stats:
                drv_stats[pole_id]["poles"] += 1
            for fid in fl_ids:
                if fid in drv_stats:
                    drv_stats[fid]["fastest_laps"] += 1

            if race.get("_sprint"):
                sraces = race["_sprint"].get("MRData", {}).get("RaceTable", {}).get("Races", [])
                if sraces and sraces[0].get("SprintResults"):
                    for sr in sraces[0]["SprintResults"]:
                        did = sr["Driver"]["driverId"]
                        if did in drv_stats:
                            drv_stats[did]["sprint_points"] = round(drv_stats[did]["sprint_points"] + float(sr.get("points", 0) or 0), 4)

        for did, rec in drv_stats.items():
            st = standings_map.get(did)
            if st:
                rec["points"] = st["points"]
                rec["gross_points"] = st["gross_points"]
                rec["championship_position"] = st["position"]
            else:
                rec["points"] = round(rec["race_points"] + rec["sprint_points"], 4)
                rec["gross_points"] = rec["points"]
            rows.append(rec)

    rows.sort(key=lambda x: (int(x["season"]), str(x["championship_position"] or "999").zfill(4) if str(x["championship_position"]).isdigit() else "9999", x["driver_id"]))
    return {
        "table": "career_by_season",
        "season_range": f"{seasons[0]}-{seasons[-1]}",
        "rounds_covered_by_season": seasons_covered,
        "rows_count": len(rows),
        "rows": rows,
    }


def main() -> int:
    data = build()
    write_deterministic_json(DERIVED_DIR / "career_by_season.json", data)
    print(f"Wrote derived/career_by_season.json ({data['rows_count']} driver-season rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
