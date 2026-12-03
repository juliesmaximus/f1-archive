#!/usr/bin/env python3
"""Derive pit_stops.json from verified complete 2011-2026 pit-stop files.

Only rounds where stored pit-stop data is verified and complete (`complete_for_derived: true`)
are included in quantitative aggregations. Conflicted (`two_source_conflict`), missing (`no_source`),
or upcoming rounds are listed explicitly in `omitted_rounds` and never estimated or averaged.
"""

from __future__ import annotations

import statistics
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DERIVED_DIR, iter_season_races, iter_seasons, load_json, write_deterministic_json


def parse_duration_sec(val: str | None) -> float | None:
    if not val:
        return None
    s = str(val).strip()
    if not s:
        return None
    try:
        if ":" in s:
            parts = s.split(":")
            if len(parts) == 2:
                return int(parts[0]) * 60.0 + float(parts[1])
            if len(parts) == 3:
                return int(parts[0]) * 3600.0 + int(parts[1]) * 60.0 + float(parts[2])
        return float(s)
    except ValueError:
        return None


def build() -> dict[str, Any]:
    seasons = [y for y in iter_seasons() if int(y) >= 2011]
    by_season: dict[str, dict[str, Any]] = {}
    by_round: list[dict[str, Any]] = []
    omitted_rounds: list[dict[str, Any]] = []
    all_timed_stops: list[tuple[float, dict[str, Any]]] = []
    driver_stop_totals: dict[str, dict[str, Any]] = {}

    for yr in seasons:
        races = iter_season_races(yr)
        rounds_cov: list[int] = []
        s_omitted: list[dict[str, Any]] = []
        s_stops = 0
        s_timed: list[float] = []
        s_missing_dur = 0
        s_fastest: dict[str, Any] | None = None
        s_fastest_val: float | None = None

        for race in races:
            rnd = int(race["round"])
            rdir: Path = race["_dir"]
            pit_path = rdir / "pitstops.json"
            if not pit_path.exists():
                rec = {
                    "season": yr,
                    "round": rnd,
                    "slug": race["_slug"],
                    "race": race["raceName"],
                    "reason": "no_source",
                }
                omitted_rounds.append(rec)
                s_omitted.append(rec)
                continue

            mr = load_json(pit_path).get("MRData", {})
            races_list = mr.get("RaceTable", {}).get("Races", [])
            stops = races_list[0].get("PitStops", []) if races_list else []
            declared_total = int(mr.get("total", len(stops)))

            if not mr.get("complete_for_derived") or len(stops) < declared_total:
                reason = "two_source_conflict" if mr.get("conflict") else "incomplete_source_rows"
                rec = {
                    "season": yr,
                    "round": rnd,
                    "slug": race["_slug"],
                    "race": race["raceName"],
                    "reason": reason,
                    "conflict_note": mr.get("conflict_note"),
                }
                omitted_rounds.append(rec)
                s_omitted.append(rec)
                continue

            rounds_cov.append(rnd)
            r_timed: list[float] = []
            r_missing_dur = 0
            r_fastest: dict[str, Any] | None = None
            r_fastest_val: float | None = None

            name_map = {
                r["Driver"]["driverId"]: f"{r['Driver']['givenName']} {r['Driver']['familyName']}"
                for r in race.get("Results", [])
            }

            for s in stops:
                did = s["driverId"]
                d_entry = driver_stop_totals.setdefault(did, {
                    "driver_id": did,
                    "name": name_map.get(did, did),
                    "total_verified_stops": 0,
                    "timed_stops": 0,
                    "missing_duration_stops": 0,
                    "seasons": set(),
                })
                d_entry["total_verified_stops"] += 1
                d_entry["seasons"].add(yr)

                sec = parse_duration_sec(s.get("duration"))
                if sec is None:
                    r_missing_dur += 1
                    s_missing_dur += 1
                    d_entry["missing_duration_stops"] += 1
                    continue

                d_entry["timed_stops"] += 1
                r_timed.append(sec)
                s_timed.append(sec)
                stop_rec = {
                    "season": yr,
                    "round": rnd,
                    "race": race["raceName"],
                    "driver_id": did,
                    "driver_name": name_map.get(did, did),
                    "lap": int(s["lap"]),
                    "stop": int(s["stop"]),
                    "duration_sec": round(sec, 3),
                    "duration_str": str(s["duration"]),
                }
                all_timed_stops.append((sec, stop_rec))
                if r_fastest_val is None or sec < r_fastest_val:
                    r_fastest_val = sec
                    r_fastest = stop_rec
                if s_fastest_val is None or sec < s_fastest_val:
                    s_fastest_val = sec
                    s_fastest = stop_rec

            s_stops += len(stops)
            by_round.append({
                "season": yr,
                "round": rnd,
                "slug": race["_slug"],
                "race": race["raceName"],
                "verified_two_source": bool(mr.get("verified")),
                "single_source": bool(mr.get("single_source")),
                "stop_count": len(stops),
                "timed_stop_count": len(r_timed),
                "missing_duration_stops": r_missing_dur,
                "median_pit_lane_sec": round(statistics.median(r_timed), 3) if r_timed else None,
                "fastest_pit_lane_stop": r_fastest,
            })

        by_season[yr] = {
            "season": yr,
            "rounds_covered": rounds_cov,
            "complete_rounds": len(rounds_cov),
            "omitted_rounds_count": len(s_omitted),
            "omitted_rounds": s_omitted,
            "total_stops": s_stops,
            "timed_stops": len(s_timed),
            "missing_duration_stops": s_missing_dur,
            "median_pit_lane_sec": round(statistics.median(s_timed), 3) if s_timed else None,
            "fastest_pit_lane_stop": s_fastest,
        }

    all_timed_stops.sort(key=lambda x: (x[0], x[1]["season"], x[1]["round"], x[1]["driver_id"]))
    top_fastest = [x[1] for x in all_timed_stops[:25]]

    driver_list = []
    for d in driver_stop_totals.values():
        d["seasons"] = sorted(d["seasons"])
        driver_list.append(d)
    driver_list.sort(key=lambda x: (-x["total_verified_stops"], x["driver_id"]))

    return {
        "table": "pit_stops",
        "note": "Aggregates complete 2011-2026 rounds only (Jolpica pit-lane transit times verified against formula1.com). Pre-2011 (1950-2010) has no pit-stop timing tables. Conflicted or missing rounds are omitted, never averaged or estimated.",
        "season_range": f"{seasons[0]}-{seasons[-1]}",
        "complete_rounds_included": len(by_round),
        "omitted_rounds_count": len(omitted_rounds),
        "omitted_rounds": omitted_rounds,
        "total_verified_stops": sum(r["stop_count"] for r in by_round),
        "total_timed_stops": len(all_timed_stops),
        "total_missing_duration_stops": sum(r["missing_duration_stops"] for r in by_round),
        "top_25_fastest_pit_lane_stops": top_fastest,
        "by_driver": driver_list,
        "by_season": by_season,
        "by_round": by_round,
    }


def main() -> int:
    data = build()
    write_deterministic_json(DERIVED_DIR / "pit_stops.json", data)
    print(
        f"Wrote derived/pit_stops.json ({data['complete_rounds_included']} complete rounds, "
        f"{data['omitted_rounds_count']} omitted, {data['total_verified_stops']} stops)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
