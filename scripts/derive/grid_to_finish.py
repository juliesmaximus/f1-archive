#!/usr/bin/env python3
"""Derive grid_to_finish.json: grid, finish, positions gained per race, and biggest gains."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DERIVED_DIR, iter_season_races, iter_seasons, write_deterministic_json


def build() -> dict:
    seasons = iter_seasons()
    rows = []
    max_gain = None
    biggest_gains = []
    seasons_covered = {}

    for yr in seasons:
        races = iter_season_races(yr)
        seasons_covered[yr] = [int(r["round"]) for r in races]
        for race in races:
            rnd = int(race["round"])
            for r in race.get("Results", []):
                grid_str = str(r.get("grid", ""))
                pos_txt = str(r.get("positionText", ""))
                if not grid_str.isdigit() or int(grid_str) <= 0:
                    continue
                if not pos_txt.isdigit():
                    continue
                grid_pos = int(grid_str)
                finish_pos = int(pos_txt)
                gained = grid_pos - finish_pos
                entry = {
                    "season": yr,
                    "round": rnd,
                    "race": race["raceName"],
                    "driver_id": r["Driver"]["driverId"],
                    "driver": f"{r['Driver']['givenName']} {r['Driver']['familyName']}",
                    "constructor_id": r["Constructor"]["constructorId"],
                    "grid": grid_pos,
                    "finish": finish_pos,
                    "positions_gained": gained,
                    "source_file": f"seasons/{yr}/races/{race['_slug']}/results.json",
                }
                rows.append(entry)
                if max_gain is None or gained > max_gain:
                    max_gain = gained
                    biggest_gains = [entry]
                elif gained == max_gain:
                    biggest_gains.append(entry)

    top_25_gains = sorted(rows, key=lambda x: (-x["positions_gained"], x["finish"], int(x["season"]), x["round"], x["driver_id"]))[:25]
    return {
        "table": "grid_to_finish",
        "season_range": f"{seasons[0]}-{seasons[-1]}",
        "rounds_covered_by_season": seasons_covered,
        "max_positions_gained": max_gain,
        "biggest_gain_ties": biggest_gains,
        "top_25_gains": top_25_gains,
        "rows_count": len(rows),
        "rows": rows,
    }


def main() -> int:
    data = build()
    write_deterministic_json(DERIVED_DIR / "grid_to_finish.json", data)
    print(f"Wrote derived/grid_to_finish.json ({data['rows_count']} classified grid-finish rows, max gain={data['max_positions_gained']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
