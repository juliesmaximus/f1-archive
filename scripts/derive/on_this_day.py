#!/usr/bin/env python3
"""Derive on-this-day.json: for each calendar day (MM-DD), races, debuts, first wins,
first poles, and title-clinching races computed from stored results and standings."""

from __future__ import annotations

import collections
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DERIVED_DIR, REPO_ROOT, get_official_pole_driver_id, iter_season_races, iter_seasons, load_json, write_deterministic_json


def build() -> dict:
    seasons = iter_seasons()
    days: dict[str, dict] = collections.defaultdict(lambda: {
        "races": [],
        "debuts": [],
        "first_wins": [],
        "first_poles": [],
        "titles_decided": [],
    })

    seen_drivers: set[str] = set()
    seen_winners: set[str] = set()
    seen_poles: set[str] = set()
    seasons_covered = {}

    for yr in seasons:
        races = iter_season_races(yr)
        seasons_covered[yr] = [int(r["round"]) for r in races]

        # Detect title clinch round from standings_by_round.json if available
        sbr_path = REPO_ROOT / "seasons" / yr / "standings_by_round.json"
        sbr = load_json(sbr_path) if sbr_path.exists() else None
        title_clinch_round = None
        title_champ = None
        if sbr and yr != "2026" and sbr.get("rounds"):
            rounds_list = sbr["rounds"]
            final_champ = rounds_list[-1]["driver_standings"][0] if rounds_list[-1].get("driver_standings") else None
            if final_champ:
                champ_id = final_champ["driver_id"]
                title_champ = final_champ["name"]
                # Check earliest round where leader's lead exceeded maximum remaining points
                total_rounds = len(rounds_list)
                # Conservative max points per remaining round (use season max race + FL + sprint if any)
                max_pts_per_rnd = float(max(sbr["points_system"]["positions"])) + float(sbr["points_system"].get("fastest_lap_point") or 0)
                if sbr["points_system"].get("sprint"):
                    max_pts_per_rnd += float(max(sbr["points_system"]["sprint"]["positions"]))
                for r_idx, r_obj in enumerate(rounds_list):
                    ds = r_obj.get("driver_standings", [])
                    if len(ds) >= 2 and ds[0]["driver_id"] == champ_id:
                        rem = total_rounds - (r_idx + 1)
                        # Only exact when no dropped scores complicate lead math; fallback to final round if uncertain
                        if sbr["points_system"].get("drivers_best", {}).get("mode") == "all":
                            if ds[0]["points"] - ds[1]["points"] > rem * max_pts_per_rnd:
                                title_clinch_round = int(r_obj["round"])
                                break
                if title_clinch_round is None:
                    title_clinch_round = int(rounds_list[-1]["round"])

        for race in races:
            rnd = int(race["round"])
            date_str = race.get("date", "")
            if len(date_str) < 10:
                continue
            mm_dd = date_str[5:10]
            pole_id, _ = get_official_pole_driver_id(race)
            winners = [r for r in race.get("Results", []) if str(r.get("position")) == "1"]
            winner_names = [f"{w['Driver']['givenName']} {w['Driver']['familyName']}" for w in winners]

            days[mm_dd]["races"].append({
                "season": yr,
                "round": rnd,
                "date": date_str,
                "race": race["raceName"],
                "circuit": race["Circuit"]["circuitName"],
                "winners": winner_names,
            })

            for r in race.get("Results", []):
                did = r["Driver"]["driverId"]
                dname = f"{r['Driver']['givenName']} {r['Driver']['familyName']}"
                pos_txt = str(r.get("positionText", ""))
                st_low = str(r.get("status", "")).lower()
                is_start = pos_txt not in ("F", "W", "N") and st_low not in ("did not qualify", "did not prequalify", "did not start", "withdrew")
                if is_start and did not in seen_drivers:
                    seen_drivers.add(did)
                    days[mm_dd]["debuts"].append({
                        "season": yr,
                        "round": rnd,
                        "date": date_str,
                        "race": race["raceName"],
                        "driver_id": did,
                        "driver": dname,
                        "constructor": r["Constructor"]["name"],
                    })

            for w in winners:
                wid = w["Driver"]["driverId"]
                wname = f"{w['Driver']['givenName']} {w['Driver']['familyName']}"
                if wid not in seen_winners:
                    seen_winners.add(wid)
                    days[mm_dd]["first_wins"].append({
                        "season": yr,
                        "round": rnd,
                        "date": date_str,
                        "race": race["raceName"],
                        "driver_id": wid,
                        "driver": wname,
                        "constructor": w["Constructor"]["name"],
                    })

            if pole_id and pole_id not in seen_poles:
                seen_poles.add(pole_id)
                p_row = next((r for r in race["Results"] if r["Driver"]["driverId"] == pole_id), None)
                pname = f"{p_row['Driver']['givenName']} {p_row['Driver']['familyName']}" if p_row else pole_id
                days[mm_dd]["first_poles"].append({
                    "season": yr,
                    "round": rnd,
                    "date": date_str,
                    "race": race["raceName"],
                    "driver_id": pole_id,
                    "driver": pname,
                })

            if title_clinch_round == rnd and title_champ:
                days[mm_dd]["titles_decided"].append({
                    "season": yr,
                    "round": rnd,
                    "date": date_str,
                    "race": race["raceName"],
                    "champion": title_champ,
                })

    ordered_days = {k: days[k] for k in sorted(days.keys())}
    return {
        "table": "on_this_day",
        "season_range": f"{seasons[0]}-{seasons[-1]}",
        "rounds_covered_by_season": seasons_covered,
        "days_count": len(ordered_days),
        "days": ordered_days,
    }


def main() -> int:
    data = build()
    write_deterministic_json(REPO_ROOT / "on-this-day.json", data)
    print(f"Wrote on-this-day.json ({data['days_count']} calendar days)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
