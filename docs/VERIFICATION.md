# Pole Formula Verification Standard

This document defines when stored facts may be marked `verified: true` and how conflicts are recorded.

## 1. Two-Source Verification Rule

A fact may carry `verified: true` only when **two independent sources** agree on the exact value. If two sources disagree, both values are stored with `verified: false` and a conflict note.

| Fact Category | Primary Stored Source (Reusable Licence) | Independent Cross-Check Source(s) (Read-Only) | Conflict Handling |
| :--- | :--- | :--- | :--- |
| **Race Wins & Podiums** | Wikipedia Race Classification (`CC BY-SA 4.0`) / existing `origin: jolpica` results | `formula1.com` race results + Wikidata (`P1346`, `CC0`) | Store both, set `verified: false`, log in `audit/open-issues.json` |
| **World Drivers' & Constructors' Titles** | Computed via `scripts/build_standings_t3.py` + Wikipedia Season page (`CC BY-SA 4.0`) | `formula1.com` standings + stored `standings.md` / FIA exclusions | Document exclusions/dropped scores in `audit/standings-mismatches.json` |
| **Pole Positions** | Wikipedia Qualifying / Grid (`grid_basis == "qualifying"` only, `CC BY-SA 4.0`) | `formula1.com` qualifying/grid + Wikidata (`P3764`, `CC0`) | Never claim a pole where `grid_basis != "qualifying"` |
| **All-Time & Season Records** | Computed deterministically in `derived/records.json` from stored race rows | Wikipedia infobox / Wikidata counts | Store both archive total and Wikidata/Wikipedia count if they differ |
| **Race Dates & Calendar** | Wikipedia Race Infobox (`CC BY-SA 4.0`) | Wikidata (`P585` / `P580` / `P582`, `CC0`) + `formula1.com` calendar | Flag any date mismatch in `audit/open-issues.json` |
| **Fastest Laps** | Wikipedia Race Infobox (`CC BY-SA 4.0`) | Existing `results.json` `FastestLap` (2004+) / Wikidata (`P5053`) / Wikipedia season table | Store both if tied or unrecognised (e.g., 2021 Belgium) |
| **Driver / Team / Circuit Metadata** | Wikipedia Infobox (`CC BY-SA 4.0`) + computed totals | Wikidata Entity JSON (`CC0`) | Flag count discrepancies (e.g., archive vs Wikidata) |
| **Grid Penalties & Starting Slots** | Wikipedia Qualifying/Race footnotes (`CC BY-SA 4.0`) | Official FIA Stewards/Classification PDFs (cited, not copied) + `formula1.com` | Cite FIA Doc number; store conflict note if sources diverge |
| **Pit Stops (2011+)** | Stored only where already present (`origin: jolpica` 2026 R1–R21) | Jolpica `pitstops.json?limit=1` count comparison | Wikipedia omits pit-stop tables; gaps recorded in `audit/gaps.json` |

## 2. Licence Policy

- **Stored copies**: Only sources whose licence permits reuse are copied into new repository files: Wikipedia (`CC BY-SA 4.0`), Wikidata (`CC0`), Wikimedia Commons (per-file licence).
- **Read-only cross-checks**: `formula1.com`, official FIA PDFs, and Jolpica-F1 are used for verification and count comparisons only. Existing Jolpica-derived files are preserved as-is and tagged `origin: jolpica` in `MANIFEST.json`.

## 3. Running Verification & Parser Regression Tests

```bash
python scripts/verify.py
python -m unittest discover -s tests -p "test_*.py"
```

- `scripts/verify.py` exits non-zero if any unexplained discrepancy is found across seasons, standings, careers, or cross-checks.
- `fixtures/` holds frozen Wikipedia HTML snapshots per parser type; `tests/test_wiki_parsers.py` fails immediately if table extraction shapes break.
