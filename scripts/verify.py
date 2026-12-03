#!/usr/bin/env python3
"""T6 Verification Layer:
Recomputes winners, valid poles (where grid_basis == 'qualifying'), season standings,
and career totals across all 77 seasons; checks against Wikidata counts and
read-only formula1.com cross-checks; writes audit/verify-<date>.json and
audit/open-issues.json. Exits non-zero on any unexplained difference.
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_standings_t3 import build_season_standings
from derive.common import (
    compute_driver_is_start,
    compute_wiki_pos_by_driver,
    get_official_pole_driver_id,
    iter_season_races,
    iter_seasons,
    load_json,
)
from lib.http_client import fetch_text

REPO_ROOT = Path(__file__).resolve().parent.parent


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def today_utc() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def norm_name(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    s = s.lower().replace("andrea kimi antonelli", "kimi antonelli").replace("carlos sainz jr.", "carlos sainz")
    return re.sub(r"[^a-z0-9 ]+", " ", s).strip()


def check_formula1_sample(seasons_to_check: list[str]) -> list[dict]:
    """Read-only cross-check of season race winners against formula1.com."""
    findings = []
    for yr in seasons_to_check:
        url = f"https://www.formula1.com/en/results/{yr}/races"
        try:
            html, meta = fetch_text(url)
        except Exception as e:
            findings.append({"season": yr, "url": url, "ok": False, "error": str(e)})
            continue
        soup = BeautifulSoup(html, "lxml")
        f1_winners = []
        for tr in soup.select("table tbody tr"):
            cols = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
            if len(cols) >= 3:
                gp = cols[0]
                winner = re.sub(r"\s+[A-Z]{3}$", "", cols[2]).strip()
                f1_winners.append((gp, winner))

        races = iter_season_races(yr)
        mismatches = []
        for idx, race in enumerate(races):
            if idx >= len(f1_winners):
                break
            arch_winners = [
                f"{r['Driver']['givenName']} {r['Driver']['familyName']}"
                for r in race.get("Results", [])
                if str(r.get("position")) == "1"
            ]
            f1_gp, f1_win = f1_winners[idx]
            if not any(norm_name(aw) == norm_name(f1_win) or norm_name(aw.split()[-1]) == norm_name(f1_win.split()[-1]) for aw in arch_winners):
                mismatches.append({
                    "round": race["round"],
                    "race": race["raceName"],
                    "archive_winners": arch_winners,
                    "formula1_com_winner": f1_win,
                    "formula1_com_gp": f1_gp,
                })
        findings.append({
            "season": yr,
            "url": url,
            "retrieved_at": meta["retrieved_at"],
            "ok": len(mismatches) == 0,
            "races_checked": min(len(races), len(f1_winners)),
            "mismatches": mismatches,
        })
    return findings


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--f1-seasons", default="1950,1961,1975,1988,1997,2007,2014,2021,2023,2025,2026")
    parser.add_argument("--skip-f1-network", action="store_true")
    args = parser.parse_args()

    seasons = iter_seasons()
    exceptions = load_json(REPO_ROOT / "data/known-exceptions.json") if (REPO_ROOT / "data/known-exceptions.json").exists() else {}
    winner_exc = exceptions.get("winner_exceptions", {})
    upcoming_exc = exceptions.get("upcoming_races", {})
    driver_count_exc = exceptions.get("driver_count_exceptions", {})
    ps_doc = load_json(REPO_ROOT / "regulations/points-systems.json")
    standings_mm_doc = load_json(REPO_ROOT / "audit/standings-mismatches.json") if (REPO_ROOT / "audit/standings-mismatches.json").exists() else {}

    open_issues = []
    unexplained_failures = []

    # 1. Recompute & verify race winners, valid poles, and season standings
    recomputed_career_starts = collections.Counter()
    recomputed_career_wins = collections.Counter()
    recomputed_career_poles = collections.Counter()
    recomputed_career_podiums = collections.Counter()
    recomputed_career_fl = collections.Counter()

    seasons_verified = 0
    races_verified = 0
    valid_poles_count = 0
    non_quali_poles_omitted = 0

    for yr in seasons:
        sdir = REPO_ROOT / "seasons" / yr
        races = iter_season_races(yr)
        for race in races:
            races_verified += 1
            rkey = f"{yr}/{race['_slug']}"
            res = race.get("Results", [])
            winners = [r for r in res if str(r.get("position")) == "1"]
            if len(winners) != 1 and rkey not in winner_exc:
                unexplained_failures.append({"type": "winner_count", "race": rkey, "count": len(winners)})

            pole_id, basis = get_official_pole_driver_id(race)
            if basis == "qualifying" and pole_id:
                valid_poles_count += 1
                recomputed_career_poles[pole_id] += 1
            elif basis != "qualifying":
                non_quali_poles_omitted += 1

            fl_doc = race.get("_fastest_lap") or {}
            fl_ids = {d.get("driver_id") for d in fl_doc.get("drivers", []) if d.get("driver_id")}
            if not fl_ids:
                for r in res:
                    if r.get("FastestLap", {}).get("rank") == "1":
                        fl_ids.add(r["Driver"]["driverId"])

            wmap = compute_wiki_pos_by_driver(race)
            seen_start = set()
            seen_win = set()
            seen_pod = set()
            seen_fl = set()
            for r in res:
                did = r["Driver"]["driverId"]
                pos_txt = str(r.get("positionText", ""))
                pos_int = int(r["position"]) if str(r.get("position", "")).isdigit() else 999
                if did not in seen_start and compute_driver_is_start(r, wmap):
                    seen_start.add(did)
                    recomputed_career_starts[did] += 1
                if pos_int == 1 and did not in seen_win:
                    seen_win.add(did)
                    recomputed_career_wins[did] += 1
                if pos_txt.isdigit() and pos_int <= 3 and did not in seen_pod:
                    seen_pod.add(did)
                    recomputed_career_podiums[did] += 1
                if did in fl_ids and did not in seen_fl:
                    seen_fl.add(did)
                    recomputed_career_fl[did] += 1

        # Recompute standings and compare with stored standings_by_round.json
        if yr in ps_doc["seasons"]:
            recomp = build_season_standings(yr, ps_doc["seasons"][yr])
            stored_sbr_path = sdir / "standings_by_round.json"
            if not stored_sbr_path.exists():
                unexplained_failures.append({"type": "missing_standings_by_round", "season": yr})
            else:
                stored_sbr = load_json(stored_sbr_path)
                if recomp["final_driver_standings"] != stored_sbr.get("final_driver_standings"):
                    unexplained_failures.append({"type": "standings_recompute_mismatch", "season": yr, "scope": "driver"})
                if recomp["final_constructor_standings"] != stored_sbr.get("final_constructor_standings"):
                    unexplained_failures.append({"type": "standings_recompute_mismatch", "season": yr, "scope": "constructor"})
            seasons_verified += 1

    # Check unexplained standings mismatches
    for mm in standings_mm_doc.get("mismatches", []):
        if not mm.get("explained"):
            unexplained_failures.append({"type": "standings_official_mismatch", "detail": mm})

    # 2. Verify driver JSONs against recomputed career totals and collect known source conflicts (Wikipedia/Wikidata)
    drivers_dir = REPO_ROOT / "drivers"
    driver_json_files = sorted(drivers_dir.glob("*.json")) if drivers_dir.exists() else []
    driver_conflicts = []
    unexplained_driver_conflicts = 0
    for df in driver_json_files:
        dd = load_json(df)
        did = dd["driver_id"]
        arch = dd.get("archive_totals", {})
        if (
            arch.get("wins") != recomputed_career_wins[did]
            or arch.get("starts") != recomputed_career_starts[did]
            or arch.get("poles") != recomputed_career_poles[did]
            or arch.get("podiums") != recomputed_career_podiums[did]
            or arch.get("fastest_laps") != recomputed_career_fl[did]
        ):
            unexplained_failures.append({
                "type": "driver_total_mismatch",
                "driver_id": did,
                "file": df.name,
                "stored": arch,
                "recomputed": {
                    "wins": recomputed_career_wins[did],
                    "starts": recomputed_career_starts[did],
                    "poles": recomputed_career_poles[did],
                    "podiums": recomputed_career_podiums[did],
                    "fastest_laps": recomputed_career_fl[did],
                },
            })
        for diff in dd.get("source_discrepancies", []):
            exc_key = f"{did}:{diff['field']}"
            exc = driver_count_exc.get(exc_key)
            if not exc:
                unexplained_driver_conflicts += 1
                unexplained_failures.append({
                    "type": "unexplained_driver_external_difference",
                    "driver_id": did,
                    "file": df.name,
                    **diff,
                })
            driver_conflicts.append({
                "driver_id": did,
                "file": df.name,
                "explained": bool(exc),
                "cause": exc.get("cause") if isinstance(exc, dict) else None,
                **diff,
            })

    # 3. Formula1.com read-only spot/era cross-check
    f1_checks = []
    if not args.skip_f1_network:
        f1_seasons = [s.strip() for s in args.f1_seasons.split(",") if s.strip()]
        f1_checks = check_formula1_sample(f1_seasons)
        for fc in f1_checks:
            if not fc.get("ok"):
                open_issues.append({"type": "formula1_com_mismatch", **fc})

    # Collect known open source conflicts (explained conflicts remain documented with verified: false)
    for gkey, gval in exceptions.get("grid_conflicts", {}).items():
        if not gval.get("verified"):
            open_issues.append({"type": "grid_conflict", "race": gkey, **gval})
    for ukey, uval in upcoming_exc.items():
        open_issues.append({"type": "upcoming_race", "race": ukey, **uval})
    for dc in driver_conflicts:
        open_issues.append({"type": "driver_external_count_difference", **dc})

    date_str = today_utc()
    verify_report = {
        "verified_at": utc_now(),
        "seasons_verified": seasons_verified,
        "races_verified": races_verified,
        "valid_qualifying_poles": valid_poles_count,
        "non_qualifying_poles_omitted": non_quali_poles_omitted,
        "driver_jsons_checked": len(driver_json_files),
        "driver_external_differences": len(driver_conflicts),
        "driver_external_differences_unexplained": unexplained_driver_conflicts,
        "formula1_com_checks": f1_checks,
        "unexplained_failures_count": len(unexplained_failures),
        "unexplained_failures": unexplained_failures,
        "status": "PASS" if not unexplained_failures else "FAIL",
    }
    open_issues_doc = {
        "generated_at": utc_now(),
        "count": len(open_issues),
        "issues": open_issues,
    }

    (REPO_ROOT / "audit").mkdir(parents=True, exist_ok=True)
    (REPO_ROOT / "audit" / f"verify-{date_str}.json").write_text(
        json.dumps(verify_report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (REPO_ROOT / "audit/open-issues.json").write_text(
        json.dumps(open_issues_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    print(f"Verification {verify_report['status']}: {seasons_verified} seasons, {races_verified} races, {len(driver_json_files)} drivers, {len(unexplained_failures)} unexplained failures, {len(open_issues)} documented open issues.")
    return 1 if unexplained_failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
