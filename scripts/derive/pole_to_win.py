#!/usr/bin/env python3
"""Derive pole_to_win.json from stored race & qualifying rows."""

from __future__ import annotations

import collections
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DERIVED_DIR, get_official_pole_driver_id, iter_season_races, iter_seasons, write_deterministic_json


def build() -> dict:
    seasons = iter_seasons()
    by_driver: dict[str, dict] = {}
    by_season: dict[str, dict] = {}
    omitted_non_qualifying = []
    source_rows = []

    for yr in seasons:
        races = iter_season_races(yr)
        rounds_cov = [int(r["round"]) for r in races]
        s_poles = 0
        s_wins_from_pole = 0
        s_drivers: dict[str, dict] = {}

        for race in races:
            rnd = int(race["round"])
            pole_id, basis = get_official_pole_driver_id(race)
            winners = [r["Driver"]["driverId"] for r in race.get("Results", []) if str(r.get("position")) == "1"]
            if pole_id is None:
                omitted_non_qualifying.append({"season": yr, "round": rnd, "race": race["raceName"], "grid_basis": basis})
                continue

            won = pole_id in winners
            s_poles += 1
            if won:
                s_wins_from_pole += 1

            drv_obj = next((r["Driver"] for r in race["Results"] if r["Driver"]["driverId"] == pole_id), None)
            drv_name = f"{drv_obj['givenName']} {drv_obj['familyName']}" if drv_obj else pole_id

            d_rec = by_driver.setdefault(pole_id, {
                "driver_id": pole_id,
                "name": drv_name,
                "poles": 0,
                "pole_wins": 0,
                "conversion_pct": 0.0,
                "seasons": set(),
            })
            d_rec["poles"] += 1
            if won:
                d_rec["pole_wins"] += 1
            d_rec["seasons"].add(yr)

            sd_rec = s_drivers.setdefault(pole_id, {
                "driver_id": pole_id,
                "name": drv_name,
                "poles": 0,
                "pole_wins": 0,
            })
            sd_rec["poles"] += 1
            if won:
                sd_rec["pole_wins"] += 1

            source_rows.append({
                "season": yr,
                "round": rnd,
                "race": race["raceName"],
                "pole_driver_id": pole_id,
                "winners": winners,
                "converted": won,
                "grid_basis": basis,
            })

        for v in s_drivers.values():
            v["conversion_pct"] = round(100.0 * v["pole_wins"] / v["poles"], 2) if v["poles"] else 0.0

        by_season[yr] = {
            "season": yr,
            "rounds_covered": rounds_cov,
            "qualifying_poles": s_poles,
            "pole_wins": s_wins_from_pole,
            "conversion_pct": round(100.0 * s_wins_from_pole / s_poles, 2) if s_poles else 0.0,
            "drivers": sorted(s_drivers.values(), key=lambda x: (-x["poles"], -x["pole_wins"], x["driver_id"])),
        }

    driver_list = []
    for d in by_driver.values():
        d["seasons"] = sorted(d["seasons"])
        d["conversion_pct"] = round(100.0 * d["pole_wins"] / d["poles"], 2) if d["poles"] else 0.0
        driver_list.append(d)
    driver_list.sort(key=lambda x: (-x["poles"], -x["pole_wins"], x["driver_id"]))

    return {
        "table": "pole_to_win",
        "season_range": f"{seasons[0]}-{seasons[-1]}",
        "total_poles_counted": sum(d["poles"] for d in driver_list),
        "total_pole_wins": sum(d["pole_wins"] for d in driver_list),
        "omitted_non_qualifying_count": len(omitted_non_qualifying),
        "omitted_non_qualifying": omitted_non_qualifying,
        "by_driver": driver_list,
        "by_season": by_season,
        "source_rows_count": len(source_rows),
    }


def main() -> int:
    data = build()
    write_deterministic_json(DERIVED_DIR / "pole_to_win.json", data)
    print(f"Wrote derived/pole_to_win.json ({data['total_poles_counted']} poles, {data['total_pole_wins']} wins)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
