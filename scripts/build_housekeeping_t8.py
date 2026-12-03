#!/usr/bin/env python3
"""T8 Housekeeping: Generate MANIFEST.json and refresh README.md counts dynamically."""

from __future__ import annotations

import collections
import glob
import hashlib
import json
import re
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def inspect_data_file(path: Path) -> dict:
    rel = str(path.relative_to(REPO_ROOT)).replace("\\", "/")
    h = sha256_file(path)
    row_count = 0
    origin = "derived"
    source = "Pole Formula computed"
    licence = "CC BY-SA 4.0 / CC0"
    last_verified = "2026-12-02"

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {
            "path": rel,
            "sha256": h,
            "row_count": 0,
            "origin": "unknown",
            "source": "unknown",
            "licence": "unknown",
            "last_verified": last_verified,
        }

    if isinstance(data, dict):
        if "MRData" in data:
            mr = data["MRData"]
            origin = mr.get("origin", "jolpica")
            source = mr.get("source_url") or mr.get("url") or "https://api.jolpi.ca/ergast/f1/"
            licence = mr.get("licence", "Read-only legacy Jolpica snapshot (origin: jolpica)")
            if mr.get("retrieved_at"):
                last_verified = mr["retrieved_at"][:10]
            rt = mr.get("RaceTable", {}).get("Races", [])
            st = mr.get("StandingsTable", {}).get("StandingsLists", [])
            if rt:
                r0 = rt[0]
                for k in ("Results", "QualifyingResults", "SprintResults", "PitStops"):
                    if k in r0:
                        row_count = len(r0[k])
                        break
                else:
                    row_count = len(rt)
            elif st:
                s0 = st[0]
                for k in ("DriverStandings", "ConstructorStandings"):
                    if k in s0:
                        row_count = len(s0[k])
                        break
        else:
            origin = data.get("origin") or (
                "wikidata" if "wikidata" in rel or data.get("source_name") == "Wikidata"
                else ("wikipedia" if data.get("source_name") in ("Wikipedia", "Wikipedia + Wikidata") else "derived")
            )
            source = data.get("source_url") or (
                "https://www.wikidata.org" if origin == "wikidata" else "Pole Formula archive"
            )
            licence = data.get("licence", licence)
            if data.get("retrieved_at"):
                last_verified = data["retrieved_at"][:10]
            elif data.get("generated_at"):
                last_verified = data["generated_at"][:10]
            for k in ("rows", "qualifying", "rounds", "duels", "by_driver", "race_history", "career_stints", "issues", "mismatches", "days"):
                if k in data and isinstance(data[k], (list, dict)):
                    row_count = len(data[k])
                    break

    return {
        "path": rel,
        "sha256": h,
        "row_count": row_count,
        "origin": origin,
        "source": source,
        "licence": licence,
        "last_verified": last_verified,
    }


def build_manifest() -> dict:
    patterns = [
        "seasons/**/*.json",
        "drivers/*.json",
        "constructors/*.json",
        "circuits/*.json",
        "derived/*.json",
        "regulations/*.json",
        "data/*.json",
        "on-this-day.json",
    ]
    files: list[Path] = []
    for pat in patterns:
        files.extend(Path(p) for p in glob.glob(str(REPO_ROOT / pat), recursive=True))
    files = sorted(set(files))

    entries = [inspect_data_file(p) for p in files]
    origin_counts = collections.Counter(e["origin"] for e in entries)

    manifest = {
        "generated_at": utc_now(),
        "total_files": len(entries),
        "by_origin": dict(origin_counts),
        "files": entries,
    }
    (REPO_ROOT / "MANIFEST.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return manifest


def update_readme() -> None:
    seasons_dirs = sorted(
        d.name for d in (REPO_ROOT / "seasons").iterdir() if d.is_dir() and re.fullmatch(r"\d{4}", d.name)
    )
    race_dirs = sorted(glob.glob(str(REPO_ROOT / "seasons/*/races/*")))
    res_count = 0
    result_rows = 0
    quali_count = 0
    grid_count = 0
    sprint_count = 0
    fl_count = 0
    pit_count = 0
    pit_verified_count = 0
    pit_2011_2026_races = 0
    sbr_count = sum(1 for y in seasons_dirs if (REPO_ROOT / "seasons" / y / "standings_by_round.json").exists())

    for rd in race_dirs:
        p = Path(rd)
        if int(p.parent.parent.name) >= 2011:
            pit_2011_2026_races += 1
        rf = p / "results.json"
        if rf.exists():
            d = json.loads(rf.read_text(encoding="utf-8"))
            rs = d.get("MRData", {}).get("RaceTable", {}).get("Races", [])
            if rs and rs[0].get("Results"):
                res_count += 1
                result_rows += len(rs[0]["Results"])
        qf = p / "qualifying.json"
        if qf.exists():
            d = json.loads(qf.read_text(encoding="utf-8"))
            qs = d.get("MRData", {}).get("RaceTable", {}).get("Races", [])
            if qs and qs[0].get("QualifyingResults"):
                quali_count += 1
        if (p / "grid.json").exists():
            grid_count += 1
        sf = p / "sprint.json"
        if sf.exists():
            d = json.loads(sf.read_text(encoding="utf-8"))
            ss = d.get("MRData", {}).get("RaceTable", {}).get("Races", [])
            if ss and ss[0].get("SprintResults"):
                sprint_count += 1
        flf = p / "fastest_lap.json"
        if flf.exists():
            fld = json.loads(flf.read_text(encoding="utf-8"))
            if fld.get("awarded") is not False and (fld.get("driver") or fld.get("Driver")):
                fl_count += 1
        pf = p / "pitstops.json"
        if pf.exists():
            d = json.loads(pf.read_text(encoding="utf-8"))
            mr_p = d.get("MRData", {})
            ps = mr_p.get("RaceTable", {}).get("Races", [])
            if ps and ps[0].get("PitStops"):
                pit_count += 1
                if mr_p.get("verified"):
                    pit_verified_count += 1

    drv_json = len(list((REPO_ROOT / "drivers").glob("*.json")))
    drv_md = len(list((REPO_ROOT / "drivers").glob("*.md")))
    con_json = len(list((REPO_ROOT / "constructors").glob("*.json")))
    con_md = len(list((REPO_ROOT / "constructors").glob("*.md")))
    cir_json = len(list((REPO_ROOT / "circuits").glob("*.json")))
    cir_md = len(list((REPO_ROOT / "circuits").glob("*.md")))
    derived_cnt = len(list((REPO_ROOT / "derived").glob("*.json"))) if (REPO_ROOT / "derived").exists() else 0

    lines = [
        "# Pole Formula — World Championship Statistical Archive (1950–2026)",
        "",
        "Verified motorsport statistical repository powering Pole Formula editorial, social Reels, and data tools.",
        "",
        "## Current Archive Counts (Generated by `scripts/build_housekeeping_t8.py`)",
        "",
        f"- **Seasons**: {len(seasons_dirs)} ({seasons_dirs[0]}–{seasons_dirs[-1]})",
        f"- **Race Folders**: {len(race_dirs)} ({res_count} completed with results; {len(race_dirs) - res_count} upcoming)",
        f"- **Result Rows**: {result_rows:,}",
        f"- **Qualifying JSON Coverage**: {quali_count} / {len(race_dirs)}",
        f"- **Grid & Basis Coverage (`grid.json`)**: {grid_count} / {len(race_dirs)}",
        f"- **Sprint Coverage**: {sprint_count} sprint weekends",
        f"- **Fastest Lap Coverage**: {fl_count} / {len(race_dirs)}",
        f"- **Pit-Stop JSON Coverage (2011–2026)**: {pit_count} / {pit_2011_2026_races} race folders ({pit_verified_count} two-source verified; remaining details in `audit/gaps.json`)",
        f"- **Standings by Round**: {sbr_count} / {len(seasons_dirs)} seasons",
        f"- **Drivers**: {drv_json} JSON / {drv_md} Markdown pages",
        f"- **Constructors**: {con_json} JSON / {con_md} Markdown pages",
        f"- **Circuits**: {cir_json} JSON / {cir_md} Markdown pages",
        f"- **Derived Tables (`derived/`)**: {derived_cnt} tables + `on-this-day.json`",
        "",
        "## Repository Structure",
        "",
        "- `seasons/<YYYY>/`: Season calendar, `standings_by_round.json`, `wikipedia_season.json`, and `races/<slug>/` dossiers (`results.json`, `qualifying.json`, `grid.json`, `fastest_lap.json`, `penalties_and_status.json`, `sprint.json`, `sprint_qualifying.json`, `wikidata_race.json`).",
        "- `drivers/`, `constructors/`, `circuits/`: Structured JSON + Markdown profiles with archive-computed totals cross-checked against Wikipedia (`CC BY-SA 4.0`) and Wikidata (`CC0`).",
        "- `derived/`: Reproducible editorial tables built by `scripts/derive/build_all.py`.",
        "- `regulations/points-systems.json`: Season-by-season championship scoring, dropped-score, sprint, and shortened-race rules.",
        "- `scripts/`: Audit (`audit.py`), verification (`verify.py`), builders, `derive/` scripts, and `update-latest.mjs` (Node, Cloudflare Worker cron compatible).",
        "- `docs/`: [VERIFICATION.md](docs/VERIFICATION.md), [UPDATE.md](docs/UPDATE.md).",
        "- `audit/` & `MANIFEST.json`: Baseline/after-task audit snapshots, verification logs, open issues, and file manifest.",
        "",
        "## Licensing & Verification Policy",
        "",
        "All newly ingested data comes from reusable-licence sources: Wikipedia (`CC BY-SA 4.0`), Wikidata (`CC0`), and Wikimedia Commons. Read-only cross-checks use `formula1.com`, official FIA documents, and Jolpica-F1. Existing Jolpica-derived files are tagged `origin: jolpica` in `MANIFEST.json`.",
        "",
        f"Generated: {time.strftime('%Y-%m-%d')} (local IST)",
        "",
    ]
    (REPO_ROOT / "README.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    manifest = build_manifest()
    update_readme()
    print(f"Wrote MANIFEST.json ({manifest['total_files']} files, origins={manifest['by_origin']}) and refreshed README.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
