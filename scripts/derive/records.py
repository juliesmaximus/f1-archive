#!/usr/bin/env python3
"""Derive records.json: all-time records with the exact race or season that set or equalled them."""

from __future__ import annotations

import collections
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DERIVED_DIR, REPO_ROOT, get_official_pole_driver_id, iter_season_races, iter_seasons, load_json, write_deterministic_json


def _all_time_progression(events: list[dict], metric_name: str) -> dict:
    """Given chronological events (each with entity_id, entity_name, season, round, race, date),
    find the all-time leader(s), record value, and exact race(s) that set or equalled the record."""
    counts = collections.Counter()
    record_val = 0
    milestones = []
    for ev in events:
        eid = ev["entity_id"]
        counts[eid] += 1
        val = counts[eid]
        if val > record_val:
            record_val = val
            milestones.append({
                "action": "set",
                "value": val,
                "entity_id": eid,
                "entity_name": ev["entity_name"],
                "season": ev["season"],
                "round": ev["round"],
                "race": ev["race"],
                "date": ev["date"],
            })
        elif val == record_val and val > 0:
            milestones.append({
                "action": "equalled",
                "value": val,
                "entity_id": eid,
                "entity_name": ev["entity_name"],
                "season": ev["season"],
                "round": ev["round"],
                "race": ev["race"],
                "date": ev["date"],
            })

    holders = [
        {"entity_id": eid, "entity_name": next(e["entity_name"] for e in events if e["entity_id"] == eid), "value": c}
        for eid, c in counts.items() if c == record_val
    ]
    top_10 = [
        {"entity_id": eid, "entity_name": next(e["entity_name"] for e in events if e["entity_id"] == eid), "value": c}
        for eid, c in counts.most_common(10)
    ]
    return {
        "metric": metric_name,
        "record_value": record_val,
        "current_holders": holders,
        "top_10": top_10,
        "record_progression_tail": milestones[-10:],
    }


def build() -> dict:
    seasons = iter_seasons()
    completed_seasons = [yr for yr in seasons if yr != "2026"]  # 2026 still in progress through R22

    win_events = []
    pole_events = []
    podium_events = []
    fl_events = []
    start_events = []
    con_win_events = []

    season_wins = []
    season_win_pct = []
    season_poles = []

    driver_titles = collections.Counter()
    driver_title_seasons = collections.defaultdict(list)
    driver_names = {}
    con_titles = collections.Counter()
    con_title_seasons = collections.defaultdict(list)
    con_names = {}

    rounds_covered_by_season = {}

    for yr in seasons:
        races = iter_season_races(yr)
        rounds_covered_by_season[yr] = [int(r["round"]) for r in races]

        s_wins_drv = collections.Counter()
        s_poles_drv = collections.Counter()

        for race in races:
            rnd = int(race["round"])
            pole_id, _ = get_official_pole_driver_id(race)
            fl_doc = race.get("_fastest_lap") or {}
            fl_ids = {d.get("driver_id") for d in fl_doc.get("drivers", []) if d.get("driver_id")}
            if not fl_ids:
                for r in race.get("Results", []):
                    if r.get("FastestLap", {}).get("rank") == "1":
                        fl_ids.add(r["Driver"]["driverId"])

            race_winners_cons = set()
            seen_starts = set()
            for r in race.get("Results", []):
                did = r["Driver"]["driverId"]
                dname = f"{r['Driver']['givenName']} {r['Driver']['familyName']}"
                cid = r["Constructor"]["constructorId"]
                cname = r["Constructor"]["name"]
                driver_names[did] = dname
                con_names[cid] = cname

                pos_txt = str(r.get("positionText", ""))
                pos_int = int(r["position"]) if str(r.get("position", "")).isdigit() else 999
                st_low = str(r.get("status", "")).lower()

                if did not in seen_starts and pos_txt not in ("F", "W", "N") and st_low not in ("did not qualify", "did not prequalify", "did not start", "withdrew"):
                    seen_starts.add(did)
                    start_events.append({"entity_id": did, "entity_name": dname, "season": yr, "round": rnd, "race": race["raceName"], "date": race["date"]})

                if pos_int == 1:
                    win_events.append({"entity_id": did, "entity_name": dname, "season": yr, "round": rnd, "race": race["raceName"], "date": race["date"]})
                    s_wins_drv[did] += 1
                    if cid not in race_winners_cons:
                        race_winners_cons.add(cid)
                        con_win_events.append({"entity_id": cid, "entity_name": cname, "season": yr, "round": rnd, "race": race["raceName"], "date": race["date"]})

                if pos_txt.isdigit() and pos_int <= 3:
                    podium_events.append({"entity_id": did, "entity_name": dname, "season": yr, "round": rnd, "race": race["raceName"], "date": race["date"]})

            if pole_id and pole_id in driver_names:
                pole_events.append({"entity_id": pole_id, "entity_name": driver_names[pole_id], "season": yr, "round": rnd, "race": race["raceName"], "date": race["date"]})
                s_poles_drv[pole_id] += 1

            for fid in fl_ids:
                if fid in driver_names:
                    fl_events.append({"entity_id": fid, "entity_name": driver_names[fid], "season": yr, "round": rnd, "race": race["raceName"], "date": race["date"]})

        if s_wins_drv and races:
            for did, w in s_wins_drv.items():
                season_wins.append({"driver_id": did, "driver": driver_names[did], "season": yr, "wins": w, "races": len(races)})
                season_win_pct.append({"driver_id": did, "driver": driver_names[did], "season": yr, "win_pct": round(100.0 * w / len(races), 2), "wins": w, "races": len(races)})
        if s_poles_drv and races:
            for did, p in s_poles_drv.items():
                season_poles.append({"driver_id": did, "driver": driver_names[did], "season": yr, "poles": p, "races": len(races)})

        if yr in completed_seasons:
            sbr_path = REPO_ROOT / "seasons" / yr / "standings_by_round.json"
            if sbr_path.exists():
                sbr = load_json(sbr_path)
                fds = sbr.get("final_driver_standings", [])
                if fds:
                    champ = fds[0]
                    driver_titles[champ["driver_id"]] += 1
                    driver_title_seasons[champ["driver_id"]].append(yr)
                fcs = sbr.get("final_constructor_standings", [])
                if fcs:
                    cchamp = fcs[0]
                    con_titles[cchamp["constructor_id"]] += 1
                    con_title_seasons[cchamp["constructor_id"]].append(yr)

    season_wins.sort(key=lambda x: (-x["wins"], int(x["season"])))
    season_win_pct.sort(key=lambda x: (-x["win_pct"], -x["wins"], int(x["season"])))
    season_poles.sort(key=lambda x: (-x["poles"], int(x["season"])))

    streaks_data = load_json(DERIVED_DIR / "streaks.json") if (DERIVED_DIR / "streaks.json").exists() else {}

    return {
        "table": "records",
        "season_range": f"{seasons[0]}-{seasons[-1]}",
        "rounds_covered_by_season": rounds_covered_by_season,
        "career_drivers": {
            "most_world_titles": [
                {"driver_id": did, "driver": driver_names.get(did, did), "titles": t, "seasons": driver_title_seasons[did]}
                for did, t in driver_titles.most_common(10)
            ],
            "most_wins": _all_time_progression(win_events, "Career Grand Prix Wins"),
            "most_poles": _all_time_progression(pole_events, "Career Pole Positions"),
            "most_podiums": _all_time_progression(podium_events, "Career Podiums"),
            "most_fastest_laps": _all_time_progression(fl_events, "Career Fastest Laps"),
            "most_starts": _all_time_progression(start_events, "Career Grand Prix Starts"),
        },
        "single_season_drivers": {
            "most_wins_in_season": season_wins[:10],
            "highest_win_pct_in_season": season_win_pct[:10],
            "most_poles_in_season": season_poles[:10],
        },
        "streaks_summary": {
            "consecutive_wins_championship_rounds": streaks_data.get("consecutive_championship_rounds", {}).get("wins", [])[:5],
            "consecutive_wins_driver_starts": streaks_data.get("consecutive_driver_starts", {}).get("wins", [])[:5],
            "consecutive_podiums": streaks_data.get("consecutive_championship_rounds", {}).get("podiums", [])[:5],
            "consecutive_poles": streaks_data.get("consecutive_championship_rounds", {}).get("poles", [])[:5],
        },
        "constructors": {
            "most_world_titles": [
                {"constructor_id": cid, "constructor": con_names.get(cid, cid), "titles": t, "seasons": con_title_seasons[cid]}
                for cid, t in con_titles.most_common(10)
            ],
            "most_wins": _all_time_progression(con_win_events, "Constructor Grand Prix Wins"),
        },
    }


def main() -> int:
    data = build()
    write_deterministic_json(DERIVED_DIR / "records.json", data)
    top_w = data["career_drivers"]["most_wins"]["current_holders"]
    print(f"Wrote derived/records.json (all-time wins leader: {top_w})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
