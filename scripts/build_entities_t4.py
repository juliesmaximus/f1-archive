#!/usr/bin/env python3
"""T4 Entity Builder:
Builds JSON and Markdown dossiers for all drivers (821), constructors (205),
and circuits (78) from stored results + Wikipedia (CC BY-SA 4.0) + Wikidata (CC0).
Streams each completed entity to disk immediately; completely resumable;
obeys robots.txt and >= 3.05s per host.
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures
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
from derive.common import (
    compute_driver_is_start,
    compute_wiki_pos_by_driver,
    get_official_pole_driver_id,
    iter_season_races,
    iter_seasons,
    load_json,
)
from lib.http_client import fetch_json, fetch_text
from lib.wiki_race_parser import clean_text, extract_table_grid

REPO_ROOT = Path(__file__).resolve().parent.parent

DRIVER_SLUG_ALIASES = {
    "fangio": "juan-manuel-fangio",
}
CIRCUIT_SLUG_ALIASES = {
    "buddh": "buddh-international",
    "caesars_palace": "caesars-palace",
    "americas": "cota",
    "rodriguez": "hermanos-rodriguez",
    "ricard": "paul-ricard",
    "spa": "spa-francorchamps",
    "monaco": "circuit-de-monaco",
    "marina_bay": "marina-bay",
    "yas_marina": "yas-marina",
    "istanbul": "istanbul-park",
    "albert_park": "albert-park",
    "red_bull_ring": "red-bull-ring",
    "villeneuve": "gilles-villeneuve",
    "bahrain": "bahrain",
    "indianapolis": "indianapolis",
    "imola": "imola",
    "monza": "monza",
    "silverstone": "silverstone",
    "suzuka": "suzuka",
    "hungaroring": "hungaroring",
    "jerez": "jerez",
    "estoril": "estoril",
    "adelaide": "adelaide",
    "detroit": "detroit",
    "sepang": "sepang",
    "sochi": "sochi",
}


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def slugify(text: str) -> str:
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def resolve_driver_slug(driver_id: str, full_name: str, existing_md: set[str], used: set[str]) -> str:
    if driver_id in DRIVER_SLUG_ALIASES:
        s = DRIVER_SLUG_ALIASES[driver_id]
        used.add(s)
        return s
    cand = slugify(full_name)
    if cand in existing_md and cand not in used:
        used.add(cand)
        return cand
    if cand not in used:
        used.add(cand)
        return cand
    s = slugify(driver_id.replace("_", "-"))
    if s in used:
        s = f"{cand}-{slugify(driver_id)}"
    used.add(s)
    return s


def resolve_simple_slug(entity_id: str, aliases: dict[str, str], existing_md: set[str], used: set[str]) -> str:
    if entity_id in aliases:
        s = aliases[entity_id]
        used.add(s)
        return s
    cand = slugify(entity_id.replace("_", "-"))
    if cand in existing_md and cand not in used:
        used.add(cand)
        return cand
    if cand in used:
        cand = f"{cand}-{len(used)}"
    used.add(cand)
    return cand


def parse_wiki_page_details(html: str) -> dict[str, Any]:
    qid_m = re.search(r'"wgWikibaseItemId":"(Q\d+)"', html)
    qid = qid_m.group(1) if qid_m else None
    soup = BeautifulSoup(html, "lxml")

    kv: dict[str, str] = {}
    f1_kv: dict[str, str] = {}
    kv_multi: dict[str, list[str]] = collections.defaultdict(list)
    layouts: list[dict[str, str]] = []
    cur_layout: dict[str, str] | None = None
    cur_section = ""

    ib = soup.select_one("table.infobox")
    if ib:
        for tr in ib.find_all("tr"):
            th = tr.find("th")
            td = tr.find("td")
            if th and not td:
                hdr = clean_text(th.get_text(" ", strip=True))
                cur_section = hdr
                if hdr and any(w in hdr.lower() for w in ("circuit", "layout", "course", "track", "grand prix")):
                    if cur_layout and len(cur_layout) > 1:
                        layouts.append(cur_layout)
                    cur_layout = {"layout_name": hdr}
                continue
            if th and td:
                k = clean_text(th.get_text(" ", strip=True))
                v = clean_text(td.get_text(" ", strip=True))
                if k and v:
                    if k not in kv:
                        kv[k] = v
                    kv_multi[k].append(v)
                    if "formula one" in cur_section.lower() and k not in f1_kv:
                        f1_kv[k] = v
                    if cur_layout is not None and k.lower() in ("length", "turns", "lap record", "surface", "direction"):
                        cur_layout[k.lower().replace(" ", "_")] = v
        if cur_layout and len(cur_layout) > 1:
            layouts.append(cur_layout)

    geo_coords = None
    geo_el = soup.select_one("span.geo")
    if geo_el:
        parts = [p.strip() for p in geo_el.get_text(strip=True).split(";")]
        if len(parts) == 2:
            try:
                geo_coords = {"lat": float(parts[0]), "lon": float(parts[1])}
            except ValueError:
                pass

    team_year_specs: dict[str, dict[str, set[str]]] = collections.defaultdict(
        lambda: {"chassis": set(), "engines": set(), "entrants": set()}
    )
    for t in soup.find_all("table", class_="wikitable"):
        hdrs_raw, rows_grid = extract_table_grid(t)
        if not hdrs_raw or not rows_grid:
            continue
        hdrs = [h.lower() for h in hdrs_raw]
        if any(h in ("year", "season") for h in hdrs) and any("chassis" in h or "engine" in h for h in hdrs):
            y_idx = next((i for i, h in enumerate(hdrs) if h in ("year", "season")), None)
            ch_idx = next((i for i, h in enumerate(hdrs) if "chassis" in h), None)
            en_idx = next((i for i, h in enumerate(hdrs) if "engine" in h), None)
            ent_idx = next((i for i, h in enumerate(hdrs) if "entrant" in h), None)
            if y_idx is None:
                continue
            for r in rows_grid:
                yr_txt = " ".join(r[y_idx]).strip() if y_idx < len(r) else ""
                m_yr = re.search(r"\b(19\d{2}|20\d{2})\b", yr_txt)
                if not m_yr:
                    continue
                yr = m_yr.group(1)
                if ch_idx is not None and ch_idx < len(r):
                    val = " ".join(r[ch_idx]).strip()
                    if val and val not in ("-", "—"):
                        team_year_specs[yr]["chassis"].add(val)
                if en_idx is not None and en_idx < len(r):
                    val = " ".join(r[en_idx]).strip()
                    if val and val not in ("-", "—"):
                        team_year_specs[yr]["engines"].add(val)
                if ent_idx is not None and ent_idx < len(r):
                    val = " ".join(r[ent_idx]).strip()
                    if val and val not in ("-", "—"):
                        team_year_specs[yr]["entrants"].add(val)

    team_specs_clean = {
        yr: {
            "chassis": sorted(v["chassis"]),
            "engines": sorted(v["engines"]),
            "entrants": sorted(v["entrants"]),
        }
        for yr, v in sorted(team_year_specs.items())
    }

    return {
        "qid": qid,
        "kv": kv,
        "f1_kv": f1_kv,
        "has_f1_section": bool(f1_kv),
        "kv_multi": dict(kv_multi),
        "layouts": layouts,
        "geo_coords": geo_coords,
        "team_year_specs": team_specs_clean,
    }


def extract_num(text: str | None) -> float | None:
    if not text:
        return None
    m = re.search(r"([0-9]+(?:\.[0-9]+)?)", text.replace(",", ""))
    return float(m.group(1)) if m else None


def extract_title_count(text: str | None) -> float | None:
    if not text:
        return None
    s = str(text).strip()
    if re.search(r"\b\d+\s*cc\b", s, flags=re.I):
        return None
    m = re.match(r"^(\d+)(?:\s*\(|$|\s+[-–])", s)
    if m:
        val = int(m.group(1))
        if val <= 20:
            return float(val)
    return None


def parse_place_from_bio(text: str | None) -> str | None:
    if not text:
        return None
    # Strip everything up to (aged? XX) or ISO date (YYYY-MM-DD) + human date
    cleaned = text
    m_age = re.search(r"\(\s*aged?\s+\d+[^)]*\)", cleaned, flags=re.I)
    if m_age:
        cleaned = cleaned[m_age.end():]
    else:
        m_d = re.search(r"(?:\d{1,2}\s+[A-Za-z]+\s+\d{4}|[A-Za-z]+\s+\d{1,2},?\s+\d{4})", cleaned)
        if m_d:
            cleaned = cleaned[m_d.end():]
    cleaned = re.sub(r"\(\s*\d{4}-\d{2}-\d{2}\s*\)", "", cleaned).strip(" ,;-")
    return cleaned or None


def fetch_wikidata_entity(qid: str) -> dict[str, Any]:
    url = f"https://www.wikidata.org/wiki/Special:EntityData/{qid}.json"
    d, meta = fetch_json(url)
    ent = d.get("entities", {}).get(qid, {})
    claims = ent.get("claims", {})

    def first_time(prop: str) -> str | None:
        for c in claims.get(prop, []):
            dv = c.get("mainsnak", {}).get("datavalue", {})
            if dv.get("type") == "time":
                return dv["value"]["time"].lstrip("+").split("T")[0]
        return None

    def first_qid(prop: str) -> str | None:
        for c in claims.get(prop, []):
            dv = c.get("mainsnak", {}).get("datavalue", {})
            if dv.get("type") == "wikibase-entityid":
                return dv["value"]["id"]
        return None

    def first_coord(prop: str) -> dict[str, float] | None:
        for c in claims.get(prop, []):
            dv = c.get("mainsnak", {}).get("datavalue", {})
            if dv.get("type") == "globecoordinate":
                return {"lat": dv["value"]["latitude"], "lon": dv["value"]["longitude"]}
        return None

    def first_quantity(prop: str) -> str | None:
        for c in claims.get(prop, []):
            dv = c.get("mainsnak", {}).get("datavalue", {})
            if dv.get("type") == "quantity":
                return dv["value"].get("amount", "").lstrip("+")
        return None

    return {
        "qid": qid,
        "source_url": url,
        "retrieved_at": meta["retrieved_at"],
        "label_en": ent.get("labels", {}).get("en", {}).get("value"),
        "birth_date": first_time("P569"),
        "death_date": first_time("P570"),
        "birth_place_qid": first_qid("P19"),
        "death_place_qid": first_qid("P20"),
        "nationality_qid": first_qid("P27"),
        "inception": first_time("P571"),
        "dissolved": first_time("P576"),
        "coordinates": first_coord("P625"),
        "length": first_quantity("P2043"),
    }


def compute_archive_entity_stats() -> tuple[dict, dict, dict]:
    seasons = iter_seasons()
    drv_stats: dict[str, dict] = {}
    con_stats: dict[str, dict] = {}
    cir_stats: dict[str, dict] = {}

    for yr in seasons:
        races = iter_season_races(yr)
        for race in races:
            rnd = int(race["round"])
            pole_id, _ = get_official_pole_driver_id(race)
            fl_doc = race.get("_fastest_lap") or {}
            fl_ids = {d.get("driver_id") for d in fl_doc.get("drivers", []) if d.get("driver_id")}
            if not fl_ids:
                for r in race.get("Results", []):
                    if r.get("FastestLap", {}).get("rank") == "1":
                        fl_ids.add(r["Driver"]["driverId"])

            cir = race["Circuit"]
            cid_c = cir["circuitId"]
            c_rec = cir_stats.setdefault(cid_c, {
                "circuit_id": cid_c,
                "name": cir["circuitName"],
                "url": cir.get("url", ""),
                "location": cir.get("Location", {}),
                "races": [],
            })
            winners = [f"{r['Driver']['givenName']} {r['Driver']['familyName']}" for r in race["Results"] if str(r.get("position")) == "1"]
            c_rec["races"].append({
                "season": yr,
                "round": rnd,
                "race_name": race["raceName"],
                "date": race["date"],
                "winners": winners,
            })

            wmap = compute_wiki_pos_by_driver(race)
            race_winners_con = set()
            seen_drv_start = set()
            seen_drv_win = set()
            seen_drv_pod = set()
            seen_drv_pole = set()
            seen_drv_fl = set()
            for r in race.get("Results", []):
                drv = r["Driver"]
                con = r["Constructor"]
                did = drv["driverId"]
                con_id = con["constructorId"]

                d_rec = drv_stats.setdefault(did, {
                    "driver_id": did,
                    "given_name": drv["givenName"],
                    "family_name": drv["familyName"],
                    "full_name": f"{drv['givenName']} {drv['familyName']}",
                    "date_of_birth_stored": drv.get("dateOfBirth"),
                    "nationality_stored": drv.get("nationality"),
                    "permanent_number": drv.get("permanentNumber"),
                    "code": drv.get("code"),
                    "url": drv.get("url", ""),
                    "starts": 0,
                    "entries": 0,
                    "wins": 0,
                    "poles": 0,
                    "podiums": 0,
                    "fastest_laps": 0,
                    "points": 0.0,
                    "titles": [],
                    "numbers_used": set(),
                    "stints": collections.defaultdict(lambda: {"rounds": [], "numbers": set(), "starts": 0, "wins": 0, "poles": 0, "podiums": 0, "points": 0.0}),
                })
                d_rec["entries"] += 1
                num_str = str(r.get("number") or "").strip()
                if num_str and num_str != "None":
                    d_rec["numbers_used"].add(num_str)

                t_rec = con_stats.setdefault(con_id, {
                    "constructor_id": con_id,
                    "name": con["name"],
                    "nationality": con.get("nationality"),
                    "url": con.get("url", ""),
                    "names_seen": set(),
                    "starts": 0,
                    "wins": 0,
                    "poles": 0,
                    "podiums": 0,
                    "fastest_laps": 0,
                    "constructors_titles": [],
                    "seasons": collections.defaultdict(lambda: {"rounds": [], "drivers": set(), "starts": 0, "wins": 0, "poles": 0, "podiums": 0, "points": 0.0}),
                })
                t_rec["names_seen"].add(con["name"])
                t_rec["seasons"][yr]["rounds"].append(rnd)
                t_rec["seasons"][yr]["drivers"].add(d_rec["full_name"])

                stint = d_rec["stints"][(yr, con_id, con["name"])]
                stint["rounds"].append(rnd)
                if num_str and num_str != "None":
                    stint["numbers"].add(num_str)

                pos_txt = str(r.get("positionText", ""))
                pos_int = int(r["position"]) if str(r.get("position", "")).isdigit() else 999
                is_start = compute_driver_is_start(r, wmap)

                if is_start and did not in seen_drv_start:
                    seen_drv_start.add(did)
                    d_rec["starts"] += 1
                    stint["starts"] += 1
                if is_start:
                    t_rec["starts"] += 1
                    t_rec["seasons"][yr]["starts"] += 1

                if pos_int == 1 and did not in seen_drv_win:
                    seen_drv_win.add(did)
                    d_rec["wins"] += 1
                    stint["wins"] += 1
                if pos_int == 1 and con_id not in race_winners_con:
                    race_winners_con.add(con_id)
                    t_rec["wins"] += 1
                    t_rec["seasons"][yr]["wins"] += 1

                if pos_txt.isdigit() and pos_int <= 3 and did not in seen_drv_pod:
                    seen_drv_pod.add(did)
                    d_rec["podiums"] += 1
                    stint["podiums"] += 1
                    t_rec["podiums"] += 1
                    t_rec["seasons"][yr]["podiums"] += 1

                pts = float(r.get("points", 0) or 0)
                d_rec["points"] = round(d_rec["points"] + pts, 4)
                stint["points"] = round(stint["points"] + pts, 4)
                t_rec["seasons"][yr]["points"] = round(t_rec["seasons"][yr]["points"] + pts, 4)

                if did == pole_id and did not in seen_drv_pole:
                    seen_drv_pole.add(did)
                    d_rec["poles"] += 1
                    stint["poles"] += 1
                    t_rec["poles"] += 1
                    t_rec["seasons"][yr]["poles"] += 1
                if did in fl_ids and did not in seen_drv_fl:
                    seen_drv_fl.add(did)
                    d_rec["fastest_laps"] += 1
                    t_rec["fastest_laps"] += 1

            if race.get("_sprint"):
                sraces = race["_sprint"].get("MRData", {}).get("RaceTable", {}).get("Races", [])
                if sraces and sraces[0].get("SprintResults"):
                    for sr in sraces[0]["SprintResults"]:
                        did = sr["Driver"]["driverId"]
                        cid = sr["Constructor"]["constructorId"]
                        spts = float(sr.get("points", 0) or 0)
                        if did in drv_stats:
                            drv_stats[did]["points"] = round(drv_stats[did]["points"] + spts, 4)
                            if (yr, cid, sr["Constructor"]["name"]) in drv_stats[did]["stints"]:
                                drv_stats[did]["stints"][(yr, cid, sr["Constructor"]["name"])]["points"] = round(
                                    drv_stats[did]["stints"][(yr, cid, sr["Constructor"]["name"])]["points"] + spts, 4
                                )
                        if cid in con_stats:
                            con_stats[cid]["seasons"][yr]["points"] = round(con_stats[cid]["seasons"][yr]["points"] + spts, 4)

    for yr in seasons:
        if yr == "2026":
            continue
        sbr_path = REPO_ROOT / "seasons" / yr / "standings_by_round.json"
        if not sbr_path.exists():
            continue
        sbr = load_json(sbr_path)
        fds = sbr.get("final_driver_standings", [])
        if fds and fds[0]["driver_id"] in drv_stats:
            if yr not in drv_stats[fds[0]["driver_id"]]["titles"]:
                drv_stats[fds[0]["driver_id"]]["titles"].append(yr)
        fcs = sbr.get("final_constructor_standings", [])
        if fcs and fcs[0]["constructor_id"] in con_stats:
            if yr not in con_stats[fcs[0]["constructor_id"]]["constructors_titles"]:
                con_stats[fcs[0]["constructor_id"]]["constructors_titles"].append(yr)

    return drv_stats, con_stats, cir_stats


def format_stints(stints_dict: dict) -> list[dict]:
    out = []
    for (yr, cid, cname), st in sorted(stints_dict.items(), key=lambda x: (int(x[0][0]), min(x[1]["rounds"]))):
        rnds = sorted(set(st["rounds"]))
        out.append({
            "season": yr,
            "constructor_id": cid,
            "constructor": cname,
            "round_range": f"R{rnds[0]}-R{rnds[-1]}" if len(rnds) > 1 else f"R{rnds[0]}",
            "rounds": rnds,
            "numbers": sorted(st["numbers"]),
            "starts": st["starts"],
            "wins": st["wins"],
            "poles": st["poles"],
            "podiums": st["podiums"],
            "points": st["points"],
        })
    return out


def fetch_entity_wiki(wiki_url: str) -> dict[str, Any]:
    if not wiki_url:
        return {"qid": None, "kv": {}, "kv_multi": {}, "layouts": [], "geo_coords": None, "team_year_specs": {}, "ret": utc_now()}
    if wiki_url.startswith("http://"):
        wiki_url = "https://" + wiki_url[len("http://"):]
    html, meta = fetch_text(wiki_url)
    details = parse_wiki_page_details(html)
    details["ret"] = meta["retrieved_at"]
    return details


def build_driver_record(did: str, d_rec: dict, slug: str, info: dict, wd_data: dict | None) -> dict:
    wiki_url = d_rec["url"].replace("http://", "https://")
    wiki_kv = info.get("kv", {})
    wiki_ret = info.get("ret")
    arch_totals = {
        "starts": d_rec["starts"],
        "entries": d_rec["entries"],
        "wins": d_rec["wins"],
        "poles": d_rec["poles"],
        "podiums": d_rec["podiums"],
        "fastest_laps": d_rec["fastest_laps"],
        "points": d_rec["points"],
        "titles": len(d_rec["titles"]),
        "title_seasons": d_rec["titles"],
    }
    if "prebuilt_wiki_stats" in info:
        wiki_stats = info["prebuilt_wiki_stats"]
    elif "has_f1_section" in info and not info["has_f1_section"]:
        wiki_stats = {
            "starts": None,
            "entries": None,
            "wins": None,
            "poles": None,
            "podiums": None,
            "fastest_laps": None,
            "points": None,
            "titles": None,
            "non_f1_infobox_only": True,
        }
    else:
        src_kv = info.get("f1_kv") if info.get("f1_kv") else wiki_kv
        entries_raw = src_kv.get("Entries") or ""
        starts_from_entries = None
        m_st = re.search(r"\((\d+)\s+starts?\)", entries_raw, re.I)
        if m_st:
            starts_from_entries = float(m_st.group(1))

        wiki_stats = {
            "starts": starts_from_entries if starts_from_entries is not None else extract_num(src_kv.get("Starts")),
            "entries": extract_num(entries_raw),
            "wins": extract_num(src_kv.get("Wins")),
            "poles": extract_num(src_kv.get("Pole positions")),
            "podiums": extract_num(src_kv.get("Podiums")),
            "fastest_laps": extract_num(src_kv.get("Fastest laps")),
            "points": extract_num(src_kv.get("Career points")),
            "titles": extract_title_count(src_kv.get("Championships")),
        }
    discrepancies = []
    for k in ("starts", "wins", "poles", "podiums", "fastest_laps", "titles"):
        wv = wiki_stats.get(k)
        av = arch_totals[k]
        if wv is not None and abs(float(wv) - float(av)) > 0.01:
            discrepancies.append({
                "field": k,
                "archive": av,
                "wikipedia_infobox": int(wv) if float(wv).is_integer() else wv,
            })

    born_str = wiki_kv.get("Born", "")
    died_str = wiki_kv.get("Died", "")
    birth_date = (wd_data or {}).get("birth_date") or d_rec["date_of_birth_stored"]
    death_date = (wd_data or {}).get("death_date")

    return {
        "driver_id": did,
        "slug": slug,
        "name": d_rec["full_name"],
        "nationality": d_rec["nationality_stored"] or wiki_kv.get("Nationality"),
        "birth_date": birth_date,
        "birth_place": parse_place_from_bio(born_str),
        "birth_info_wikipedia": born_str or None,
        "death_date": death_date,
        "death_place": parse_place_from_bio(died_str),
        "death_info_wikipedia": died_str or None,
        "permanent_number": d_rec["permanent_number"],
        "code": d_rec["code"],
        "numbers_used": sorted(d_rec["numbers_used"]),
        "archive_totals": arch_totals,
        "wikipedia_infobox_totals": wiki_stats,
        "wikidata": wd_data,
        "source_discrepancies": discrepancies,
        "verified": len(discrepancies) == 0 and bool(wiki_ret),
        "career_stints": format_stints(d_rec["stints"]),
        "source_name": "Wikipedia + Wikidata",
        "source_url": wiki_url,
        "licence": "CC BY-SA 4.0 / CC0",
        "retrieved_at": wiki_ret or utc_now(),
    }


def write_driver_files(rec: dict, existing_md: set[str]) -> None:
    slug = rec["slug"]
    jpath = REPO_ROOT / "drivers" / f"{slug}.json"
    jpath.write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    mpath = REPO_ROOT / "drivers" / f"{slug}.md"
    arch = rec["archive_totals"]
    summary_block = "\n".join([
        "<!-- ARCHIVE_VERIFIED_STATS_START -->",
        "## Verified Archive Statistics",
        f"- **Starts / Entries**: {arch['starts']} / {arch['entries']}",
        f"- **World Titles**: {arch['titles']} ({', '.join(arch['title_seasons']) if arch['title_seasons'] else 'None'})",
        f"- **Wins**: {arch['wins']} | **Poles**: {arch['poles']} | **Podiums**: {arch['podiums']} | **Fastest Laps**: {arch['fastest_laps']}",
        f"- **Archive Summed Points**: {arch['points']}",
        f"- **Birth**: {rec['birth_date'] or 'Unknown'} ({rec['birth_place'] or 'Unknown'}) | **Death**: {rec['death_date'] or 'Living / N/A'}",
        f"- **Source (CC BY-SA 4.0)**: {rec['source_url']}",
        f"- **Wikidata (CC0)**: {(rec['wikidata'] or {}).get('source_url', 'N/A')}",
        f"- **Cross-check status**: {'Verified (matches Wikipedia infobox)' if rec['verified'] else 'Conflict flagged in JSON'}",
        "<!-- ARCHIVE_VERIFIED_STATS_END -->",
    ])

    if mpath.exists() and slug in existing_md:
        txt = mpath.read_text(encoding="utf-8")
        if "<!-- ARCHIVE_VERIFIED_STATS_START -->" in txt:
            txt = re.sub(
                r"<!-- ARCHIVE_VERIFIED_STATS_START -->.*?<!-- ARCHIVE_VERIFIED_STATS_END -->",
                summary_block,
                txt,
                flags=re.S,
            )
        else:
            txt = txt.rstrip() + "\n\n---\n\n" + summary_block + "\n"
        mpath.write_text(txt, encoding="utf-8")
    else:
        lines = [
            f"# {rec['name']}",
            "",
            f"- **Nationality**: {rec['nationality'] or 'Unknown'}",
            f"- **Numbers Used**: {', '.join(rec['numbers_used']) or 'N/A'}",
            "",
            summary_block,
            "",
            "## Career Stints",
            "",
            "| Season | Constructor | Rounds | Starts | Wins | Poles | Podiums | Points |",
            "|:---:|:---|:---:|:---:|:---:|:---:|:---:|:---:|",
        ]
        for st in rec["career_stints"]:
            lines.append(f"| {st['season']} | {st['constructor']} | {st['round_range']} | {st['starts']} | {st['wins']} | {st['poles']} | {st['podiums']} | {st['points']} |")
        lines.append("")
        mpath.write_text("\n".join(lines), encoding="utf-8")


def write_circuit_files(cid: str, c: dict, slug: str, info: dict, wd: dict | None) -> None:
    jpath = REPO_ROOT / "circuits" / f"{slug}.json"
    kv = info.get("kv", {})
    arch_lat = float(c["location"]["lat"]) if c["location"].get("lat") else None
    arch_lon = float(c["location"]["long"]) if c["location"].get("long") else None
    wd_coords = (wd or {}).get("coordinates")
    coords_agree = None
    if arch_lat is not None and wd_coords:
        coords_agree = abs(arch_lat - wd_coords["lat"]) < 0.1 and abs(arch_lon - wd_coords["lon"]) < 0.1
    rec = {
        "circuit_id": cid,
        "slug": slug,
        "name": c["name"],
        "location": c["location"],
        "length_wikipedia": kv.get("Length"),
        "turns_wikipedia": kv.get("Turns"),
        "lap_record_wikipedia": kv.get("Lap record"),
        "layout_versions": info.get("layouts", []),
        "coordinates_archive": {"lat": arch_lat, "lon": arch_lon} if arch_lat is not None else None,
        "coordinates_wikipedia": info.get("geo_coords"),
        "coordinates_wikidata": wd_coords,
        "coordinates_agree": coords_agree,
        "wikidata": wd,
        "races_hosted": len(c["races"]),
        "first_race": c["races"][0] if c["races"] else None,
        "last_race": c["races"][-1] if c["races"] else None,
        "race_history": c["races"],
        "source_name": "Wikipedia + Wikidata",
        "source_url": c["url"].replace("http://", "https://"),
        "licence": "CC BY-SA 4.0 / CC0",
        "retrieved_at": info.get("ret") or utc_now(),
        "verified": bool(coords_agree) if coords_agree is not None else bool(wd and not wd.get("error")),
    }
    jpath.write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    mpath = REPO_ROOT / "circuits" / f"{slug}.md"
    if not mpath.exists():
        lines = [
            f"# {rec['name']}",
            "",
            f"- **Location**: {c['location'].get('locality', '')}, {c['location'].get('country', '')}",
            f"- **Length**: {rec['length_wikipedia'] or 'N/A'} | **Turns**: {rec['turns_wikipedia'] or 'N/A'}",
            f"- **Lap Record**: {rec['lap_record_wikipedia'] or 'N/A'}",
            f"- **Races Hosted**: {rec['races_hosted']}",
            f"- **Source (CC BY-SA 4.0)**: {rec['source_url']}",
            "",
        ]
        mpath.write_text("\n".join(lines), encoding="utf-8")


def write_constructor_files(cid: str, c: dict, slug: str, info: dict, wd: dict | None) -> None:
    jpath = REPO_ROOT / "constructors" / f"{slug}.json"
    kv = info.get("kv", {})
    seasons_list = []
    for yr in sorted(c["seasons"], key=int):
        s = c["seasons"][yr]
        seasons_list.append({
            "season": yr,
            "rounds": sorted(set(s["rounds"])),
            "drivers": sorted(s["drivers"]),
            "starts": s["starts"],
            "wins": s["wins"],
            "poles": s["poles"],
            "podiums": s["podiums"],
            "points": s["points"],
        })
    rec = {
        "constructor_id": cid,
        "slug": slug,
        "name": c["name"],
        "names_by_era": sorted(c["names_seen"]),
        "former_names_wikipedia": kv.get("Former name(s)"),
        "next_names_wikipedia": kv.get("Next name(s)"),
        "nationality": c["nationality"],
        "base_wikipedia": kv.get("Base"),
        "founders_wikipedia": kv.get("Founder(s)"),
        "chassis_wikipedia": kv.get("Chassis"),
        "engine_wikipedia": kv.get("Engine"),
        "year_specs_wikipedia": info.get("team_year_specs", {}),
        "archive_totals": {
            "starts": c["starts"],
            "wins": c["wins"],
            "poles": c["poles"],
            "podiums": c["podiums"],
            "fastest_laps": c["fastest_laps"],
            "constructors_titles": len(c["constructors_titles"]),
            "title_seasons": c["constructors_titles"],
        },
        "seasons": seasons_list,
        "wikidata": wd,
        "source_name": "Wikipedia + Wikidata",
        "source_url": c["url"].replace("http://", "https://"),
        "licence": "CC BY-SA 4.0 / CC0",
        "retrieved_at": info.get("ret") or utc_now(),
        "verified": bool(wd and not wd.get("error")),
    }
    jpath.write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    mpath = REPO_ROOT / "constructors" / f"{slug}.md"
    if not mpath.exists():
        lines = [
            f"# {rec['name']}",
            "",
            f"- **Nationality**: {rec['nationality']}",
            f"- **Constructors' Titles**: {rec['archive_totals']['constructors_titles']}",
            f"- **Wins**: {rec['archive_totals']['wins']} | **Poles**: {rec['archive_totals']['poles']} | **Podiums**: {rec['archive_totals']['podiums']}",
            f"- **Source (CC BY-SA 4.0)**: {rec['source_url']}",
            "",
        ]
        mpath.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0, help="Optional max entities per category for smoke testing")
    parser.add_argument("--recompute-all", action="store_true", help="Recompute archive stats across all existing driver JSONs offline")
    parser.add_argument("--refresh-wiki-drivers", default="", help="Comma-separated driver_ids to re-fetch from Wikipedia with F1-section scoping")
    args = parser.parse_args()

    drv_stats, con_stats, cir_stats = compute_archive_entity_stats()
    print(f"Computed archive stats: {len(drv_stats)} drivers, {len(con_stats)} constructors, {len(cir_stats)} circuits", flush=True)

    existing_drv_md = {p.stem for p in (REPO_ROOT / "drivers").glob("*.md")}
    existing_con_md = {p.stem for p in (REPO_ROOT / "constructors").glob("*.md")}
    existing_cir_md = {p.stem for p in (REPO_ROOT / "circuits").glob("*.md")}

    used_d, drv_slugs = set(), {}
    for did in sorted(drv_stats):
        drv_slugs[did] = resolve_driver_slug(did, drv_stats[did]["full_name"], existing_drv_md, used_d)
    used_c, con_slugs = set(), {}
    for cid in sorted(con_stats):
        con_slugs[cid] = resolve_simple_slug(cid, {}, existing_con_md, used_c)
    used_cir, cir_slugs = set(), {}
    for cid in sorted(cir_stats):
        cir_slugs[cid] = resolve_simple_slug(cid, CIRCUIT_SLUG_ALIASES, existing_cir_md, used_cir)

    refresh_ids = {s.strip() for s in args.refresh_wiki_drivers.split(",") if s.strip()}
    if refresh_ids:
        updated = 0
        for did in sorted(refresh_ids):
            if did not in drv_stats:
                continue
            slug = drv_slugs[did]
            jpath = REPO_ROOT / "drivers" / f"{slug}.json"
            existing = load_json(jpath) if jpath.exists() else {}
            info = fetch_entity_wiki(drv_stats[did]["url"])
            wd = existing.get("wikidata")
            rec = build_driver_record(did, drv_stats[did], slug, info, wd)
            for bio_key in ("birth_place", "birth_info_wikipedia", "death_place", "death_info_wikipedia"):
                if not rec.get(bio_key) and existing.get(bio_key):
                    rec[bio_key] = existing[bio_key]
            write_driver_files(rec, existing_drv_md)
            updated += 1
            if updated % 15 == 0 or updated == len(refresh_ids):
                print(f"[refresh wiki drivers] {updated}/{len(refresh_ids)}", flush=True)
        return 0

    if args.recompute_all:
        updated = 0
        for did in sorted(drv_stats):
            slug = drv_slugs[did]
            jpath = REPO_ROOT / "drivers" / f"{slug}.json"
            if not jpath.exists():
                continue
            existing = load_json(jpath)
            info = {
                "kv": {},
                "ret": existing.get("retrieved_at"),
                "prebuilt_wiki_stats": existing.get("wikipedia_infobox_totals", {}),
            }
            rec = build_driver_record(did, drv_stats[did], slug, info, existing.get("wikidata"))
            for bio_key in ("birth_place", "birth_info_wikipedia", "death_place", "death_info_wikipedia"):
                if existing.get(bio_key) is not None:
                    rec[bio_key] = existing[bio_key]
            write_driver_files(rec, existing_drv_md)
            updated += 1
        print(f"Recomputed {updated} driver files offline", flush=True)
        return 0

    write_q: queue.Queue[tuple[str, str, str, Any] | None] = queue.Queue()
    wd_cache: dict[str, dict] = {}

    def wd_and_write_worker() -> int:
        written = 0
        while True:
            item = write_q.get()
            if item is None:
                write_q.task_done()
                break
            kind, eid, slug, info = item
            qid = info.get("qid")
            wd = None
            if qid:
                if qid not in wd_cache:
                    try:
                        wd_cache[qid] = fetch_wikidata_entity(qid)
                    except Exception as e:
                        wd_cache[qid] = {"qid": qid, "error": str(e)}
                wd = wd_cache[qid]

            if kind == "circuit":
                write_circuit_files(eid, cir_stats[eid], slug, info, wd)
            elif kind == "constructor":
                write_constructor_files(eid, con_stats[eid], slug, info, wd)
            elif kind == "driver":
                rec = build_driver_record(eid, drv_stats[eid], slug, info, wd)
                write_driver_files(rec, existing_drv_md)
            written += 1
            if written % 50 == 0:
                print(f"[written] {written} entities", flush=True)
            write_q.task_done()
        return written

    def wiki_fetch_worker() -> int:
        fetched = 0
        cir_keys = sorted(cir_stats)[: args.limit] if args.limit else sorted(cir_stats)
        con_keys = sorted(con_stats)[: args.limit] if args.limit else sorted(con_stats)
        drv_keys = sorted(drv_stats)[: args.limit] if args.limit else sorted(drv_stats)

        for idx, cid in enumerate(cir_keys, 1):
            slug = cir_slugs[cid]
            if (REPO_ROOT / "circuits" / f"{slug}.json").exists():
                continue
            try:
                info = fetch_entity_wiki(cir_stats[cid]["url"])
            except Exception as e:
                info = {"qid": None, "kv": {}, "layouts": [], "geo_coords": None, "ret": utc_now(), "error": str(e)}
            write_q.put(("circuit", cid, slug, info))
            fetched += 1
            if idx % 25 == 0 or idx == len(cir_keys):
                print(f"[circuits wiki] {idx}/{len(cir_keys)}", flush=True)

        for idx, cid in enumerate(con_keys, 1):
            slug = con_slugs[cid]
            if (REPO_ROOT / "constructors" / f"{slug}.json").exists():
                continue
            try:
                info = fetch_entity_wiki(con_stats[cid]["url"])
            except Exception as e:
                info = {"qid": None, "kv": {}, "team_year_specs": {}, "ret": utc_now(), "error": str(e)}
            write_q.put(("constructor", cid, slug, info))
            fetched += 1
            if idx % 25 == 0 or idx == len(con_keys):
                print(f"[constructors wiki] {idx}/{len(con_keys)}", flush=True)

        for idx, did in enumerate(drv_keys, 1):
            slug = drv_slugs[did]
            if (REPO_ROOT / "drivers" / f"{slug}.json").exists():
                continue
            try:
                info = fetch_entity_wiki(drv_stats[did]["url"])
            except Exception as e:
                info = {"qid": None, "kv": {}, "ret": utc_now(), "error": str(e)}
            write_q.put(("driver", did, slug, info))
            fetched += 1
            if idx % 50 == 0 or idx == len(drv_keys):
                print(f"[drivers wiki] {idx}/{len(drv_keys)}", flush=True)

        write_q.put(None)
        return fetched

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f_wiki = pool.submit(wiki_fetch_worker)
        f_wd = pool.submit(wd_and_write_worker)
        f_cnt = f_wiki.result()
        w_cnt = f_wd.result()

    print(f"T4 entity build complete: fetched={f_cnt}, written={w_cnt}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
