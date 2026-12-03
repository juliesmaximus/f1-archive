#!/usr/bin/env python3
"""Audit the f1-archive repository for completeness, consistency, and anomalies.

Prints counts for seasons, races, results, qualifying, sprints, pit stops,
fastest laps, drivers/constructors/circuits, row-count mismatches vs source
totals, winner anomalies, and standings vs summed points discrepancies.
"""

from __future__ import annotations

import collections
import glob
import json
import os
import re
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


REPO_ROOT = Path(__file__).resolve().parent.parent


def load_json(path: Path) -> dict | list | None:
    if not path.exists():
        return None
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def load_known_exceptions() -> dict:
    data = load_json(REPO_ROOT / "data" / "known-exceptions.json")
    if isinstance(data, dict):
        return data
    return {}


def load_standings_mismatches() -> dict:
    data = load_json(REPO_ROOT / "audit" / "standings-mismatches.json")
    if isinstance(data, dict):
        return data
    return {}


def find_standings_file(season_dir: Path) -> tuple[Path | None, str]:
    for name, kind in [
        ("driver_standings.json", "json"),
        ("driver_standings.cache.json", "cache_json"),
    ]:
        p = season_dir / name
        if p.exists():
            return p, kind
    if (season_dir / "standings_by_round.json").exists():
        return season_dir / "standings_by_round.json", "by_round"
    if (season_dir / "standings.md").exists():
        return season_dir / "standings.md", "markdown_only"
    return None, "missing"


def extract_driver_standings_rows(path: Path, kind: str) -> list[dict]:
    data = load_json(path)
    if not isinstance(data, dict):
        return []
    if kind in ("json", "cache_json"):
        lists = (
            data.get("MRData", {})
            .get("StandingsTable", {})
            .get("StandingsLists", [])
        )
        if not lists:
            return []
        return lists[0].get("DriverStandings", [])
    if kind == "by_round":
        rounds = data.get("rounds", [])
        if not rounds:
            return []
        return rounds[-1].get("driver_standings", [])
    return []


def has_fastest_lap_data(race_dir: Path, results_list: list[dict]) -> bool:
    for r in results_list:
        fl = r.get("FastestLap")
        if isinstance(fl, dict) and (fl.get("rank") == "1" or fl.get("Time", {}).get("time")):
            return True
    fl_file = load_json(race_dir / "fastest_lap.json")
    if isinstance(fl_file, dict) and fl_file.get("driver"):
        return True
    wiki_file = load_json(race_dir / "wikipedia_supplement.json")
    if isinstance(wiki_file, dict) and wiki_file.get("fastest_lap"):
        return True
    return False


def has_qualifying_or_grid_data(race_dir: Path) -> tuple[bool, bool]:
    """Return (has_qualifying_rows, has_grid_basis_or_quali)."""
    q = load_json(race_dir / "qualifying.json")
    has_q_rows = False
    if isinstance(q, dict):
        qraces = q.get("MRData", {}).get("RaceTable", {}).get("Races", [])
        if qraces and qraces[0].get("QualifyingResults"):
            has_q_rows = True
        elif q.get("results") or q.get("grid"):
            has_q_rows = True
    grid_file = load_json(race_dir / "grid.json")
    has_grid = isinstance(grid_file, dict) and bool(grid_file.get("grid_basis")) and bool(grid_file.get("rows"))
    wiki_file = load_json(race_dir / "wikipedia_supplement.json")
    if isinstance(wiki_file, dict) and wiki_file.get("grid_basis") and wiki_file.get("qualifying_or_grid"):
        has_grid = True
    return has_q_rows, (has_q_rows or has_grid)


def has_sprint_data(race_dir: Path) -> tuple[bool, list[dict]]:
    s = load_json(race_dir / "sprint.json")
    if isinstance(s, dict):
        sraces = s.get("MRData", {}).get("RaceTable", {}).get("Races", [])
        if sraces and sraces[0].get("SprintResults"):
            return True, sraces[0]["SprintResults"]
        if s.get("sprint_results"):
            return True, s["sprint_results"]
    wiki_file = load_json(race_dir / "wikipedia_supplement.json")
    if isinstance(wiki_file, dict) and wiki_file.get("sprint_results"):
        return True, wiki_file["sprint_results"]
    return False, []


def has_pitstop_data(race_dir: Path) -> bool:
    p = load_json(race_dir / "pitstops.json")
    if isinstance(p, dict):
        praces = p.get("MRData", {}).get("RaceTable", {}).get("Races", [])
        if praces and praces[0].get("PitStops"):
            return True
        if p.get("pit_stops"):
            return True
    return False


def main() -> int:
    seasons_dir = REPO_ROOT / "seasons"
    season_years = sorted(
        d.name for d in seasons_dir.iterdir() if d.is_dir() and re.fullmatch(r"\d{4}", d.name)
    )

    exceptions = load_known_exceptions()
    row_count_exceptions = exceptions.get("row_count_exceptions", {})
    winner_exceptions = exceptions.get("winner_exceptions", {})
    upcoming_exceptions = exceptions.get("upcoming_races", {})
    driver_count_exceptions = exceptions.get("driver_count_exceptions", {})
    standings_explanations = load_standings_mismatches()
    explained_driver_mismatches = standings_explanations.get("explained_mismatches", {})

    totals = collections.Counter()
    standings_kinds = collections.Counter()
    qualifying_partial = []
    seasons_without_qualifying = []
    seasons_without_grid_coverage = []

    no_results_races = []
    row_count_mismatches = []
    winner_anomalies = []
    points_mismatches = []
    wins_mismatches = []

    sprint_2021_2026_races = 0
    sprint_2021_2026_covered = 0
    pit_2011_2026_races = 0
    pit_2011_2026_covered = 0

    for yr in season_years:
        sdir = seasons_dir / yr
        races_dir = sdir / "races"
        race_dirs = sorted(d for d in races_dir.iterdir() if d.is_dir()) if races_dir.exists() else []

        s_counts = collections.Counter()
        summed_points = collections.Counter()
        summed_wins = collections.Counter()

        for rdir in race_dirs:
            race_key = f"{yr}/{rdir.name}"
            totals["races"] += 1
            s_counts["races"] += 1
            if int(yr) >= 2021:
                sprint_2021_2026_races += 1
            if int(yr) >= 2011:
                pit_2011_2026_races += 1

            res_data = load_json(rdir / "results.json")
            race_list = (
                (res_data or {})
                .get("MRData", {})
                .get("RaceTable", {})
                .get("Races", [])
            )
            results_list = race_list[0].get("Results", []) if race_list else []

            if results_list:
                totals["races_with_results"] += 1
                totals["result_rows"] += len(results_list)
                s_counts["results"] += 1

                source_total_raw = (res_data or {}).get("MRData", {}).get("total")
                if source_total_raw is not None:
                    source_total = int(source_total_raw)
                    if source_total != len(results_list):
                        exc = row_count_exceptions.get(race_key)
                        row_count_mismatches.append({
                            "race": race_key,
                            "source_total": source_total,
                            "stored_rows": len(results_list),
                            "explained": bool(exc),
                            "reason": exc.get("reason") if isinstance(exc, dict) else None,
                        })

                winners = [x for x in results_list if str(x.get("position")) == "1"]
                if len(winners) != 1:
                    exc = winner_exceptions.get(race_key)
                    winner_anomalies.append({
                        "race": race_key,
                        "winner_count": len(winners),
                        "drivers": [
                            f"{w['Driver']['givenName']} {w['Driver']['familyName']}"
                            for w in winners
                        ],
                        "explained": bool(exc),
                        "reason": exc.get("reason") if isinstance(exc, dict) else None,
                    })

                for row in results_list:
                    did = row["Driver"]["driverId"]
                    try:
                        summed_points[did] += float(row.get("points", 0))
                    except (ValueError, TypeError):
                        pass
                    if str(row.get("position")) == "1":
                        summed_wins[did] += 1

                if has_fastest_lap_data(rdir, results_list):
                    totals["races_with_fastest_lap"] += 1
            else:
                exc = upcoming_exceptions.get(race_key)
                no_results_races.append({
                    "race": race_key,
                    "explained": bool(exc),
                    "reason": exc.get("reason") if isinstance(exc, dict) else None,
                })

            has_q, has_q_or_grid = has_qualifying_or_grid_data(rdir)
            if has_q:
                totals["races_with_qualifying"] += 1
                s_counts["qualifying"] += 1
            if has_q_or_grid:
                totals["races_with_qualifying_or_grid"] += 1
                s_counts["qual_or_grid"] += 1

            has_sp, sp_rows = has_sprint_data(rdir)
            if has_sp:
                totals["races_with_sprint"] += 1
                s_counts["sprint"] += 1
                if int(yr) >= 2021:
                    sprint_2021_2026_covered += 1
                for srow in sp_rows:
                    did = srow.get("Driver", {}).get("driverId") or srow.get("driver_id")
                    if did:
                        try:
                            summed_points[did] += float(srow.get("points", 0))
                        except (ValueError, TypeError):
                            pass

            if has_pitstop_data(rdir):
                totals["races_with_pitstops"] += 1
                s_counts["pitstops"] += 1
                if int(yr) >= 2011:
                    pit_2011_2026_covered += 1

        if s_counts["qualifying"] == 0:
            seasons_without_qualifying.append(yr)
        elif s_counts["qualifying"] < s_counts["races"]:
            qualifying_partial.append((yr, s_counts["qualifying"], s_counts["races"]))

        if s_counts["qual_or_grid"] < s_counts["races"]:
            seasons_without_grid_coverage.append((yr, s_counts["qual_or_grid"], s_counts["races"]))

        st_path, st_kind = find_standings_file(sdir)
        standings_kinds[st_kind] += 1
        if st_kind in ("json", "cache_json", "by_round") and st_path is not None:
            st_rows = extract_driver_standings_rows(st_path, st_kind)
            for srow in st_rows:
                if "Driver" in srow:
                    did = srow["Driver"]["driverId"]
                    st_pts = float(srow.get("points", 0))
                    st_wins = int(srow.get("wins", 0))
                else:
                    did = srow["driver_id"]
                    st_pts = float(srow.get("points", 0))
                    st_wins = int(srow.get("wins", 0))

                calc_pts = round(summed_points[did], 4)
                if abs(st_pts - calc_pts) > 0.01:
                    m_key = f"{yr}:{did}"
                    exp = explained_driver_mismatches.get(m_key)
                    points_mismatches.append({
                        "season": yr,
                        "driver": did,
                        "standings_points": st_pts,
                        "summed_points": calc_pts,
                        "explained": bool(exp),
                        "reason": exp.get("reason") if isinstance(exp, dict) else None,
                    })
                if st_wins != summed_wins[did]:
                    m_key = f"{yr}:{did}:wins"
                    exp = explained_driver_mismatches.get(m_key)
                    wins_mismatches.append({
                        "season": yr,
                        "driver": did,
                        "standings_wins": st_wins,
                        "summed_wins": summed_wins[did],
                        "explained": bool(exp),
                        "reason": exp.get("reason") if isinstance(exp, dict) else None,
                    })

        # Also check standings_by_round.json separately if primary was json/cache_json
        sbr_path = sdir / "standings_by_round.json"
        if sbr_path.exists() and st_kind != "by_round":
            totals["seasons_with_standings_by_round"] += 1
        elif st_kind == "by_round":
            totals["seasons_with_standings_by_round"] += 1

    # Entity counts & external driver-count differences
    drivers_dir = REPO_ROOT / "drivers"
    drivers_md = len(list(drivers_dir.glob("*.md"))) if drivers_dir.exists() else 0
    driver_json_files = sorted(drivers_dir.glob("*.json")) if drivers_dir.exists() else []
    drivers_json = len(driver_json_files)
    driver_ext_diffs = []
    for df in driver_json_files:
        dd = load_json(df)
        if not isinstance(dd, dict):
            continue
        did = dd.get("driver_id", df.stem)
        for diff in dd.get("source_discrepancies", []):
            key = f"{did}:{diff.get('field')}"
            exc = driver_count_exceptions.get(key)
            driver_ext_diffs.append({
                "key": key,
                "driver": did,
                "field": diff.get("field"),
                "archive": diff.get("archive"),
                "external": diff.get("wikipedia_infobox"),
                "explained": bool(exc),
                "cause": exc.get("cause") if isinstance(exc, dict) else None,
                "reason": exc.get("reason") if isinstance(exc, dict) else None,
            })
    constructors_md = len(list((REPO_ROOT / "constructors").glob("*.md"))) if (REPO_ROOT / "constructors").exists() else 0
    constructors_json = len(list((REPO_ROOT / "constructors").glob("*.json"))) if (REPO_ROOT / "constructors").exists() else 0
    circuits_md = len(list((REPO_ROOT / "circuits").glob("*.md"))) if (REPO_ROOT / "circuits").exists() else 0
    circuits_json = len(list((REPO_ROOT / "circuits").glob("*.json"))) if (REPO_ROOT / "circuits").exists() else 0

    print("=== POLE FORMULA ARCHIVE AUDIT ===")
    print(f"Seasons: {len(season_years)} ({season_years[0]}-{season_years[-1]})")
    print(f"Race folders: {totals['races']}")
    print(f"Race folders with results: {totals['races_with_results']} / {totals['races']}")
    print(f"Total result rows: {totals['result_rows']}")
    print(f"Qualifying JSON coverage: {totals['races_with_qualifying']} / {totals['races']}")
    print(f"Qualifying or grid_basis coverage: {totals['races_with_qualifying_or_grid']} / {totals['races']}")
    print(f"Sprint coverage: {totals['races_with_sprint']} total ({sprint_2021_2026_covered} in 2021-2026 out of {sprint_2021_2026_races} race weekends)")
    print(f"Pit-stop coverage: {totals['races_with_pitstops']} total ({pit_2011_2026_covered} in 2011-2026 out of {pit_2011_2026_races} race weekends)")
    print(f"Fastest lap coverage: {totals['races_with_fastest_lap']} / {totals['races']}")
    print(f"Drivers: {drivers_md} md, {drivers_json} json")
    print(f"Constructors: {constructors_md} md, {constructors_json} json")
    print(f"Circuits: {circuits_md} md, {circuits_json} json")
    print(f"Standings files by kind: {dict(standings_kinds)}")
    print(f"Seasons with standings_by_round.json: {totals['seasons_with_standings_by_round']} / {len(season_years)}")
    print()

    print(f"Seasons without qualifying.json ({len(seasons_without_qualifying)}): {','.join(seasons_without_qualifying)}")
    print(f"Seasons with partial qualifying.json ({len(qualifying_partial)}): {qualifying_partial}")
    print(f"Seasons missing qualifying/grid_basis ({len(seasons_without_grid_coverage)}): {seasons_without_grid_coverage[:15]}{'...' if len(seasons_without_grid_coverage) > 15 else ''}")
    print()

    print(f"Races missing results ({len(no_results_races)}):")
    for item in no_results_races:
        tag = f"EXPLAINED ({item['reason']})" if item["explained"] else "UNEXPLAINED"
        print(f"  - {item['race']} [{tag}]")
    print()

    unexplained_rows = [x for x in row_count_mismatches if not x["explained"]]
    print(f"Races where stored rows != source total: {len(row_count_mismatches)} total ({len(unexplained_rows)} unexplained)")
    for item in row_count_mismatches:
        tag = f"EXPLAINED ({item['reason']})" if item["explained"] else "UNEXPLAINED"
        print(f"  - {item['race']}: source={item['source_total']} stored={item['stored_rows']} [{tag}]")
    print()

    unexplained_winners = [x for x in winner_anomalies if not x["explained"]]
    print(f"Races without exactly 1 winner: {len(winner_anomalies)} total ({len(unexplained_winners)} unexplained)")
    for item in winner_anomalies:
        tag = f"EXPLAINED ({item['reason']})" if item["explained"] else "UNEXPLAINED"
        print(f"  - {item['race']}: winners={item['winner_count']} {item['drivers']} [{tag}]")
    print()

    unexplained_pts = [x for x in points_mismatches if not x["explained"]]
    print(f"Drivers whose summed points != standings file: {len(points_mismatches)} total ({len(unexplained_pts)} unexplained)")
    for item in points_mismatches:
        tag = f"EXPLAINED ({item['reason']})" if item["explained"] else "UNEXPLAINED"
        print(f"  - {item['season']} {item['driver']}: standings={item['standings_points']} summed={item['summed_points']} [{tag}]")
    print()

    unexplained_wins = [x for x in wins_mismatches if not x["explained"]]
    print(f"Drivers whose summed wins != standings file: {len(wins_mismatches)} total ({len(unexplained_wins)} unexplained)")
    for item in wins_mismatches:
        tag = f"EXPLAINED ({item['reason']})" if item["explained"] else "UNEXPLAINED"
        print(f"  - {item['season']} {item['driver']}: standings={item['standings_wins']} summed={item['summed_wins']} [{tag}]")
    print()

    unexplained_ext = [x for x in driver_ext_diffs if not x["explained"]]
    print(f"Driver external count differences: {len(driver_ext_diffs)} total ({len(unexplained_ext)} unexplained)")
    for item in driver_ext_diffs:
        tag = f"EXPLAINED ({item['cause']}: {item['reason']})" if item["explained"] else "UNEXPLAINED"
        print(f"  - {item['key']}: archive={item['archive']} external={item['external']} [{tag}]")

    return 1 if unexplained_ext else 0


if __name__ == "__main__":
    raise SystemExit(main())
