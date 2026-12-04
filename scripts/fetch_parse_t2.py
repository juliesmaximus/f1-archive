#!/usr/bin/env python3
"""T2 Data Builder: Fetch and parse Wikipedia race/season pages and Wikidata race entities
for all 1,171 completed races (1950-2026), plus read-only Jolpica pit-stop count checks (2011-2026).

Strictly honours robots.txt and enforces >= 3.05s per host. Completely resumable.
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures
import glob
import json
import queue
import re
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib.http_client import fetch_json, fetch_text
from lib.wiki_race_parser import clean_text, parse_wikipedia_race_page

REPO_ROOT = Path(__file__).resolve().parent.parent
JOLPICA_BASE = "https://api.jolpi.ca/ergast/f1"


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def norm_name(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[^a-z0-9 ]+", " ", s.lower()).strip()
    return re.sub(r"\s+", " ", s)


def season_wiki_url(year: int) -> str:
    if year <= 1980:
        return f"https://en.wikipedia.org/wiki/{year}_Formula_One_season"
    return f"https://en.wikipedia.org/wiki/{year}_Formula_One_World_Championship"


def fetch_season_pages(target_years: set[str] | None = None, refresh: bool = False) -> dict[str, dict[str, Any]]:
    """Fetch and parse Wikipedia season summary tables."""
    season_summaries: dict[str, dict[str, Any]] = {}
    seasons_dir = REPO_ROOT / "seasons"
    years = sorted(d.name for d in seasons_dir.iterdir() if d.is_dir() and re.fullmatch(r"\d{4}", d.name))
    if target_years:
        years = [y for y in years if y in target_years]
    for yr in years:
        out_path = seasons_dir / yr / "wikipedia_season.json"
        if out_path.exists() and not refresh:
            season_summaries[yr] = json.loads(out_path.read_text(encoding="utf-8"))
            continue
        url = season_wiki_url(int(yr))
        try:
            html, meta = fetch_text(url)
        except Exception as e:
            print(f"[season {yr}] ERR {url}: {e}", flush=True)
            continue
        soup = BeautifulSoup(html, "lxml")
        qid_m = re.search(r'"wgWikibaseItemId":"(Q\d+)"', html)
        rounds: dict[str, Any] = {}
        for t in soup.find_all("table", class_="wikitable"):
            first_tr = t.find("tr")
            if not first_tr:
                continue
            hdrs = [clean_text(c.get_text(" ", strip=True)) for c in first_tr.find_all(["th", "td"])]
            h_low = [h.lower() for h in hdrs]
            if any("winning driver" in h for h in h_low) and any("pole position" in h or "fastest lap" in h for h in h_low):
                for tr in t.find_all("tr")[1:]:
                    cols = [clean_text(c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])]
                    if not cols or not re.fullmatch(r"\d+", cols[0]):
                        continue
                    row_map = {hdrs[i].lower(): cols[i] for i in range(min(len(hdrs), len(cols)))}
                    rnd = cols[0]
                    rounds[rnd] = {
                        "round": rnd,
                        "grand_prix": row_map.get("grand prix", ""),
                        "pole_position": row_map.get("pole position", ""),
                        "fastest_lap": row_map.get("fastest lap", ""),
                        "winning_driver": row_map.get("winning driver", ""),
                        "winning_constructor": row_map.get("winning constructor", ""),
                    }
                if rounds:
                    break
        doc = {
            "season": yr,
            "source_name": "Wikipedia",
            "source_url": url,
            "licence": "CC BY-SA 4.0",
            "retrieved_at": meta["retrieved_at"],
            "wikidata_qid": qid_m.group(1) if qid_m else None,
            "rounds": rounds,
        }
        out_path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        season_summaries[yr] = doc
        print(f"[season {yr}] parsed {len(rounds)} rounds", flush=True)
    return season_summaries


def match_driver_from_results(name: str, number: str, race_results: list[dict]) -> dict | None:
    n = norm_name(name)
    for row in race_results:
        drv = row.get("Driver", {})
        full = norm_name(f"{drv.get('givenName', '')} {drv.get('familyName', '')}")
        if full == n:
            return drv
    # Fallback: match by surname + number or unique surname
    for row in race_results:
        drv = row.get("Driver", {})
        fam = norm_name(drv.get("familyName", ""))
        if fam and fam in n and (not number or str(row.get("number", "")) == str(number)):
            return drv
    for row in race_results:
        drv = row.get("Driver", {})
        fam = norm_name(drv.get("familyName", ""))
        if fam and len(fam) > 3 and fam in n:
            return drv
    return None


def match_constructor_from_results(name: str, driver_id: str | None, race_results: list[dict]) -> dict | None:
    if driver_id:
        for row in race_results:
            if row.get("Driver", {}).get("driverId") == driver_id:
                return row.get("Constructor")
    n = norm_name(name)
    for row in race_results:
        con = row.get("Constructor", {})
        cn = norm_name(con.get("name", ""))
        if cn and (cn in n or n in cn):
            return con
    return None


def build_shared_drives_from_results(results_list: list[dict], wiki_shared: list[dict]) -> list[dict]:
    """Build structured shared-drive rows combining results.json splits with Wikipedia."""
    by_car: dict[tuple[str, str], list[dict]] = collections.defaultdict(list)
    for row in results_list:
        pos = str(row.get("positionText") or row.get("position") or "")
        num = str(row.get("number") or "")
        if pos and num:
            by_car[(pos, num)].append(row)

    out = []
    for (pos, num), grp in by_car.items():
        if len(grp) > 1:
            drivers = []
            tot_pts = 0.0
            for r in grp:
                pts = float(r.get("points", 0) or 0)
                tot_pts += pts
                drivers.append({
                    "driver_id": r["Driver"]["driverId"],
                    "driver_name": f"{r['Driver']['givenName']} {r['Driver']['familyName']}",
                    "points_awarded": pts,
                    "laps": r.get("laps"),
                    "status": r.get("status"),
                })
            out.append({
                "position": pos,
                "car_number": num,
                "constructor": grp[0]["Constructor"]["name"],
                "constructor_id": grp[0]["Constructor"]["constructorId"],
                "total_points_car": round(tot_pts, 4),
                "drivers": drivers,
                "source": "results.json + Wikipedia",
            })
    # Also include any Wikipedia-only shared drive not matched by car number
    seen_cars = {(x["position"], x["car_number"]) for x in out}
    for ws in wiki_shared:
        key = (str(ws.get("pos", "")), str(ws.get("number", "")))
        if key not in seen_cars:
            out.append({
                "position": ws.get("pos", ""),
                "car_number": ws.get("number", ""),
                "constructor": ws.get("constructor", ""),
                "drivers_raw": ws.get("drivers", []),
                "points_raw": ws.get("points_raw", ""),
                "source": "Wikipedia",
            })
    return out


def write_race_outputs(
    race_dir: Path,
    res_doc: dict,
    parsed: dict[str, Any],
    season_summary: dict[str, Any] | None,
) -> None:
    race_meta = res_doc["MRData"]["RaceTable"]["Races"][0]
    season = race_meta["season"]
    rnd = race_meta["round"]
    race_results = race_meta.get("Results", [])
    retrieved = parsed["retrieved_at"]
    src_url = parsed["source_url"]

    # 1. wikipedia_supplement.json
    (race_dir / "wikipedia_supplement.json").write_text(
        json.dumps(parsed, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    # 2. grid.json (every race 1950-2026)
    pole_eligible = parsed["grid_basis"] == "qualifying"
    grid_doc = {
        "season": season,
        "round": rnd,
        "race_name": race_meta["raceName"],
        "grid_basis": parsed["grid_basis"],
        "grid_basis_reason": parsed["grid_basis_reason"],
        "pole_eligible": pole_eligible,
        "pre_qualifying": parsed["pre_qualifying"],
        "qualifying": parsed["qualifying"],
        "starting_grid": parsed["starting_grid"],
        "wikidata_qid": parsed["wikidata_qid"],
        "source_name": "Wikipedia",
        "source_url": src_url,
        "licence": "CC BY-SA 4.0",
        "retrieved_at": retrieved,
    }
    (race_dir / "grid.json").write_text(
        json.dumps(grid_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    # 3. Populate qualifying.json if missing or empty
    q_path = race_dir / "qualifying.json"
    needs_quali = True
    if q_path.exists():
        try:
            q_existing = json.loads(q_path.read_text(encoding="utf-8"))
            qraces = q_existing.get("MRData", {}).get("RaceTable", {}).get("Races", [])
            if qraces and qraces[0].get("QualifyingResults"):
                needs_quali = False
        except Exception:
            pass
    if needs_quali and parsed["qualifying"]:
        q_rows = []
        for idx, row in enumerate(parsed["qualifying"], 1):
            drv_name = row.get("driver", "")
            num = str(row.get("no", ""))
            drv = match_driver_from_results(drv_name, num, race_results)
            con = match_constructor_from_results(row.get("constructor", ""), drv["driverId"] if drv else None, race_results)
            if drv is None:
                drv = {
                    "driverId": re.sub(r"[^a-z0-9]+", "_", norm_name(drv_name)).strip("_"),
                    "givenName": drv_name.split(" ")[0] if drv_name else "",
                    "familyName": " ".join(drv_name.split(" ")[1:]) if " " in drv_name else drv_name,
                }
            if con is None:
                cname = row.get("constructor", "")
                con = {
                    "constructorId": re.sub(r"[^a-z0-9]+", "_", norm_name(cname)).strip("_"),
                    "name": cname,
                }
            q_entry: dict[str, Any] = {
                "number": num,
                "position": str(row.get("pos") or idx),
                "Driver": drv,
                "Constructor": con,
            }
            for k_src, k_dst in [("q1", "Q1"), ("q2", "Q2"), ("q3", "Q3"), ("qualifying times / q1", "Q1"), ("qualifying times / q2", "Q2"), ("qualifying times / q3", "Q3"), ("time", "Q1"), ("time/gap", "Q1"), ("lap", "Q1"), ("lap times", "Q1")]:
                if k_src in row and row[k_src] and row[k_src] != "N/A" and k_dst not in q_entry:
                    q_entry[k_dst] = row[k_src]
            if "gap" in row and row["gap"]:
                q_entry["gap"] = row["gap"]
            q_rows.append(q_entry)

        q_doc = {
            "MRData": {
                "xmlns": "",
                "series": "f1",
                "url": src_url,
                "limit": str(len(q_rows)),
                "offset": "0",
                "total": str(len(q_rows)),
                "origin": "wikipedia",
                "source_name": "Wikipedia",
                "source_url": src_url,
                "licence": "CC BY-SA 4.0",
                "retrieved_at": retrieved,
                "grid_basis": parsed["grid_basis"],
                "RaceTable": {
                    "season": season,
                    "round": rnd,
                    "Races": [
                        {
                            "season": season,
                            "round": rnd,
                            "url": src_url,
                            "raceName": race_meta["raceName"],
                            "Circuit": race_meta["Circuit"],
                            "date": race_meta["date"],
                            "QualifyingResults": q_rows,
                        }
                    ],
                },
            }
        }
        q_path.write_text(json.dumps(q_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # 4. fastest_lap.json (every race 1950-2026)
    fl_res = next((x for x in race_results if x.get("FastestLap", {}).get("rank") == "1"), None)
    fl_ib = parsed["infobox"].get("fastest_lap")
    fl_season = (season_summary or {}).get("rounds", {}).get(str(rnd), {}).get("fastest_lap", "")

    fl_drivers = []
    fl_time = None
    fl_lap = None
    awarded = True

    if fl_ib:
        awarded = bool(fl_ib.get("awarded", True))
        fl_drivers = fl_ib.get("drivers", [])
        fl_time = fl_ib.get("time")
        fl_lap = fl_ib.get("lap")
    elif fl_res:
        fl_drivers = [f"{fl_res['Driver']['givenName']} {fl_res['Driver']['familyName']}"]
        fl_time = fl_res["FastestLap"].get("Time", {}).get("time")
        fl_lap = fl_res["FastestLap"].get("lap")
    elif fl_season:
        fl_drivers = [fl_season]

    # Map driver_ids
    fl_driver_objs = []
    for dname in fl_drivers:
        matched = match_driver_from_results(dname, "", race_results)
        fl_driver_objs.append({
            "name": dname,
            "driver_id": matched["driverId"] if matched else None,
        })

    # Cross-check with existing results.json FastestLap where available
    fl_verified = False
    if fl_res and fl_driver_objs:
        res_did = fl_res["Driver"]["driverId"]
        if any(d["driver_id"] == res_did for d in fl_driver_objs):
            fl_verified = True
    elif not awarded:
        fl_verified = True  # e.g. 2021 Belgium officially no fastest lap recognised

    fl_doc = {
        "season": season,
        "round": rnd,
        "race_name": race_meta["raceName"],
        "awarded": awarded,
        "driver": fl_driver_objs[0]["name"] if len(fl_driver_objs) == 1 else (fl_drivers if fl_drivers else None),
        "driver_id": fl_driver_objs[0]["driver_id"] if len(fl_driver_objs) == 1 else None,
        "drivers": fl_driver_objs,
        "time": fl_time,
        "lap": fl_lap,
        "season_summary_fastest_lap": fl_season or None,
        "results_json_fastest_lap": fl_res.get("FastestLap") if fl_res else None,
        "wikidata_qid": parsed["wikidata_qid"],
        "source_name": "Wikipedia",
        "source_url": src_url,
        "licence": "CC BY-SA 4.0",
        "retrieved_at": retrieved,
        "verified": fl_verified,
    }
    (race_dir / "fastest_lap.json").write_text(
        json.dumps(fl_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    # 5. Sprint & Sprint Qualifying (2021+)
    if int(season) >= 2021 and parsed["sprint_results"]:
        sp_path = race_dir / "sprint.json"
        needs_sp = True
        if sp_path.exists():
            try:
                sp_ex = json.loads(sp_path.read_text(encoding="utf-8"))
                sraces = sp_ex.get("MRData", {}).get("RaceTable", {}).get("Races", [])
                if sraces and sraces[0].get("SprintResults"):
                    needs_sp = False
            except Exception:
                pass
        if needs_sp:
            sp_rows = []
            for idx, row in enumerate(parsed["sprint_results"], 1):
                drv_name = row.get("driver", "")
                num = str(row.get("no", ""))
                drv = match_driver_from_results(drv_name, num, race_results)
                con = match_constructor_from_results(row.get("constructor", ""), drv["driverId"] if drv else None, race_results)
                if drv is None:
                    drv = {
                        "driverId": re.sub(r"[^a-z0-9]+", "_", norm_name(drv_name)).strip("_"),
                        "givenName": drv_name.split(" ")[0] if drv_name else "",
                        "familyName": " ".join(drv_name.split(" ")[1:]) if " " in drv_name else drv_name,
                    }
                if con is None:
                    cname = row.get("constructor", "")
                    con = {
                        "constructorId": re.sub(r"[^a-z0-9]+", "_", norm_name(cname)).strip("_"),
                        "name": cname,
                    }
                pos_txt = str(row.get("pos") or idx)
                pts_raw = str(row.get("points") or "0")
                pts_clean = re.sub(r"[^0-9.]", "", pts_raw) or "0"
                sp_rows.append({
                    "number": num,
                    "position": str(idx),
                    "positionText": "R" if pos_txt.upper() == "RET" else pos_txt,
                    "points": pts_clean,
                    "Driver": drv,
                    "Constructor": con,
                    "grid": re.sub(r"[^0-9]", "", str(row.get("grid", ""))) or "0",
                    "laps": str(row.get("laps", "")),
                    "status": str(row.get("time/retired", "")),
                })
            sp_doc = {
                "MRData": {
                    "xmlns": "",
                    "series": "f1",
                    "url": src_url,
                    "limit": str(len(sp_rows)),
                    "offset": "0",
                    "total": str(len(sp_rows)),
                    "origin": "wikipedia",
                    "source_name": "Wikipedia",
                    "source_url": src_url,
                    "licence": "CC BY-SA 4.0",
                    "retrieved_at": retrieved,
                    "RaceTable": {
                        "season": season,
                        "round": rnd,
                        "Races": [
                            {
                                "season": season,
                                "round": rnd,
                                "url": src_url,
                                "raceName": race_meta["raceName"],
                                "Circuit": race_meta["Circuit"],
                                "date": race_meta["date"],
                                "SprintResults": sp_rows,
                            }
                        ],
                    },
                }
            }
            sp_path.write_text(json.dumps(sp_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if int(season) >= 2021 and parsed["sprint_qualifying"]:
        sq_doc = {
            "season": season,
            "round": rnd,
            "race_name": race_meta["raceName"],
            "rows": parsed["sprint_qualifying"],
            "origin": "wikipedia",
            "source_name": "Wikipedia",
            "source_url": src_url,
            "licence": "CC BY-SA 4.0",
            "retrieved_at": retrieved,
        }
        (race_dir / "sprint_qualifying.json").write_text(
            json.dumps(sq_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )

    # 6. penalties_and_status.json
    non_fin_results = []
    for row in race_results:
        st = row.get("status", "")
        pos_txt = str(row.get("positionText", ""))
        if st != "Finished" and not st.startswith("+") or pos_txt in ("R", "D", "W", "F", "N", "E"):
            non_fin_results.append({
                "position": row.get("position"),
                "position_text": pos_txt,
                "number": row.get("number"),
                "driver_id": row["Driver"]["driverId"],
                "driver_name": f"{row['Driver']['givenName']} {row['Driver']['familyName']}",
                "constructor_id": row["Constructor"]["constructorId"],
                "laps": row.get("laps"),
                "status": st,
            })

    shared_drives = build_shared_drives_from_results(race_results, parsed["shared_drives_wiki"])

    pen_doc = {
        "season": season,
        "round": rnd,
        "race_name": race_meta["raceName"],
        "penalties_and_disqualifications": parsed["penalties_and_dsq"],
        "non_finishers_classification": non_fin_results,
        "non_finishers_wikipedia": parsed["non_finishers"],
        "shared_drives": shared_drives,
        "source_name": "Wikipedia",
        "source_url": src_url,
        "licence": "CC BY-SA 4.0",
        "retrieved_at": retrieved,
    }
    (race_dir / "penalties_and_status.json").write_text(
        json.dumps(pen_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def process_wikidata_worker(q: queue.Queue[tuple[Path, str] | None]) -> int:
    count = 0
    while True:
        item = q.get()
        if item is None:
            q.task_done()
            break
        race_dir, qid = item
        out_path = race_dir / "wikidata_race.json"
        if not out_path.exists():
            wd_url = f"https://www.wikidata.org/wiki/Special:EntityData/{qid}.json"
            try:
                data, meta = fetch_json(wd_url)
                ent = data.get("entities", {}).get(qid, {})
                claims = ent.get("claims", {})

                def claim_ids(prop: str) -> list[str]:
                    vals = []
                    for c in claims.get(prop, []):
                        dv = c.get("mainsnak", {}).get("datavalue", {})
                        if dv.get("type") == "wikibase-entityid":
                            vals.append(dv["value"]["id"])
                    return vals

                def claim_times(prop: str) -> list[str]:
                    vals = []
                    for c in claims.get(prop, []):
                        dv = c.get("mainsnak", {}).get("datavalue", {})
                        if dv.get("type") == "time":
                            vals.append(dv["value"]["time"])
                    return vals

                wd_doc = {
                    "qid": qid,
                    "source_name": "Wikidata",
                    "source_url": wd_url,
                    "licence": "CC0",
                    "retrieved_at": meta["retrieved_at"],
                    "label_en": ent.get("labels", {}).get("en", {}).get("value"),
                    "point_in_time": claim_times("P585"),
                    "start_time": claim_times("P580"),
                    "end_time": claim_times("P582"),
                    "winners": claim_ids("P1346"),
                    "pole_position": claim_ids("P3764"),
                    "fastest_lap": claim_ids("P5053"),
                    "location": claim_ids("P276"),
                }
                out_path.write_text(json.dumps(wd_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                count += 1
            except Exception as e:
                print(f"[wikidata {qid}] ERR: {e}", flush=True)
        q.task_done()
    return count


def process_pitstop_gaps_worker(pit_jobs: list[tuple[str, str, str]]) -> dict[str, Any]:
    gaps: dict[str, Any] = {}
    gaps_path = REPO_ROOT / "audit/gaps.json"
    if gaps_path.exists():
        try:
            existing = json.loads(gaps_path.read_text(encoding="utf-8"))
            gaps = existing.get("pit_stops", {})
        except Exception:
            pass

    for season, rnd, slug in pit_jobs:
        key = f"{season}/{slug}"
        if key in gaps and "crosscheck_count" in gaps[key]:
            continue
        url = f"{JOLPICA_BASE}/{season}/{rnd}/pitstops.json?limit=1"
        try:
            d, meta = fetch_json(url)
            cnt = int(d["MRData"].get("total", 0))
            gaps[key] = {
                "reason": (
                    f"Wikipedia does not publish pit-stop lap/duration tables; per licence policy "
                    f"Jolpica pit-stop rows are not copied into new files. Cross-check count only: Jolpica reports {cnt} pit stops."
                ),
                "crosscheck_source_url": url,
                "crosscheck_count": cnt,
                "retrieved_at": meta["retrieved_at"],
            }
        except Exception as e:
            gaps[key] = {
                "reason": f"Wikipedia does not publish pit-stop tables; Jolpica cross-check failed: {e}",
                "crosscheck_source_url": url,
                "retrieved_at": utc_now(),
            }
    return gaps


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seasons", default="", help="Comma-separated seasons to process (defaults to all)")
    parser.add_argument("--refresh-season-pages", action="store_true", help="Re-fetch Wikipedia season pages for target seasons")
    parser.add_argument("--rebuild-gaps", action="store_true", help="Rebuild audit/gaps.json pit_gaps legacy check")
    args = parser.parse_args()
    target_years = {s.strip() for s in args.seasons.split(",") if s.strip()} if args.seasons.strip() else None

    print("=== T2 Phase A: Season pages ===", flush=True)
    season_summaries = fetch_season_pages(target_years=target_years, refresh=args.refresh_season_pages)

    race_files = sorted(glob.glob(str(REPO_ROOT / "seasons/*/races/*/results.json")))
    race_jobs: list[tuple[Path, dict, str]] = []
    pit_jobs: list[tuple[str, str, str]] = []

    for rf in race_files:
        p = Path(rf)
        d = json.loads(p.read_text(encoding="utf-8"))
        races = d.get("MRData", {}).get("RaceTable", {}).get("Races", [])
        if not races or not races[0].get("Results"):
            continue
        r = races[0]
        season = r["season"]
        if target_years and season not in target_years:
            continue
        rnd = r["round"]
        url = r.get("url", "")
        if url.startswith("http://"):
            url = "https://" + url[len("http://"):]
        if season == "2026" and rnd == "7" and url.endswith("2026_Barcelona-Catalunya"):
            url = "https://en.wikipedia.org/wiki/2026_Barcelona-Catalunya_Grand_Prix"
        race_jobs.append((p.parent, d, url))

        if int(season) >= 2011:
            pit_path = p.parent / "pitstops.json"
            has_pit = False
            if pit_path.exists():
                try:
                    pd = json.loads(pit_path.read_text(encoding="utf-8"))
                    pr = pd.get("MRData", {}).get("RaceTable", {}).get("Races", [])
                    if pr and pr[0].get("PitStops"):
                        has_pit = True
                except Exception:
                    pass
            if not has_pit:
                pit_jobs.append((season, rnd, p.parent.name))

    print(f"=== T2 Phase B: {len(race_jobs)} races, {len(pit_jobs)} pit-stop count checks ===", flush=True)

    wd_queue: queue.Queue[tuple[Path, str] | None] = queue.Queue()

    def run_wiki_races() -> int:
        done = 0
        for idx, (rdir, res_doc, url) in enumerate(race_jobs, 1):
            season = res_doc["MRData"]["RaceTable"]["Races"][0]["season"]
            supp_path = rdir / "wikipedia_supplement.json"
            fl_path = rdir / "fastest_lap.json"
            pen_path = rdir / "penalties_and_status.json"
            grid_path = rdir / "grid.json"

            if supp_path.exists() and fl_path.exists() and pen_path.exists() and grid_path.exists():
                supp = json.loads(supp_path.read_text(encoding="utf-8"))
                qid = supp.get("wikidata_qid")
                if qid and not (rdir / "wikidata_race.json").exists():
                    wd_queue.put((rdir, qid))
                done += 1
                continue

            try:
                html, meta = fetch_text(url)
                parsed = parse_wikipedia_race_page(html, url, meta["retrieved_at"])
                write_race_outputs(rdir, res_doc, parsed, season_summaries.get(season))
                if parsed.get("wikidata_qid"):
                    wd_queue.put((rdir, parsed["wikidata_qid"]))
                done += 1
                if idx % 25 == 0 or idx == len(race_jobs):
                    print(f"[wiki races] {idx}/{len(race_jobs)} ({season} {rdir.name})", flush=True)
            except Exception as e:
                print(f"[wiki races] ERR {season} {rdir.name} ({url}): {e}", flush=True)
        wd_queue.put(None)
        return done

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        f_wiki = pool.submit(run_wiki_races)
        f_wd = pool.submit(process_wikidata_worker, wd_queue)
        f_pit = pool.submit(process_pitstop_gaps_worker, pit_jobs) if args.rebuild_gaps else None

        wiki_done = f_wiki.result()
        wd_done = f_wd.result()
        pit_gaps = f_pit.result() if f_pit else {}

    if args.rebuild_gaps:
        gaps_doc = {
            "updated_at": utc_now(),
            "pit_stops": dict(sorted(pit_gaps.items())),
        }
        (REPO_ROOT / "audit/gaps.json").write_text(
            json.dumps(gaps_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    print(f"=== T2 Complete: wiki={wiki_done}, wikidata={wd_done}, pit_gaps={len(pit_gaps)} ===", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
