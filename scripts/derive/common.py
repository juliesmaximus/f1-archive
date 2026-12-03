#!/usr/bin/env python3
"""Deterministic helpers for scripts/derive/*.py (no wall-clock timestamps)."""

from __future__ import annotations

import json
import re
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

        out.append(race)
    out.sort(key=lambda r: int(r["round"]))
    return out


def get_official_pole_driver_id(race: dict[str, Any]) -> tuple[str | None, str]:
    """Return (driver_id, grid_basis). Never guesses pole if grid_basis != 'qualifying'."""
    season = int(race["season"])
    grid_meta = race.get("_grid") or {}
    q_doc = race.get("_qualifying") or {}
    q_basis = (
        grid_meta.get("grid_basis")
        or q_doc.get("MRData", {}).get("grid_basis")
        or ("qualifying" if q_doc.get("MRData", {}).get("RaceTable", {}).get("Races") else "unknown")
    )
    if q_basis != "qualifying":
        return None, q_basis

    # 2021 Sprint Qualifying trial: official pole position was awarded to Sprint winner
    if season == 2021 and race.get("_sprint"):
        sraces = race["_sprint"].get("MRData", {}).get("RaceTable", {}).get("Races", [])
        if sraces and sraces[0].get("SprintResults"):
            for srow in sraces[0]["SprintResults"]:
                if str(srow.get("position")) == "1":
                    return srow["Driver"]["driverId"], "qualifying"

    # Primary: qualifying.json position 1
    qraces = q_doc.get("MRData", {}).get("RaceTable", {}).get("Races", [])
    if qraces and qraces[0].get("QualifyingResults"):
        for qrow in qraces[0]["QualifyingResults"]:
            if str(qrow.get("position")) == "1":
                return qrow["Driver"]["driverId"], "qualifying"

    # Fallback: results.json grid == "1" ONLY when grid_basis == "qualifying"
    for r in race.get("Results", []):
        if str(r.get("grid")) == "1":
            return r["Driver"]["driverId"], "qualifying"

    return None, q_basis
