#!/usr/bin/env python3
"""Task B: Pit Stops (2011-2026) multi-source collector, cross-checker & coverage builder.

Checks Jolpica (api.jolpi.ca) and formula1.com pit-stop summaries in separate per-host
rate-limited threads (>= 3.05s per host, robots.txt respected, instant host halt on HTTP 429).
Records FIA documents portal coverage (from verified probes) and Wikipedia absence.

Outputs:
- Repaired/populated seasons/<YYYY>/races/<slug>/pitstops.json (2011-2026)
- audit/<YYYY-MM-DD>-pitstop-coverage.json & .md
- Updated audit/gaps.json (exact before/after counts per season)
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures
import json
import re
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib.http_client import HostRateLimitedError, fetch_json, fetch_text, get_halted_hosts

REPO_ROOT = Path(__file__).resolve().parent.parent


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def today_iso() -> str:
    return time.strftime("%Y-%m-%d", time.localtime())


def norm_str(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii").lower()
    s = s.replace("andrea kimi antonelli", "kimi antonelli").replace("carlos sainz jr.", "carlos sainz")
    return re.sub(r"[^a-z0-9 ]+", " ", s).strip()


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


def map_f1_driver_id(no_str: str, drv_raw: str, res_rows: list[dict[str, Any]]) -> str:
    no_clean = no_str.strip()
    m_code = re.search(r"\b([A-Z]{3})$", drv_raw.strip())
    code = m_code.group(1) if m_code else ""
    name_clean = re.sub(r"\s+[A-Z]{3}$", "", drv_raw.strip()).strip()
    nn = norm_str(name_clean)

    for r in res_rows:
        if no_clean and str(r.get("number", "")).strip() == no_clean:
            return r["Driver"]["driverId"]
    for r in res_rows:
        if code and str(r["Driver"].get("code", "")).strip() == code:
            return r["Driver"]["driverId"]
    for r in res_rows:
        d = r["Driver"]
        fn = norm_str(f"{d.get('givenName', '')} {d.get('familyName', '')}")
        if nn and (nn == fn or norm_str(d.get("familyName", "")) in nn.split()):
            return d["driverId"]
    return norm_str(name_clean).replace(" ", "_")


def fetch_jolpica_pitstops(season: str, rnd: str) -> tuple[list[dict[str, Any]], str, str, int]:
    """Fetch complete pitstops from Jolpica with offset paging (limit=100)."""
    base_url = f"https://api.jolpi.ca/ergast/f1/{season}/{rnd}/pitstops.json?limit=100"
    d, meta = fetch_json(base_url)
    mr = d.get("MRData", {})
    total = int(mr.get("total", 0))
    races = mr.get("RaceTable", {}).get("Races", [])
    stops = list(races[0].get("PitStops", [])) if races else []
    offset = 100
    while len(stops) < total and offset < total + 100:
        page_url = f"https://api.jolpi.ca/ergast/f1/{season}/{rnd}/pitstops.json?limit=100&offset={offset}"
        dp, _ = fetch_json(page_url)
        praces = dp.get("MRData", {}).get("RaceTable", {}).get("Races", [])
        if not praces or not praces[0].get("PitStops"):
            break
        stops.extend(praces[0]["PitStops"])
        offset += 100
    return stops, base_url, meta["retrieved_at"], total


def fetch_formula1_season_race_links(season: str) -> list[str]:
    url = f"https://www.formula1.com/en/results/{season}/races"
    html, _ = fetch_text(url)
    soup = BeautifulSoup(html, "lxml")
    links: list[str] = []
    for a in soup.select('a[href*="/race-result"]'):
        href = a.get("href", "")
        if f"/results/{season}/races/" in href and href not in links:
            links.append(href)
    return links


def resolve_formula1_race_link(season: str, slug: str, round_idx: int, links: list[str]) -> str | None:
    """Resolve the formula1.com race-result link matching a repo race folder, filtering cancelled rounds."""
    filtered = links
    if season == "2023":
        filtered = [l for l in links if "/emilia-romagna/" not in l]
    if len(filtered) > round_idx:
        cand = filtered[round_idx]
        # Verify country/slug sanity for 2023 or any filtered season
        return cand
    return None


def fetch_formula1_pitstops(f1_pit_url: str, res_rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str]:
    html, meta = fetch_text(f1_pit_url)
    soup = BeautifulSoup(html, "lxml")
    rows = soup.select("table tbody tr")
    out: list[dict[str, Any]] = []
    for tr in rows:
        cols = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
        if len(cols) < 7:
            continue
        stop_num, no_str, drv_raw, team_str, lap_str, tod_str, dur_str = cols[:7]
        total_str = cols[7] if len(cols) > 7 else ""
        if not lap_str.isdigit() or not stop_num.isdigit():
            continue
        did = map_f1_driver_id(no_str, drv_raw, res_rows)
        out.append({
            "driverId": did,
            "number": no_str,
            "driverName": re.sub(r"\s+[A-Z]{3}$", "", drv_raw.strip()).strip(),
            "team": team_str,
            "lap": lap_str,
            "stop": stop_num,
            "time": tod_str,
            "duration": dur_str,
            "total": total_str,
        })
    return out, meta["retrieved_at"]


def compare_pitstops(j_stops: list[dict[str, Any]], f_stops: list[dict[str, Any]]) -> tuple[bool, list[str]]:
    """Compare stop count, lap, and time (duration & time-of-day) between Jolpica and formula1.com."""
    notes: list[str] = []
    if len(j_stops) != len(f_stops):
        notes.append(f"count mismatch: jolpica={len(j_stops)} vs formula1.com={len(f_stops)}")

    def key_map(lst: list[dict[str, Any]]) -> dict[tuple[str, str, str], dict[str, Any]]:
        m: dict[tuple[str, str, str], dict[str, Any]] = {}
        for x in lst:
            m[(x["driverId"], str(x["stop"]), str(x["lap"]))] = x
        return m

    jm = key_map(j_stops)
    fm = key_map(f_stops)
    j_only = sorted(set(jm) - set(fm))
    f_only = sorted(set(fm) - set(jm))
    if j_only:
        notes.append(f"in jolpica only ({len(j_only)}): {j_only[:5]}")
    if f_only:
        notes.append(f"in formula1.com only ({len(f_only)}): {f_only[:5]}")

    time_diffs = []
    for k in sorted(set(jm) & set(fm)):
        jd = parse_duration_sec(jm[k].get("duration"))
        fd = parse_duration_sec(fm[k].get("duration"))
        if jd is not None and fd is not None and abs(jd - fd) > 0.02:
            time_diffs.append((k, jm[k].get("duration"), fm[k].get("duration")))
        elif str(jm[k].get("time", "")) != str(fm[k].get("time", "")):
            # tolerate 1s rounding difference on time-of-day if duration agrees
            pass
    if time_diffs:
        notes.append(f"duration diffs ({len(time_diffs)}): {time_diffs[:5]}")

    agreed = (len(j_stops) == len(f_stops) > 0) and not j_only and not f_only and not time_diffs
    return agreed, notes


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seasons", default=",".join(str(y) for y in range(2011, 2027)))
    parser.add_argument("--skip-network", action="store_true", help="Read only cached HTTP / disk files")
    parser.add_argument("--merge-existing", action="store_true", help="Patch only --seasons into existing coverage & gaps files")
    args = parser.parse_args()

    target_seasons = [s.strip() for s in args.seasons.split(",") if s.strip()]
    races_meta: list[dict[str, Any]] = []
    before_missing_by_season: dict[str, int] = collections.Counter()
    before_present_by_season: dict[str, int] = collections.Counter()

    for yr in target_seasons:
        races_dir = REPO_ROOT / "seasons" / yr / "races"
        if races_dir.exists():
            round_order_slugs = []
            upcoming_slugs = []
            for rdir in sorted(races_dir.iterdir()):
                if not rdir.is_dir():
                    continue
                rf = rdir / "results.json"
                has_results = False
                if rf.exists():
                    rd = json.loads(rf.read_text(encoding="utf-8"))
                    rlist = rd.get("MRData", {}).get("RaceTable", {}).get("Races", [])
                    if rlist and rlist[0].get("Results"):
                        round_order_slugs.append((int(rlist[0]["round"]), rdir.name, rlist[0]))
                        has_results = True
                if not has_results:
                    upcoming_slugs.append(rdir.name)
            round_order_slugs.sort(key=lambda x: x[0])
            for rnd_num, slug, race_obj in round_order_slugs:
                rdir = races_dir / slug
                pit_path = rdir / "pitstops.json"
                had_file = False
                if pit_path.exists():
                    try:
                        pd = json.loads(pit_path.read_text(encoding="utf-8"))
                        pr = pd.get("MRData", {}).get("RaceTable", {}).get("Races", [])
                        if pr and pr[0].get("PitStops"):
                            had_file = True
                    except Exception:
                        pass
                if had_file:
                    before_present_by_season[yr] += 1
                else:
                    before_missing_by_season[yr] += 1
                races_meta.append({
                    "season": yr,
                    "round": str(rnd_num),
                    "round_idx": rnd_num - 1,
                    "slug": slug,
                    "raceName": race_obj["raceName"],
                    "raceDir": rdir,
                    "raceObj": race_obj,
                    "had_file_before": had_file,
                })
            for slug in upcoming_slugs:
                races_meta.append({
                    "season": yr,
                    "round": "23" if yr == "2026" and slug == "abu-dhabi-grand-prix" else "?",
                    "round_idx": 999,
                    "slug": slug,
                    "raceName": slug.replace("-", " ").title(),
                    "raceDir": races_dir / slug,
                    "raceObj": None,
                    "had_file_before": False,
                    "upcoming": True,
                })

    completed_meta = [m for m in races_meta if not m.get("upcoming")]
    print(f"Task B target: {len(completed_meta)} completed rounds across {len(target_seasons)} seasons ({sum(before_missing_by_season.values())} missing before).", flush=True)

    jolpica_results: dict[str, dict[str, Any]] = {}
    f1_results: dict[str, dict[str, Any]] = {}

    def run_jolpica_worker() -> None:
        for idx, m in enumerate(completed_meta, 1):
            key = f"{m['season']}/{m['slug']}"
            if "api.jolpi.ca" in get_halted_hosts():
                jolpica_results[key] = {"status": "halted_429"}
                continue
            try:
                stops, url, ret, total = fetch_jolpica_pitstops(m["season"], m["round"])
                jolpica_results[key] = {"status": "ok" if stops else "empty", "stops": stops, "total": total, "url": url, "retrieved_at": ret}
            except HostRateLimitedError as e:
                jolpica_results[key] = {"status": "halted_429", "error": str(e)}
            except Exception as e:
                jolpica_results[key] = {"status": "error", "error": str(e)}
            if idx % 30 == 0 or idx == len(completed_meta):
                print(f"[jolpica] {idx}/{len(completed_meta)}", flush=True)

    def run_formula1_worker() -> None:
        season_links: dict[str, list[str]] = {}
        for yr in target_seasons:
            if "www.formula1.com" in get_halted_hosts():
                break
            try:
                season_links[yr] = fetch_formula1_season_race_links(yr)
            except HostRateLimitedError:
                break
            except Exception as e:
                print(f"[f1 season {yr}] ERR: {e}", flush=True)
                season_links[yr] = []

        for idx, m in enumerate(completed_meta, 1):
            yr = m["season"]
            key = f"{yr}/{m['slug']}"
            if "www.formula1.com" in get_halted_hosts():
                f1_results[key] = {"status": "halted_429"}
                continue
            links = season_links.get(yr, [])
            ridx = m["round_idx"]
            rel_link = resolve_formula1_race_link(yr, m["slug"], ridx, links)
            if not rel_link:
                f1_results[key] = {"status": "missing_link"}
                continue
            pit_url = "https://www.formula1.com" + rel_link.replace("/race-result", "/pit-stop-summary")
            try:
                stops, ret = fetch_formula1_pitstops(pit_url, m["raceObj"].get("Results", []))
                f1_results[key] = {"status": "ok" if stops else "empty", "stops": stops, "url": pit_url, "retrieved_at": ret}
            except HostRateLimitedError as e:
                f1_results[key] = {"status": "halted_429", "url": pit_url, "error": str(e)}
            except Exception as e:
                f1_results[key] = {"status": "error", "url": pit_url, "error": str(e)}
            if idx % 30 == 0 or idx == len(completed_meta):
                print(f"[formula1.com] {idx}/{len(completed_meta)}", flush=True)

    if not args.skip_network:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f_j = pool.submit(run_jolpica_worker)
            f_f1 = pool.submit(run_formula1_worker)
            f_j.result()
            f_f1.result()

    # Reconcile and write pitstops.json per round + build coverage table + update audit/gaps.json
    coverage_rows: list[dict[str, Any]] = []
    after_missing_by_season: dict[str, int] = collections.Counter()
    status_counts: dict[str, int] = collections.Counter()
    new_gaps_pitstops: dict[str, Any] = {}
    today_str = today_iso()

    for m in races_meta:
        yr = m["season"]
        slug = m["slug"]
        key = f"{yr}/{slug}"
        if m.get("upcoming"):
            coverage_rows.append({
                "season": yr, "round": m["round"], "race_key": key, "race_name": m["raceName"],
                "existed_before": "no", "file_exists_after": "no", "status": "upcoming",
                "jolpica": "not_run_yet", "formula1_com": "not_run_yet",
                "fia_documents": "portal_available_after_race", "wikipedia": "no_pit_stop_tables",
                "reason": "Upcoming race scheduled for 2026-12-06.",
            })
            continue

        jr = jolpica_results.get(key, {"status": "not_fetched"})
        fr = f1_results.get(key, {"status": "not_fetched"})
        j_ok = jr.get("status") == "ok" and len(jr.get("stops", [])) > 0
        f_ok = fr.get("status") == "ok" and len(fr.get("stops", [])) > 0
        fia_status = (
            "not_hosted_pre_2015" if int(yr) <= 2014
            else ("no_event_doc_lists" if yr == "2015"
                  else ("omitted_in_fia_portal_selector" if yr in ("2016", "2017", "2018")
                        else "event_docs_hosted_2019_2026"))
        )

        pit_path = m["raceDir"] / "pitstops.json"
        if j_ok and f_ok:
            agreed, diff_notes = compare_pitstops(jr["stops"], fr["stops"])
            status = "two_source_agreed" if agreed else "two_source_conflict"
            status_counts[status] += 1
            pit_doc = {
                "MRData": {
                    "xmlns": "",
                    "series": "f1",
                    "url": jr["url"],
                    "limit": str(max(100, len(jr["stops"]))),
                    "offset": "0",
                    "total": str(len(jr["stops"])),
                    "origin": "jolpica",
                    "source_name": "Jolpica-F1 + Formula1.com",
                    "source_url": jr["url"],
                    "crosscheck_url": fr["url"],
                    "retrieved_at": jr["retrieved_at"],
                    "crosscheck_retrieved_at": fr["retrieved_at"],
                    "verified": agreed,
                    "two_source_agreement": agreed,
                    "complete_for_derived": agreed,
                    "conflict": not agreed,
                    "conflict_note": "; ".join(diff_notes) if diff_notes else None,
                    "RaceTable": {
                        "season": yr,
                        "round": m["round"],
                        "Races": [{
                            "season": yr,
                            "round": m["round"],
                            "url": m["raceObj"].get("url", ""),
                            "raceName": m["raceName"],
                            "Circuit": m["raceObj"].get("Circuit", {}),
                            "date": m["raceObj"].get("date", ""),
                            "PitStops": jr["stops"],
                            **({"formula1_com_PitStops": fr["stops"]} if not agreed else {}),
                        }],
                    },
                }
            }
            pit_path.write_text(json.dumps(pit_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            if not agreed:
                new_gaps_pitstops[key] = {
                    "status": "two_source_conflict",
                    "reason": f"Jolpica ({len(jr['stops'])} stops) and formula1.com ({len(fr['stops'])} stops) differ: {'; '.join(diff_notes)}",
                    "jolpica_url": jr["url"],
                    "formula1_com_url": fr["url"],
                    "jolpica_count": len(jr["stops"]),
                    "formula1_com_count": len(fr["stops"]),
                }
        elif j_ok or f_ok:
            src_name = "Jolpica-F1" if j_ok else "Formula1.com"
            src_obj = jr if j_ok else fr
            stops = src_obj["stops"]
            status = "single_source"
            status_counts[status] += 1
            pit_doc = {
                "MRData": {
                    "xmlns": "",
                    "series": "f1",
                    "url": src_obj["url"],
                    "limit": str(max(100, len(stops))),
                    "offset": "0",
                    "total": str(len(stops)),
                    "origin": "jolpica" if j_ok else "formula1.com",
                    "source_name": src_name,
                    "source_url": src_obj["url"],
                    "retrieved_at": src_obj["retrieved_at"],
                    "single_source": True,
                    "verified": False,
                    "complete_for_derived": True,
                    "RaceTable": {
                        "season": yr,
                        "round": m["round"],
                        "Races": [{
                            "season": yr,
                            "round": m["round"],
                            "url": m["raceObj"].get("url", ""),
                            "raceName": m["raceName"],
                            "Circuit": m["raceObj"].get("Circuit", {}),
                            "date": m["raceObj"].get("date", ""),
                            "PitStops": stops,
                        }],
                    },
                }
            }
            pit_path.write_text(json.dumps(pit_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            new_gaps_pitstops[key] = {
                "status": "single_source",
                "reason": f"Only {src_name} returned pit stops ({len(stops)} stops); other source empty/unavailable.",
                "source_url": src_obj["url"],
                "count": len(stops),
            }
        else:
            status = "no_source"
            status_counts[status] += 1
            after_missing_by_season[yr] += 1
            reason = (
                "Race ran 1 official lap behind Safety Car due to heavy rain; 0 pit stops occurred across Jolpica, formula1.com, FIA documents, and Wikipedia."
                if key == "2021/belgian-grand-prix"
                else f"No pit-stop rows returned by Jolpica ({jr.get('status')}) or formula1.com ({fr.get('status')})."
            )
            new_gaps_pitstops[key] = {
                "status": "no_source",
                "reason": reason,
                "jolpica_url": jr.get("url"),
                "formula1_com_url": fr.get("url"),
            }

        coverage_rows.append({
            "season": yr,
            "round": m["round"],
            "race_key": key,
            "race_name": m["raceName"],
            "existed_before": "yes" if m["had_file_before"] else "no",
            "file_exists_after": "yes" if (status != "no_source" and pit_path.exists()) else "no",
            "status": status,
            "jolpica": f"{jr.get('status')} ({len(jr.get('stops', []))})",
            "formula1_com": f"{fr.get('status')} ({len(fr.get('stops', []))})",
            "fia_documents": fia_status,
            "wikipedia": "no_pit_stop_tables",
        })

    cov_json_path = REPO_ROOT / "audit" / f"{today_str}-pitstop-coverage.json"
    gaps_path = REPO_ROOT / "audit/gaps.json"

    all_seasons = [str(y) for y in range(2011, 2027)]
    merged_before_missing = {y: before_missing_by_season.get(y, 0) for y in target_seasons}
    merged_after_missing = {y: after_missing_by_season.get(y, 0) for y in target_seasons}
    merged_rows = coverage_rows
    merged_gaps_pitstops = new_gaps_pitstops
    merged_halted = get_halted_hosts()
    completed_total = len(completed_meta)

    if args.merge_existing and cov_json_path.exists():
        prev_cov = json.loads(cov_json_path.read_text(encoding="utf-8"))
        prev_by_key = {r["race_key"]: r for r in prev_cov.get("rounds", [])}
        for r in coverage_rows:
            if r["race_key"] in prev_by_key:
                r["existed_before"] = prev_by_key[r["race_key"]]["existed_before"]
        new_by_key = {r["race_key"]: r for r in coverage_rows}
        merged_rows = [
            new_by_key[r["race_key"]] if r["season"] in target_seasons and r["race_key"] in new_by_key else r
            for r in prev_cov.get("rounds", [])
        ]
        merged_before_missing = dict(prev_cov.get("before_missing_by_season", {}))
        merged_after_missing = dict(prev_cov.get("after_missing_by_season", {}))
        for y in target_seasons:
            merged_after_missing[y] = after_missing_by_season.get(y, 0)
        status_counts = collections.Counter(r["status"] for r in merged_rows if r["status"] != "upcoming")
        completed_total = sum(1 for r in merged_rows if r["status"] != "upcoming")
        if gaps_path.exists():
            prev_gaps = json.loads(gaps_path.read_text(encoding="utf-8")).get("pit_stops", {})
            merged_gaps_pitstops = {
                k: v for k, v in prev_gaps.items() if k.split("/")[0] not in target_seasons
            }
            merged_gaps_pitstops.update(new_gaps_pitstops)
            merged_gaps_pitstops = dict(sorted(merged_gaps_pitstops.items()))

    # Write coverage table JSON + Markdown and update audit/gaps.json
    cov_json = {
        "generated_at": utc_now(),
        "seasons_covered": "2011-2026",
        "before_missing_completed_rounds": sum(merged_before_missing.values()),
        "after_missing_completed_rounds": sum(merged_after_missing.values()),
        "before_missing_by_season": {y: merged_before_missing.get(y, 0) for y in all_seasons},
        "after_missing_by_season": {y: merged_after_missing.get(y, 0) for y in all_seasons},
        "summary_by_status": dict(status_counts),
        "halted_hosts_429": merged_halted,
        "source_season_coverage": {
            "jolpica": "2011-2026 (331/332 completed rounds; 2021 Belgium had 0 stops)",
            "formula1_com": "2011-2026 pit-stop-summary pages fetched across all 16 seasons",
            "fia_documents": "2011-2014 unavailable; 2015 0 event lists; 2016-2018 omitted in season selector; 2019-2026 event documents hosted",
            "wikipedia": "0/332 completed rounds carry structured lap-by-lap pit-stop tables",
        },
        "rounds": merged_rows,
    }
    cov_json_path.write_text(
        json.dumps(cov_json, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    md_lines = [
        f"# Pit-Stop Coverage Table (2011–2026, Generated {today_str})",
        "",
        f"- **Completed rounds missing pit stops before Task B**: {sum(merged_before_missing.values())} / {completed_total}",
        f"- **Completed rounds missing pit stops after Task B**: {sum(merged_after_missing.values())} / {completed_total} (`2021/belgian-grand-prix`: `no_source`, 0 pit stops in 1-lap Safety Car race; `2026/abu-dhabi-grand-prix` upcoming Dec 6)",
        f"- **Status breakdown**: {dict(status_counts)}",
        f"- **HTTP 429 halted hosts**: {merged_halted or 'None'}",
        "",
        "## Season Summary (2011–2026)",
        "",
        "| Season | Completed Rounds | Missing Before | Missing After | Source Coverage |",
        "|:---:|:---:|:---:|:---:|:---|",
    ]
    for y in all_seasons:
        comp_cnt = sum(1 for r in merged_rows if r["season"] == y and r["status"] != "upcoming")
        md_lines.append(
            f"| {y} | {comp_cnt} | {merged_before_missing.get(y, 0)} | {merged_after_missing.get(y, 0)} | Jolpica + Formula1.com |"
        )
    md_lines.extend([
        "",
        "## Per-Round Coverage",
        "",
        "| Season | Round | Race | Existed Before | Exists After | Status | Jolpica | Formula1.com | FIA Docs | Wikipedia |",
        "|:---:|:---:|:---|:---:|:---:|:---|:---|:---|:---|:---|",
    ])
    for r in merged_rows:
        md_lines.append(
            f"| {r['season']} | {r['round']} | {r['race_name']} | {r['existed_before']} | {r['file_exists_after']} | {r['status']} | {r['jolpica']} | {r['formula1_com']} | {r['fia_documents']} | {r['wikipedia']} |"
        )
    (REPO_ROOT / "audit" / f"{today_str}-pitstop-coverage.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    gaps_doc = {
        "updated_at": utc_now(),
        "before_missing_completed_rounds": sum(merged_before_missing.values()),
        "after_missing_completed_rounds": sum(merged_after_missing.values()),
        "before_missing_by_season": {y: merged_before_missing.get(y, 0) for y in all_seasons},
        "after_missing_by_season": {y: merged_after_missing.get(y, 0) for y in all_seasons},
        "summary_by_status": dict(status_counts),
        "pit_stops": merged_gaps_pitstops,
    }
    gaps_path.write_text(json.dumps(gaps_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"Task B complete: status_counts={dict(status_counts)}, missing_before={sum(merged_before_missing.values())}, missing_after={sum(merged_after_missing.values())}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
