#!/usr/bin/env python3
"""Derive title_fight_<season>.json: points after each round for the top drivers."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DERIVED_DIR, REPO_ROOT, iter_seasons, load_json, write_deterministic_json


def build_for_season(season: str, top_n: int = 8) -> dict:
    sbr_path = REPO_ROOT / "seasons" / season / "standings_by_round.json"
    if not sbr_path.exists():
        raise FileNotFoundError(f"Missing {sbr_path}; run T3 build_standings_t3.py first.")
    sbr = load_json(sbr_path)
    rounds = sbr.get("rounds", [])
    rounds_cov = [int(r["round"]) for r in rounds]
    final_top = [d["driver_id"] for d in sbr.get("final_driver_standings", [])[:top_n]]

    source_rows = []
    for r in rounds:
        rnd = int(r["round"])
        slug = r["race_slug"]
        source_rows.append(f"seasons/{season}/races/{slug}/results.json")
        sp_path = REPO_ROOT / "seasons" / season / "races" / slug / "sprint.json"
        if sp_path.exists():
            sp_data = load_json(sp_path)
            if sp_data.get("MRData", {}).get("RaceTable", {}).get("Races"):
                source_rows.append(f"seasons/{season}/races/{slug}/sprint.json")

    rows = []
    for r in rounds:
        rnd = int(r["round"])
        dmap = {d["driver_id"]: d for d in r.get("driver_standings", [])}
        top_entries = []
        for did in final_top:
            if did in dmap:
                d = dmap[did]
                top_entries.append({
                    "driver_id": did,
                    "driver": d["name"],
                    "position": d["position"],
                    "points": d["points"],
                    "gross_points": d["gross_points"],
                    "wins": d["wins"],
                })
        rows.append({
            "season": season,
            "round": rnd,
            "race_name": r["race_name"],
            "date": r["date"],
            "rounds_covered": rounds_cov[:rnd],
            "top_drivers": top_entries,
            "source_rows": [
                f"seasons/{season}/races/{r['race_slug']}/results.json"
            ],
        })

    return {
        "table": f"title_fight_{season}",
        "season": season,
        "rounds_covered": rounds_cov,
        "top_driver_ids": final_top,
        "source_rows": source_rows,
        "rounds": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--season", default="2026")
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()

    if args.all:
        seasons = iter_seasons()
        for yr in seasons:
            data = build_for_season(yr)
            write_deterministic_json(DERIVED_DIR / f"title_fight_{yr}.json", data)
        print(f"Wrote title_fight_<year>.json for {len(seasons)} seasons.")
    else:
        data = build_for_season(args.season)
        write_deterministic_json(DERIVED_DIR / f"title_fight_{args.season}.json", data)
        print(f"Wrote derived/title_fight_{args.season}.json ({len(data['rounds_covered'])} rounds)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
