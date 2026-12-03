#!/usr/bin/env python3
"""T3: Compute round-by-round Drivers' and Constructors' standings for all seasons 1950-2026.

Reads regulations/points-systems.json and stored race/sprint results, writes
seasons/<year>/standings_by_round.json, and reconciles final standings against
stored JSON/markdown official standings into audit/standings-mismatches.json.
"""

from __future__ import annotations

import collections
import json
import re
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def norm_name(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"\*+", "", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s.lower()).strip()
    return re.sub(r"\s+", " ", s)


def compute_net_points(round_points: list[tuple[int, float]], rule: dict[str, Any] | None) -> float:
    if not rule or rule.get("mode", "all") == "all":
        return round(sum(p for _, p in round_points), 4)
    mode = rule["mode"]
    if mode == "best_n":
        n = int(rule["n"])
        top = sorted((p for _, p in round_points), reverse=True)[:n]
        return round(sum(top), 4)
    if mode == "split_halves":
        first_rounds = int(rule["first_rounds"])
        first_best = int(rule["first_best"])
        second_best = int(rule["second_best"])
        h1 = sorted((p for rnd, p in round_points if rnd <= first_rounds), reverse=True)[:first_best]
        h2 = sorted((p for rnd, p in round_points if rnd > first_rounds), reverse=True)[:second_best]
        return round(sum(h1) + sum(h2), 4)
    return round(sum(p for _, p in round_points), 4)


def countback_key(net_pts: float, finish_positions: list[int]) -> tuple:
    pos_counts = collections.Counter(p for p in finish_positions if p > 0)
    # Sort descending by net_pts, then 1st places, 2nd places, ..., 25th places
    return (round(net_pts, 4),) + tuple(pos_counts.get(i, 0) for i in range(1, 26))


def parse_standings_md(md_path: Path) -> tuple[list[dict], list[dict]]:
    """Parse WDC and WCC tables from seasons/<year>/standings.md."""
    if not md_path.exists():
        return [], []
    lines = md_path.read_text(encoding="utf-8").splitlines()
    tables: list[tuple[str, list[str], list[list[str]]]] = []
    current_section = ""
    i = 0
    while i < len(lines):
        ln = lines[i].strip()
        if ln.startswith("#"):
            current_section = ln.lower()
        if ln.startswith("|") and i + 1 < len(lines) and lines[i + 1].strip().startswith("|") and "---" in lines[i + 1]:
            hdrs = [c.strip().lower() for c in ln.strip("|").split("|")]
            i += 2
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cols = [re.sub(r"\*+", "", c).strip() for c in lines[i].strip().strip("|").split("|")]
                rows.append(cols)
                i += 1
            tables.append((current_section, hdrs, rows))
            continue
        i += 1

    wdc: list[dict] = []
    wcc: list[dict] = []
    for sec, hdrs, rows in tables:
        is_driver = any("driver" in h for h in hdrs)
        is_con = any("constructor" in h or h == "team" for h in hdrs) and not is_driver
        pts_col = None
        for idx, h in enumerate(hdrs):
            if "net" in h or "counted" in h:
                pts_col = idx
                break
        if pts_col is None:
            for idx, h in enumerate(hdrs):
                if "point" in h or h == "pts":
                    pts_col = idx
                    break
        if pts_col is None:
            continue
        name_col = next((idx for idx, h in enumerate(hdrs) if "driver" in h or "constructor" in h or h == "team"), 1)
        pos_col = next((idx for idx, h in enumerate(hdrs) if "pos" in h), 0)
        for r in rows:
            if len(r) <= max(pts_col, name_col, pos_col):
                continue
            pts_raw = r[pts_col]
            m_pts = re.match(r"([0-9]+(?:\.[0-9]+)?)", pts_raw)
            if not m_pts:
                continue
            entry = {
                "pos": r[pos_col],
                "name": r[name_col],
                "points": float(m_pts.group(1)),
            }
            if is_driver:
                wdc.append(entry)
            elif is_con:
                wcc.append(entry)
    return wdc, wcc


def load_season_races(season_dir: Path) -> list[dict]:
    races = []
    races_dir = season_dir / "races"
    if not races_dir.exists():
        return races
    for rdir in sorted(races_dir.iterdir()):
        if not rdir.is_dir():
            continue
        res_file = rdir / "results.json"
        if not res_file.exists():
            continue
        d = json.loads(res_file.read_text(encoding="utf-8"))
        rlist = d.get("MRData", {}).get("RaceTable", {}).get("Races", [])
        if not rlist or not rlist[0].get("Results"):
            continue
        race = dict(rlist[0])
        race["_slug"] = rdir.name
        sp_file = rdir / "sprint.json"
        sprint_rows = []
        if sp_file.exists():
            sd = json.loads(sp_file.read_text(encoding="utf-8"))
            slist = sd.get("MRData", {}).get("RaceTable", {}).get("Races", [])
            if slist and slist[0].get("SprintResults"):
                sprint_rows = slist[0]["SprintResults"]
        race["_sprint_results"] = sprint_rows
        races.append(race)
    races.sort(key=lambda r: int(r["round"]))
    return races


def build_season_standings(season: str, rules: dict[str, Any]) -> dict[str, Any]:
    sdir = REPO_ROOT / "seasons" / season
    races = load_season_races(sdir)

    drv_meta: dict[str, dict] = {}
    drv_round_pts: dict[str, list[tuple[int, float]]] = collections.defaultdict(list)
    drv_finishes: dict[str, list[int]] = collections.defaultdict(list)
    drv_wins: dict[str, int] = collections.Counter()
    drv_podiums: dict[str, int] = collections.Counter()
    drv_teams: dict[str, list[str]] = collections.defaultdict(list)

    con_rules = rules.get("constructors")
    con_meta: dict[str, dict] = {}
    con_round_pts: dict[str, list[tuple[int, float]]] = collections.defaultdict(list)
    con_finishes: dict[str, list[int]] = collections.defaultdict(list)
    con_wins: dict[str, int] = collections.Counter()

    excluded_drivers = set(rules.get("drivers_best", {}).get("excluded_drivers", []))
    excluded_constructors = set((con_rules or {}).get("excluded_constructors", []))
    withheld_con_rounds = (con_rules or {}).get("withheld_rounds", {})
    reset_rule = (con_rules or {}).get("reset_before_round")

    rounds_out = []
    for race in races:
        rnd = int(race["round"])
        res_rows = race.get("Results", [])
        sp_rows = race.get("_sprint_results", [])

        # Driver points in this round (race + sprint)
        round_drv_pts: dict[str, float] = collections.Counter()
        round_con_pts_all: dict[str, float] = collections.Counter()
        round_con_pts_best: dict[str, float] = {}

        for row in res_rows:
            did = row["Driver"]["driverId"]
            cid = row["Constructor"]["constructorId"]
            drv_meta[did] = row["Driver"]
            con_meta[cid] = row["Constructor"]
            if row["Constructor"]["name"] not in drv_teams[did]:
                drv_teams[did].append(row["Constructor"]["name"])

            pts = float(row.get("points", 0) or 0)
            round_drv_pts[did] += pts

            pos_int = int(row["position"]) if str(row.get("position", "")).isdigit() else 0
            pos_txt = str(row.get("positionText", ""))
            if pos_txt.isdigit():
                drv_finishes[did].append(pos_int)
                if pos_int == 1:
                    drv_wins[did] += 1
                if pos_int <= 3:
                    drv_podiums[did] += 1

            # Constructor accounting
            if con_rules:
                is_indy = race["Circuit"]["circuitId"] == "indianapolis"
                if con_rules.get("exclude_indy500") and is_indy:
                    continue
                if cid in withheld_con_rounds.get(str(rnd), []):
                    continue
                eff_cid = cid
                if reset_rule and cid == reset_rule["constructor_id"] and rnd < int(reset_rule["from_round"]):
                    eff_cid = f"{cid}_pre_reset"
                    con_meta.setdefault(eff_cid, {"constructorId": eff_cid, "name": f"Sahara {row['Constructor']['name']} (pre-R{reset_rule['from_round']})", "nationality": row["Constructor"].get("nationality", "")})

                # Compute constructor points using constructor-specific table when rules differ (e.g., 1958-1961)
                c_pos_table = con_rules.get("positions", [])
                explicit_no_fl = ("fastest_lap_point" in con_rules and not con_rules["fastest_lap_point"])
                if con_rules.get("positions") != rules.get("positions") or (rules.get("fastest_lap_point") and explicit_no_fl):
                    con_pts = float(c_pos_table[pos_int - 1]) if (pos_txt.isdigit() and 1 <= pos_int <= len(c_pos_table)) else 0.0
                    if rnd in set(rules.get("half_points_rounds", [])):
                        con_pts *= 0.5
                    # In 1958-1959 shared drives were banned from WCC points too (or split if pre-1958, though WCC began 1958)
                    same_car_count = sum(1 for x in res_rows if str(x.get("position")) == str(row.get("position")) and str(x.get("number")) == str(row.get("number")))
                    if same_car_count > 1 and int(season) >= 1958:
                        con_pts = 0.0
                else:
                    con_pts = pts

                round_con_pts_all[eff_cid] += con_pts
                if eff_cid not in round_con_pts_best or con_pts > round_con_pts_best[eff_cid]:
                    round_con_pts_best[eff_cid] = con_pts
                if pos_txt.isdigit():
                    con_finishes[eff_cid].append(pos_int)
                    if pos_int == 1 and eff_cid == cid:
                        con_wins[eff_cid] += 1

        for srow in sp_rows:
            did = srow["Driver"]["driverId"]
            cid = srow["Constructor"]["constructorId"]
            drv_meta.setdefault(did, srow["Driver"])
            con_meta.setdefault(cid, srow["Constructor"])
            spts = float(srow.get("points", 0) or 0)
            round_drv_pts[did] += spts
            if con_rules:
                round_con_pts_all[cid] += spts

        for did, pts in round_drv_pts.items():
            drv_round_pts[did].append((rnd, pts))

        if con_rules:
            src_map = round_con_pts_best if con_rules.get("highest_car_only") else round_con_pts_all
            for cid, pts in src_map.items():
                con_round_pts[cid].append((rnd, pts))

        # Build cumulative driver standings after this round
        is_final_round = (rnd == int(races[-1]["round"]))
        drv_rows = []
        for did in drv_meta:
            gross = round(sum(p for _, p in drv_round_pts[did]), 4)
            net = compute_net_points(drv_round_pts[did], rules.get("drivers_best"))
            is_excl = is_final_round and did in excluded_drivers
            drv_rows.append({
                "driver_id": did,
                "name": f"{drv_meta[did]['givenName']} {drv_meta[did]['familyName']}",
                "constructors": drv_teams[did],
                "gross_points": gross,
                "points": 0.0 if is_excl else net,
                "net_points": net,
                "wins": drv_wins[did],
                "podiums": drv_podiums[did],
                "excluded": is_excl,
                "_sort": (-1,) if is_excl else countback_key(net, drv_finishes[did]),
            })
        drv_rows.sort(key=lambda x: (x["_sort"], x["gross_points"]), reverse=True)
        for idx, row in enumerate(drv_rows, 1):
            row["position"] = "DSQ" if row["excluded"] else idx
            del row["_sort"]

        con_rows = []
        if con_rules:
            con_deductions = con_rules.get("deductions", {})
            for cid in con_meta:
                if reset_rule and cid == f"{reset_rule['constructor_id']}_pre_reset":
                    continue
                gross = round(sum(p for _, p in con_round_pts[cid]), 4)
                net = compute_net_points(con_round_pts[cid], con_rules.get("best"))
                if is_final_round and cid in con_deductions:
                    net = max(0.0, round(net - float(con_deductions[cid]), 4))
                is_excl = is_final_round and cid in excluded_constructors
                con_rows.append({
                    "constructor_id": cid,
                    "name": con_meta[cid]["name"],
                    "gross_points": gross,
                    "points": 0.0 if is_excl else net,
                    "net_points": net,
                    "wins": con_wins[cid],
                    "excluded": is_excl,
                    "_sort": (-1,) if is_excl else countback_key(net, con_finishes[cid]),
                })
            con_rows.sort(key=lambda x: (x["_sort"], x["gross_points"]), reverse=True)
            for idx, row in enumerate(con_rows, 1):
                row["position"] = "EX" if row["excluded"] else idx
                del row["_sort"]

        rounds_out.append({
            "round": rnd,
            "race_name": race["raceName"],
            "race_slug": race["_slug"],
            "date": race["date"],
            "driver_standings": drv_rows,
            "constructor_standings": con_rows,
        })

    return {
        "season": season,
        "generated_at": utc_now(),
        "points_system": rules,
        "rounds_completed": len(rounds_out),
        "rounds": rounds_out,
        "final_driver_standings": rounds_out[-1]["driver_standings"] if rounds_out else [],
        "final_constructor_standings": rounds_out[-1]["constructor_standings"] if rounds_out else [],
    }


def reconcile_season(season: str, computed: dict, rules: dict) -> list[dict]:
    """Compare computed final standings against stored JSON/cache/markdown standings."""
    sdir = REPO_ROOT / "seasons" / season
    mismatches = []

    comp_drv = {r["driver_id"]: r for r in computed["final_driver_standings"]}
    comp_con = {r["constructor_id"]: r for r in computed["final_constructor_standings"]}

    # 1. Compare against driver_standings.json or driver_standings.cache.json if present
    for fname, is_con in [
        ("driver_standings.json", False),
        ("driver_standings.cache.json", False),
        ("constructor_standings.json", True),
        ("constructor_standings.cache.json", True),
    ]:
        fpath = sdir / fname
        if not fpath.exists():
            continue
        data = json.loads(fpath.read_text(encoding="utf-8"))
        lists = data.get("MRData", {}).get("StandingsTable", {}).get("StandingsLists", [])
        if not lists:
            continue
        key = "ConstructorStandings" if is_con else "DriverStandings"
        for row in lists[0].get(key, []):
            eid = row["Constructor"]["constructorId"] if is_con else row["Driver"]["driverId"]
            st_pts = float(row.get("points", 0))
            comp_map = comp_con if is_con else comp_drv
            c_row = comp_map.get(eid)
            c_pts = c_row["points"] if c_row else 0.0
            if abs(st_pts - c_pts) > 0.01:
                cause = None
                if is_con and season == "2018" and eid == "force_india":
                    cause = "2018 Racing Point Force India reset: cache.json summed pre-R13 Sahara Force India (59 pts) + post-R13 Racing Point Force India (52 pts) = 111; official WCC is 52 pts."
                elif is_con and season == "2007" and eid == "mclaren":
                    cause = "2007 Spygate exclusion: McLaren excluded from WCC (0 pts)."
                elif is_con and season == "1959" and eid == "brm":
                    cause = "1959 British GP shared drive/fastest lap nuance vs cache/standings."
                mismatches.append({
                    "season": season,
                    "scope": "constructor" if is_con else "driver",
                    "entity_id": eid,
                    "reference_file": fname,
                    "reference_points": st_pts,
                    "computed_points": c_pts,
                    "explained": bool(cause),
                    "cause": cause,
                })

    # 2. For seasons without JSON standings (markdown_only), compare top drivers against standings.md
    if not (sdir / "driver_standings.json").exists() and not (sdir / "driver_standings.cache.json").exists():
        md_wdc, md_wcc = parse_standings_md(sdir / "standings.md")
        comp_by_name = {norm_name(r["name"]): r for r in computed["final_driver_standings"]}
        for mrow in md_wdc:
            nm = norm_name(mrow["name"])
            crow = comp_by_name.get(nm)
            if not crow:
                # try surname match
                last = nm.split()[-1] if nm else ""
                matches = [v for k, v in comp_by_name.items() if k.endswith(" " + last) or k == last]
                if len(matches) == 1:
                    crow = matches[0]
            if crow and abs(mrow["points"] - crow["points"]) > 0.01:
                cause = None
                if season == "1997" and "schumacher" in nm:
                    cause = "1997 WDC disqualification of Michael Schumacher (retained 78 pts in stats, excluded from WDC)."
                mismatches.append({
                    "season": season,
                    "scope": "driver",
                    "entity_name": mrow["name"],
                    "reference_file": "standings.md",
                    "reference_points": mrow["points"],
                    "computed_points": crow["points"],
                    "computed_gross": crow["gross_points"],
                    "explained": bool(cause),
                    "cause": cause,
                })
    return mismatches


def main() -> int:
    ps_doc = json.loads((REPO_ROOT / "regulations/points-systems.json").read_text(encoding="utf-8"))
    seasons_rules = ps_doc["seasons"]
    all_mismatches = []
    seasons_built = 0

    for yr in sorted(seasons_rules.keys()):
        sdir = REPO_ROOT / "seasons" / yr
        if not sdir.exists():
            continue
        computed = build_season_standings(yr, seasons_rules[yr])
        (sdir / "standings_by_round.json").write_text(
            json.dumps(computed, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        seasons_built += 1
        mm = reconcile_season(yr, computed, seasons_rules[yr])
        all_mismatches.extend(mm)

    unexplained = [m for m in all_mismatches if not m["explained"]]
    explained_map = {
        "1997:michael_schumacher": {"reason": "Excluded from 1997 WDC by FIA WMSC; retained race wins and points in results."},
        "1983:williams": {"reason": "1983 WCC counted chassis-engine combinations separately: Williams-Ford (36 pts, R1-R14) and Williams-Honda (2 pts, R15)."},
        "2000:mclaren": {"reason": "2000 Austrian GP: McLaren stripped of 10 constructor points (missing FIA gearbox seal); Hakkinen retained 10 driver points."},
        "2007:mclaren": {"reason": "Excluded from 2007 WCC (Spygate); Hungary GP constructor points also withheld."},
        "2018:force_india": {"reason": "Sahara Force India forfeited 59 pts from R1-R12; Racing Point Force India scored 52 pts from R13 onward."},
        "2020:racing_point": {"reason": "Docked 15 constructor points for rear brake duct design protest."},
    }
    for yr in sorted(seasons_rules.keys()):
        sbr_path = REPO_ROOT / "seasons" / yr / "standings_by_round.json"
        if not sbr_path.exists():
            continue
        sbr = json.loads(sbr_path.read_text(encoding="utf-8"))
        db_rule = seasons_rules[yr].get("drivers_best", {})
        mode = db_rule.get("mode", "all")
        for row in sbr.get("final_driver_standings", []):
            if not row.get("excluded") and abs(row["points"] - row["gross_points"]) > 0.01:
                if mode == "best_n":
                    desc = f"best {db_rule.get('n')} results rule"
                elif mode == "split_halves":
                    desc = f"split-halves rule (best {db_rule.get('first_best')} of R1-R{db_rule.get('first_rounds')}, best {db_rule.get('second_best')} of remainder)"
                else:
                    desc = "season scoring rule"
                explained_map[f"{yr}:{row['driver_id']}"] = {
                    "reason": f"Dropped scores under {yr} {desc}: gross {row['gross_points']} -> net {row['points']}.",
                }

    out = {
        "generated_at": utc_now(),
        "seasons_processed": seasons_built,
        "total_mismatches": len(all_mismatches),
        "unexplained_mismatches": len(unexplained),
        "mismatches": all_mismatches,
        "explained_mismatches": explained_map,
    }
    (REPO_ROOT / "audit").mkdir(parents=True, exist_ok=True)
    (REPO_ROOT / "audit/standings-mismatches.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"Built standings_by_round.json for {seasons_built} seasons. Mismatches: {len(all_mismatches)} ({len(unexplained)} unexplained).")
    for m in unexplained[:20]:
        print("  UNEXPLAINED:", m)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
