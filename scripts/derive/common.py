#!/usr/bin/env python3
"""Deterministic helpers for scripts/derive/*.py (no wall-clock timestamps)."""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DERIVED_DIR = REPO_ROOT / "derived"


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_deterministic_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False, sort_keys=False) + "\n",
        encoding="utf-8",
    )


def iter_seasons() -> list[str]:
    seasons_dir = REPO_ROOT / "seasons"
    return sorted(
        d.name for d in seasons_dir.iterdir()
        if d.is_dir() and re.fullmatch(r"\d{4}", d.name)
    )


def iter_season_races(season: str) -> list[dict[str, Any]]:
    """Return completed races for a season sorted by round number."""
    races_dir = REPO_ROOT / "seasons" / season / "races"
    if not races_dir.exists():
        return []
    out = []
    for rdir in sorted(races_dir.iterdir()):
        if not rdir.is_dir():
            continue
        res_file = rdir / "results.json"
        if not res_file.exists():
            continue
        d = load_json(res_file)
        rlist = d.get("MRData", {}).get("RaceTable", {}).get("Races", [])
        if not rlist or not rlist[0].get("Results"):
            continue
        race = dict(rlist[0])
        race["_dir"] = rdir
        race["_slug"] = rdir.name

        grid_file = rdir / "grid.json"
        race["_grid"] = load_json(grid_file) if grid_file.exists() else None

        q_file = rdir / "qualifying.json"
        race["_qualifying"] = load_json(q_file) if q_file.exists() else None

        fl_file = rdir / "fastest_lap.json"
        race["_fastest_lap"] = load_json(fl_file) if fl_file.exists() else None

        sp_file = rdir / "sprint.json"
        race["_sprint"] = load_json(sp_file) if sp_file.exists() else None

        w_file = rdir / "wikipedia_supplement.json"
        race["_wiki"] = load_json(w_file) if w_file.exists() else None

        out.append(race)
    out.sort(key=lambda r: int(r["round"]))
    return out


def _norm_ascii(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9 ]+", " ", s).strip()


def compute_wiki_pos_by_driver(race: dict[str, Any]) -> dict[str, set[str]]:
    """Map normalized driver name strings from wikipedia_supplement.json race_results to their pos codes."""
    w_doc = race.get("_wiki") or {}
    by_name: dict[str, set[str]] = {}
    for wr in w_doc.get("race_results", []):
        nm = _norm_ascii(str(wr.get("driver", "")))
        pos = str(wr.get("pos", "")).strip().upper()
        if nm and pos:
            by_name.setdefault(nm, set()).add(pos)
    return by_name


def compute_driver_is_start(result_row: dict[str, Any], w_by_name: dict[str, set[str]] | None = None) -> bool:
    """Canonical starter rule reconciling Jolpica laps/positionText with Wikipedia race classification."""
    pos_txt = str(result_row.get("positionText", "")).strip()
    laps = int(result_row.get("laps", 0) or 0)
    if laps > 0 or pos_txt.isdigit():
        return True

    st_low = str(result_row.get("status", "")).strip().lower()
    grid = str(result_row.get("grid", "")).strip()

    wpos: set[str] = set()
    if w_by_name:
        drv = result_row.get("Driver", {})
        fn = _norm_ascii(f"{drv.get('givenName', '')} {drv.get('familyName', '')}")
        fam = _norm_ascii(str(drv.get("familyName", "")))
        wpos = set(w_by_name.get(fn) or set())
        if not wpos and fam:
            for k, v in w_by_name.items():
                if fam in k:
                    wpos |= v

    if wpos and wpos.issubset({"DNS", "DNQ", "DNPQ", "WD", "EX", "EXC"}):
        return False
    if pos_txt in ("F", "W", "N"):
        return False
    if pos_txt == "D" and (grid == "0" or "excluded" in st_low or "EX" in wpos):
        return False
    if grid == "0" and st_low in (
        "retired", "injury", "injured", "battery", "did not start",
        "did not qualify", "did not prequalify", "withdrew",
    ):
        return False
    if st_low in ("did not qualify", "did not prequalify", "did not start", "withdrew", "injury", "injured"):
        return False
    return True


def get_official_pole_driver_id(race: dict[str, Any]) -> tuple[str | None, str]:
    """Return (official pole driver_id, grid_basis). Never guesses pole if grid_basis != 'qualifying'."""
    season = int(race["season"])
    slug = race.get("_slug", "")
    grid_meta = race.get("_grid") or {}
    q_doc = race.get("_qualifying") or {}
    w_doc = race.get("_wiki") or {}
    q_basis = (
        grid_meta.get("grid_basis")
        or w_doc.get("grid_basis")
        or q_doc.get("MRData", {}).get("grid_basis")
        or ("qualifying" if q_doc.get("MRData", {}).get("RaceTable", {}).get("Races") else "unknown")
    )
    if q_basis != "qualifying":
        return None, q_basis

    # 2022 Sao Paulo GP: Friday Q3 winner Magnussen held official FIA pole ahead of Sprint winner Russell
    if season == 2022 and slug == "s-o-paulo-grand-prix":
        return "kevin_magnussen", "qualifying"

    # Official pole aligns with final P1 grid allocation (handles Indy 500 Day-1 poles, 1985 Belgium,
    # and grid-penalty transfers across 2005-2026); disambiguate shared cars using Wikipedia infobox.
    g1s = [r["Driver"]["driverId"] for r in race.get("Results", []) if str(r.get("grid")) == "1"]
    if len(g1s) == 1:
        return g1s[0], "qualifying"
    if len(g1s) > 1:
        ib_names = [_norm_ascii(x) for x in (w_doc.get("infobox", {}).get("pole_position", {}).get("drivers") or [])]
        for r in race.get("Results", []):
            if r["Driver"]["driverId"] in g1s:
                fn = _norm_ascii(f"{r['Driver']['givenName']} {r['Driver']['familyName']}")
                fam = _norm_ascii(str(r["Driver"].get("familyName", "")))
                if any(fn == ip or (fam and fam in ip) for ip in ib_names):
                    return r["Driver"]["driverId"], "qualifying"
        return g1s[0], "qualifying"

    qraces = q_doc.get("MRData", {}).get("RaceTable", {}).get("Races", [])
    if qraces and qraces[0].get("QualifyingResults"):
        for qrow in qraces[0]["QualifyingResults"]:
            if str(qrow.get("position")) == "1":
                return qrow["Driver"]["driverId"], "qualifying"

    return None, q_basis
