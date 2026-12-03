#!/usr/bin/env python3
"""Parse Wikipedia Formula 1 race pages (HTML) into structured T2 JSON records."""

from __future__ import annotations

import re
from typing import Any
from bs4 import BeautifulSoup, Tag


def clean_text(text: str) -> str:
    text = re.sub(r"\[\s*[a-zA-Z0-9]+\s*\]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def clean_cell_lines(cell: Tag) -> list[str]:
    """Extract distinct lines from a table cell (preserving <br> breaks for shared drives)."""
    parts: list[str] = []
    for elem in cell.descendants:
        if isinstance(elem, Tag):
            if elem.name == "br":
                parts.append("\n")
            elif elem.name == "sup":
                continue
        else:
            parent = elem.parent
            if parent and parent.name == "sup":
                continue
            if any(a.name == "sup" for a in getattr(elem, "parents", [])):
                continue
            parts.append(str(elem))
    joined = "".join(parts)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in joined.splitlines()]
    return [ln for ln in lines if ln]


def extract_table_grid(table: Tag) -> tuple[list[str], list[list[list[str]]]]:
    """Expand rowspan/colspan into a 2D grid of cell lines."""
    trs = table.find_all("tr")
    grid: list[list[list[str] | None]] = []
    for r_idx, tr in enumerate(trs):
        while len(grid) <= r_idx:
            grid.append([])
        c_idx = 0
        for cell in tr.find_all(["th", "td"], recursive=False):
            while c_idx < len(grid[r_idx]) and grid[r_idx][c_idx] is not None:
                c_idx += 1
            m_rs = re.match(r"\d+", str(cell.get("rowspan") or "1"))
            m_cs = re.match(r"\d+", str(cell.get("colspan") or "1"))
            rs = int(m_rs.group(0)) if m_rs else 1
            cs = int(m_cs.group(0)) if m_cs else 1
            val = clean_cell_lines(cell)
            for dr in range(rs):
                while len(grid) <= r_idx + dr:
                    grid.append([])
                row = grid[r_idx + dr]
                while len(row) < c_idx + cs:
                    row.append(None)
                for dc in range(cs):
                    row[c_idx + dc] = val if (dr == 0 and dc == 0) else (val if rs > 1 else [""])
            c_idx += cs
    max_cols = max((len(r) for r in grid), default=0)
    norm: list[list[list[str]]] = []
    for r in grid:
        norm.append([c if c is not None else [""] for c in r] + [[""]] * (max_cols - len(r)))

    header_rows = 1
    if len(trs) > 1 and trs[1].find_all("th", recursive=False) and not trs[1].find_all("td", recursive=False):
        header_rows = 2
    headers: list[str] = []
    if norm:
        for col in range(max_cols):
            h_parts = []
            for hr in range(min(header_rows, len(norm))):
                txt = " ".join(norm[hr][col]).strip()
                if txt and txt not in h_parts:
                    h_parts.append(txt)
            headers.append(" / ".join(h_parts))
    return headers, norm[header_rows:]


def extract_infobox(soup: BeautifulSoup) -> dict[str, Any]:
    info: dict[str, Any] = {
        "date": None,
        "pole_position": None,
        "fastest_lap": None,
    }
    pole_drivers: list[str] = []
    pole_time: str | None = None
    fl_drivers: list[str] = []
    fl_time: str | None = None
    fl_lap: str | None = None

    for ib in soup.select("table.infobox"):
        section = None
        for tr in ib.find_all("tr"):
            th = tr.find("th")
            td = tr.find("td")
            th_txt = clean_text(th.get_text(" ", strip=True)) if th else ""
            td_txt = clean_text(td.get_text(" ", strip=True)) if td else ""

            if th and not td:
                low = th_txt.lower()
                if "pole position" in low:
                    section = "pole"
                elif "fastest lap" in low:
                    section = "fl"
                elif any(k in low for k in ("podium", "lap leaders", "race details", "chronology")):
                    section = None
                continue

            if th_txt.lower() == "date" and td_txt and not info["date"]:
                info["date"] = td_txt
            elif th_txt.lower() == "pole position" and td_txt:
                pole_drivers.append(td_txt)
            elif th_txt.lower() == "pole speed" and td_txt and not pole_time:
                pole_time = td_txt
            elif section == "pole":
                if th_txt.lower().startswith("driver"):
                    if td:
                        links = [clean_text(a.get_text(" ", strip=True)) for a in td.find_all("a") if a.get("href", "").startswith("/wiki/")]
                        pole_drivers.append(links[0] if links else td_txt)
                    else:
                        pole_drivers.append(td_txt)
                elif th_txt.lower() in ("time", "pole speed"):
                    pole_time = td_txt
            elif section == "fl":
                if th_txt.lower().startswith("driver") or th_txt.lower().startswith("fastest lap"):
                    if td:
                        lines = clean_cell_lines(td)
                        a_tags = [clean_text(a.get_text(" ", strip=True)) for a in td.find_all("a") if a.get("href", "").startswith("/wiki/")]
                        if a_tags:
                            fl_drivers.append(a_tags[0])
                        elif lines:
                            fl_drivers.append(lines[0])
                elif th_txt.lower() == "time":
                    m_lap = re.search(r"([0-9:.]+)\s*(?:on lap\s*(\d+))?", td_txt, re.I)
                    if m_lap and not td_txt.lower().startswith("none"):
                        fl_time = m_lap.group(1)
                        if m_lap.group(2):
                            fl_lap = m_lap.group(2)
                    else:
                        fl_time = td_txt
                elif th_txt.lower() == "lap":
                    fl_lap = td_txt

    if pole_drivers or pole_time:
        info["pole_position"] = {"drivers": pole_drivers, "time": pole_time}
    if fl_drivers or fl_time:
        not_awarded = any("not recognised" in d.lower() or d.lower() == "none" for d in fl_drivers) or (fl_time and fl_time.lower() == "none")
        info["fastest_lap"] = {
            "drivers": [] if not_awarded else fl_drivers,
            "time": None if not_awarded else fl_time,
            "lap": fl_lap,
            "awarded": not not_awarded,
            "raw": {"drivers": fl_drivers, "time": fl_time, "lap": fl_lap},
        }
    return info


def extract_section_notes(soup: BeautifulSoup, table: Tag) -> list[str]:
    notes: list[str] = []
    seen: set[str] = set()
    # 1. Siblings directly after table (older Wikipedia layout)
    sib = table.find_next_sibling()
    while sib is not None:
        if sib.name in ("h2", "h3", "h4", "table") or (sib.name == "div" and "mw-heading" in (sib.get("class") or [])):
            break
        if sib.name in ("div", "ul", "ol", "p"):
            lis = sib.find_all("li")
            if lis:
                for li in lis:
                    t = clean_text(li.get_text(" ", strip=True))
                    if t and t not in seen:
                        seen.add(t)
                        notes.append(t)
            else:
                t = clean_text(sib.get_text(" ", strip=True))
                if t and not t.startswith("Source") and t not in seen:
                    seen.add(t)
                    notes.append(t)
        sib = sib.find_next_sibling()
    # 2. Modern Wikipedia {{efn}} / #cite_note links referenced inside this table
    for a in table.find_all("a", href=True):
        href = a["href"]
        if href.startswith("#cite_note-"):
            target_id = href[1:]
            li = soup.find(id=target_id)
            if li:
                t = clean_text(li.get_text(" ", strip=True))
                # Only keep explanatory notes (not bare reference citations starting with ^)
                if t and not t.startswith("↑") and not t.startswith("^") or ("–" in t or "—" in t or "penalty" in t.lower() or "pit lane" in t.lower() or "grid" in t.lower() or "disqualif" in t.lower()):
                    if t and t not in seen:
                        seen.add(t)
                        notes.append(t)
    return notes


def detect_grid_basis(soup: BeautifulSoup, has_quali_table: bool, quali_rows: list[dict], heading_texts: list[str]) -> tuple[str, str]:
    body_text = " ".join(
        clean_text(p.get_text(" ", strip=True))
        for p in soup.select("div.mw-parser-output > p")
    ).lower()

    if not has_quali_table or not quali_rows:
        if any("practice" in h.lower() for h in heading_texts) or "practice times" in body_text or "free practice" in body_text:
            return "practice", "No qualifying classification table; grid determined by practice times."
        if "ballot" in body_text or "drawn by lot" in body_text:
            return "other", "No qualifying classification table; starting grid determined by ballot/draw."
        if "championship" in body_text and "grid" in body_text:
            return "other", "No qualifying classification table; grid set by championship/entry order."
        return "other", "No qualifying classification table found on Wikipedia page."

    cancel_patterns = [
        r"qualifying\s+(?:session\s+)?was\s+cancelled",
        r"qualifying\s+could\s+not\s+(?:be\s+)?(?:held|completed)",
        r"grid\s+was\s+(?:set|determined|decided|based)\s+(?:by|on|from)\s+(?:the\s+)?(?:free\s+)?practice",
    ]
    for pat in cancel_patterns:
        if re.search(pat, body_text):
            has_any_time = any(
                any(re.search(r"\d+[:.]\d+", str(r.get(k, ""))) for k in ("time", "q1", "q2", "q3", "lap", "qualifying times"))
                for r in quali_rows
            )
            if not has_any_time:
                return "practice", f"Matched '{pat}' with no qualifying times recorded."

    return "qualifying", "Qualifying classification session with recorded times."


def _is_footer_row(first_cell: str) -> bool:
    low = first_cell.lower()
    return (
        not low
        or low.startswith("source")
        or low.startswith("107%")
        or low.startswith("fastest lap:")
        or low.startswith("pole position:")
        or low.startswith("note")
    )


def parse_wikipedia_race_page(html: str, source_url: str, retrieved_at: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "lxml")
    qid_m = re.search(r'"wgWikibaseItemId":"(Q\d+)"', html)
    wikidata_qid = qid_m.group(1) if qid_m else None

    infobox = extract_infobox(soup)

    pre_qualifying: list[dict[str, Any]] = []
    qualifying: list[dict[str, Any]] = []
    sprint_qualifying: list[dict[str, Any]] = []
    sprint_results: list[dict[str, Any]] = []
    race_results: list[dict[str, Any]] = []
    starting_grid: list[dict[str, Any]] = []
    table_notes: dict[str, list[str]] = {}
    table_fastest_lap_raw: str | None = None
    heading_texts: list[str] = []

    for table in soup.find_all("table", class_="wikitable"):
        h_prev = table.find_previous(["h2", "h3", "h4"])
        htxt = clean_text(h_prev.get_text(" ", strip=True)) if h_prev else ""
        heading_texts.append(htxt)
        hlow = htxt.lower()

        headers, rows = extract_table_grid(table)
        if not headers or not rows:
            continue
        h_joined = " ".join(headers).lower()

        if "championship standings" in hlow or "standings" in hlow:
            continue
        if "entrant" in h_joined and "chassis" in h_joined and "laps" not in h_joined:
            continue
        if "row" in h_joined and "inside" in h_joined and "outside" in h_joined:
            for r in rows:
                row_txt = [" / ".join(c) for c in r]
                if len(row_txt) >= 4:
                    starting_grid.append({
                        "row": row_txt[0],
                        "inside": row_txt[1],
                        "middle": row_txt[2],
                        "outside": row_txt[3],
                    })
            continue

        if "driver" not in h_joined:
            continue

        has_laps = "laps" in h_joined
        has_time_ret = "time/retired" in h_joined or "retired" in h_joined or "status" in h_joined
        is_quali_cols = any(k in h_joined for k in ("q1", "qualifying times", "time", "lap", "speed")) and not has_laps

        def row_to_dict(r: list[list[str]]) -> dict[str, Any]:
            d: dict[str, Any] = {}
            for col_i, h in enumerate(headers):
                key = h.lower().replace(".", "").strip()
                lines = r[col_i] if col_i < len(r) else [""]
                d[key] = " / ".join(lines) if len(lines) > 1 else (lines[0] if lines else "")
                if len(lines) > 1:
                    d[f"{key}_lines"] = lines
            return d

        parsed_rows = []
        for r in rows:
            first = " ".join(r[0]).strip() if r else ""
            if first.lower().startswith("fastest lap:") and ("race" in hlow or "classification" in hlow) and "sprint" not in hlow:
                table_fastest_lap_raw = first
            if _is_footer_row(first):
                continue
            parsed_rows.append(row_to_dict(r))

        if not parsed_rows:
            continue

        if "pre-qualifying" in hlow:
            pre_qualifying = parsed_rows
            table_notes["pre_qualifying"] = extract_section_notes(soup, table)
        elif ("sprint shootout" in hlow or "sprint qualifying" in hlow) and is_quali_cols:
            sprint_qualifying = parsed_rows
            table_notes["sprint_qualifying"] = extract_section_notes(soup, table)
        elif "sprint" in hlow and (has_laps or has_time_ret):
            sprint_results = parsed_rows
            table_notes["sprint_results"] = extract_section_notes(soup, table)
        elif ("qualifying" in hlow or "practice" in hlow) and not has_laps:
            if not qualifying:
                qualifying = parsed_rows
                table_notes["qualifying"] = extract_section_notes(soup, table)
        elif ("race" in hlow or "box score" in hlow or "classification" in hlow) and (has_laps or has_time_ret):
            if not race_results:
                race_results = parsed_rows
                table_notes["race"] = extract_section_notes(soup, table)

    # Indy 500 fallback: qualifying times/speeds stored in Box score "Qualifying", "Qualifying / Speed", or "Qual" column
    if not qualifying and race_results and any(("qualifying" in k or k == "qual") for r in race_results for k in r):
        for r in race_results:
            q_val = next((v for k, v in r.items() if ("qualifying" in k or k == "qual") and not k.endswith("_lines")), "")
            qualifying.append({
                "pos": r.get("rank") or r.get("grid", ""),
                "no": r.get("no", ""),
                "driver": r.get("driver", ""),
                "constructor": r.get("constructor", ""),
                "time": q_val,
                "grid": r.get("grid", ""),
            })
    elif not qualifying and starting_grid and race_results:
        # e.g. 1957 Indianapolis 500: qualifying speeds in 3-wide Grid table + Box score grid positions
        grid_text = " ".join(f"{sg.get('inside','')} {sg.get('middle','')} {sg.get('outside','')}" for sg in starting_grid)
        for r in sorted(race_results, key=lambda x: int(x["grid"]) if str(x.get("grid", "")).isdigit() else 999):
            g_pos = str(r.get("grid", ""))
            if not g_pos.isdigit():
                continue
            drv_name = r.get("driver", "")
            m_spd = re.search(re.escape(drv_name) + r".*?(\d{2,3}\.\d+\s*mph)", grid_text) if drv_name else None
            qualifying.append({
                "pos": g_pos,
                "no": r.get("no", ""),
                "driver": drv_name,
                "constructor": r.get("constructor") or r.get("chassis", ""),
                "time": m_spd.group(1) if m_spd else "",
                "grid": g_pos,
            })

    # Also check Indy 500 "Fastest laps" section if infobox had no fastest lap
    if not infobox["fastest_lap"] and table_fastest_lap_raw:
        infobox["fastest_lap"] = {"raw_text": table_fastest_lap_raw, "awarded": True}

    grid_basis, grid_basis_reason = detect_grid_basis(soup, bool(qualifying), qualifying, heading_texts)

    penalties_and_dsq: list[dict[str, Any]] = []
    non_finishers: list[dict[str, Any]] = []
    shared_drives_wiki: list[dict[str, Any]] = []

    penalty_kw = re.compile(
        r"(penalt|disqualif|exclud|relegat|pit lane|grid place|grid drop|second|DSQ|EX|illegal|infringement|track limit|weighbridge|fuel)",
        re.I,
    )
    for section_name, nlist in table_notes.items():
        for note in nlist:
            if penalty_kw.search(note):
                penalties_and_dsq.append({
                    "session": section_name,
                    "source": "wikipedia_footnote",
                    "note": note,
                })

    for row in qualifying:
        pos = str(row.get("pos", "")).upper()
        if pos in ("DSQ", "EX", "DNQ", "DNPQ"):
            penalties_and_dsq.append({
                "session": "qualifying",
                "driver": row.get("driver", ""),
                "number": row.get("no", ""),
                "code": pos,
                "source": "qualifying_table",
            })

    # Detect shared drives both by multi-line driver cell and by consecutive rows with same (pos, no)
    grouped_car_drivers: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in race_results:
        pos = str(row.get("pos", "") or row.get("finish", "")).upper()
        no = str(row.get("no", ""))
        drv = row.get("driver", "")
        status_text = row.get("time/retired", "")
        if pos in ("DSQ", "EX"):
            penalties_and_dsq.append({
                "session": "race",
                "driver": drv,
                "number": no,
                "code": pos,
                "reason": status_text,
                "source": "race_table",
            })
        if pos in ("RET", "DNF", "NC", "DSQ", "EX", "DNS", "DNQ", "DNPQ", "WD", "DNP") or not re.fullmatch(r"\d+", pos):
            non_finishers.append({
                "pos": pos,
                "number": no,
                "driver": drv,
                "constructor": row.get("constructor", ""),
                "laps": row.get("laps", ""),
                "status_text": status_text,
            })
        if row.get("driver_lines") and len(row["driver_lines"]) > 1:
            shared_drives_wiki.append({
                "pos": pos,
                "number": no,
                "drivers": row["driver_lines"],
                "constructor": row.get("constructor", ""),
                "laps": row.get("laps", ""),
                "points_raw": row.get("points", ""),
            })
        elif pos and no:
            grouped_car_drivers.setdefault((pos, no), []).append(row)

    for (pos, no), rows_grp in grouped_car_drivers.items():
        if len(rows_grp) > 1:
            shared_drives_wiki.append({
                "pos": pos,
                "number": no,
                "drivers": [r.get("driver", "") for r in rows_grp],
                "constructor": rows_grp[0].get("constructor", ""),
                "laps": rows_grp[0].get("laps", ""),
                "points_raw": " / ".join(str(r.get("points", "")) for r in rows_grp),
            })

    return {
        "source_name": "Wikipedia",
        "source_url": source_url,
        "licence": "CC BY-SA 4.0",
        "retrieved_at": retrieved_at,
        "wikidata_qid": wikidata_qid,
        "infobox": infobox,
        "grid_basis": grid_basis,
        "grid_basis_reason": grid_basis_reason,
        "pre_qualifying": pre_qualifying,
        "qualifying": qualifying,
        "starting_grid": starting_grid,
        "sprint_qualifying": sprint_qualifying,
        "sprint_results": sprint_results,
        "race_results": race_results,
        "penalties_and_dsq": penalties_and_dsq,
        "non_finishers": non_finishers,
        "shared_drives_wiki": shared_drives_wiki,
        "table_notes": table_notes,
    }
