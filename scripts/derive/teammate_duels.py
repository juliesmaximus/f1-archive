#!/usr/bin/env python3
"""Derive teammate_duels.json: per season, per team, per driver pair qualifying and race H2H."""

from __future__ import annotations

import collections
import itertools
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DERIVED_DIR, iter_season_races, iter_seasons, write_deterministic_json


def _qualifying_order_map(race: dict) -> dict[str, int]:
    """Return {driver_id: qualifying_position} where qualifying data exists."""
    q_doc = race.get("_qualifying") or {}
    qraces = q_doc.get("MRData", {}).get("RaceTable", {}).get("Races", [])
    qmap: dict[str, int] = {}
    if qraces and qraces[0].get("QualifyingResults"):
        for qrow in qraces[0]["QualifyingResults"]:
            pos = str(qrow.get("position", ""))
            did = qrow.get("Driver", {}).get("driverId")
            if did and pos.isdigit():
                qmap[did] = int(pos)
    if not qmap:
        # Fallback to starting grid only if grid_basis == qualifying
        g = race.get("_grid") or {}
        if g.get("grid_basis") == "qualifying":
            for r in race.get("Results", []):
                gs = str(r.get("grid", ""))
                if gs.isdigit() and int(gs) > 0:
                    qmap[r["Driver"]["driverId"]] = int(gs)
    return qmap


def build() -> dict:
    seasons = iter_seasons()
    duels = []
    seasons_covered = {}

    for yr in seasons:
        races = iter_season_races(yr)
        seasons_covered[yr] = [int(r["round"]) for r in races]
        # (constructor_id, (d1, d2)) -> stats
        pair_stats: dict[tuple[str, tuple[str, str]], dict] = {}

        for race in races:
            rnd = int(race["round"])
            qmap = _qualifying_order_map(race)
            by_team: dict[str, list[dict]] = collections.defaultdict(list)
            for r in race.get("Results", []):
                by_team[r["Constructor"]["constructorId"]].append(r)

            for cid, team_rows in by_team.items():
                if len(team_rows) < 2:
                    continue
                # Deduplicate by driverId
                drv_row = {r["Driver"]["driverId"]: r for r in team_rows}
                dids = sorted(drv_row.keys())
                for d1, d2 in itertools.combinations(dids, 2):
                    key = (cid, (d1, d2))
                    rec = pair_stats.setdefault(key, {
                        "season": yr,
                        "constructor_id": cid,
                        "constructor": drv_row[d1]["Constructor"]["name"],
                        "driver_a": d1,
                        "driver_a_name": f"{drv_row[d1]['Driver']['givenName']} {drv_row[d1]['Driver']['familyName']}",
                        "driver_b": d2,
                        "driver_b_name": f"{drv_row[d2]['Driver']['givenName']} {drv_row[d2]['Driver']['familyName']}",
                        "rounds_shared": [],
                        "race_a_ahead": 0,
                        "race_b_ahead": 0,
                        "race_ties": 0,
                        "race_rounds_counted": 0,
                        "quali_a_ahead": 0,
                        "quali_b_ahead": 0,
                        "quali_rounds_counted": 0,
                    })
                    rec["rounds_shared"].append(rnd)

                    r1, r2 = drv_row[d1], drv_row[d2]
                    p1 = int(r1["position"]) if str(r1.get("position", "")).isdigit() else 999
                    p2 = int(r2["position"]) if str(r2.get("position", "")).isdigit() else 999
                    rec["race_rounds_counted"] += 1
                    if p1 < p2:
                        rec["race_a_ahead"] += 1
                    elif p2 < p1:
                        rec["race_b_ahead"] += 1
                    else:
                        rec["race_ties"] += 1

                    if d1 in qmap and d2 in qmap:
                        rec["quali_rounds_counted"] += 1
                        if qmap[d1] < qmap[d2]:
                            rec["quali_a_ahead"] += 1
                        elif qmap[d2] < qmap[d1]:
                            rec["quali_b_ahead"] += 1

        for rec in sorted(pair_stats.values(), key=lambda x: (x["constructor_id"], x["driver_a"], x["driver_b"])):
            rec["rounds_counted"] = len(rec["rounds_shared"])
            duels.append(rec)

    return {
        "table": "teammate_duels",
        "season_range": f"{seasons[0]}-{seasons[-1]}",
        "rounds_covered_by_season": seasons_covered,
        "pairs_count": len(duels),
        "duels": duels,
    }


def main() -> int:
    data = build()
    write_deterministic_json(DERIVED_DIR / "teammate_duels.json", data)
    print(f"Wrote derived/teammate_duels.json ({data['pairs_count']} teammate pairs)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
