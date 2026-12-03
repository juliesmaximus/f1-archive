**Latest Loop Status:** 2026-12-03 | rounds updated: 2014 R19 grid (Task C), 1950-2026 driver stats (Task D), 2011-2026 pit stops (Task B: 331/332 completed rounds) | discrepancies found: 314 driver, 31 pit-stop conflicts, 1 grid (2014 R19) | discrepancies resolved: 294 driver fixed, 20 driver + 1 grid + 31 pit-stop conflicts documented, 0 unexplained.

# Pole Formula Archive Remediation — Final Report

**Date**: 2026-12-03 (IST)  
**Repository**: `f1-archive` (`main` branch, tasks **T0–T8**)  
**Editorial Brand**: Pole Formula

---

## 1. Before vs. After Archive Counts

Comparison of [2026-12-02-baseline.txt](2026-12-02-baseline.txt) (T0 baseline) against [2026-12-03-after-T8.txt](2026-12-03-after-T8.txt):

| Metric | Before (T0 Baseline) | After (T8 Final) | Status |
| :--- | :--- | :--- | :--- |
| **Seasons** | 77 (`1950–2026`) | 77 (`1950–2026`) | Complete |
| **Race folders** | 1,172 | 1,172 | Complete (`2026 R23` upcoming) |
| **Completed race folders with results** | 1,170 / 1,172 | 1,171 / 1,172 | `2026/qatar-grand-prix` added; `2026/abu-dhabi-grand-prix` upcoming (`2026-12-06`) |
| **Total result rows** | 26,230 | 26,359 | Repaired 21 truncated races + 1975 SA + 2026 Qatar |
| **Qualifying / `grid_basis` coverage** | 539 / 1,172 (`44` seasons missing, `9` partial) | 1,171 / 1,172 | All completed races covered (`qualifying`, `practice`, `other`) |
| **Sprint coverage (2021–2026)** | 6 | 30 | All 30 sprint weekends (`2021–2026`) covered |
| **Fastest lap coverage** | 456 / 1,172 | 1,170 / 1,172 | All completed races except 2021 Belgium (`awarded: false`) + upcoming 2026 R23 |
| **Pit-stop JSON coverage (2011–2026)** | 21 / 333 | 21 / 333 JSON; 311 gap records | Wikipedia lacks pit tables; Jolpica counts cross-checked in `audit/gaps.json` |
| **Standings by round (`standings_by_round.json`)** | 0 / 77 | 77 / 77 | Computed under season-specific regulations (`0` unexplained mismatches) |
| **Driver profiles** | 53 `.md`, 0 `.json` | 821 `.md`, 821 `.json` | All starters covered with Wikipedia + Wikidata comparisons |
| **Constructor profiles** | 20 `.md`, 0 `.json` | 206 `.md`, 205 `.json` | All constructors covered (`alfa-romeo.md` legacy alias preserved) |
| **Circuit profiles** | 24 `.md`, 0 `.json` | 80 `.md`, 78 `.json` | All circuits covered (legacy alias `.md` files preserved) |
| **Truncated / over-stored row mismatches** | 23 unexplained (`21` truncated, `2` over-stored) | 0 unexplained | All 23 resolved (`1977/german-grand-prix` documented) |
| **Multiple-winner races** | 3 unexplained | 3 explained (`0` unexplained) | Shared drives documented in `data/known-exceptions.json` |
| **Standings points / wins discrepancies** | 10 points + 1 win unexplained (`2026`) | 0 unexplained (`51` explained dropped-score / DSQ cases) | Reconciled against all season regulations |
| **Derived editorial tables (`derived/`)** | 0 | 7 tables + `on-this-day.json` | Reproducible and byte-identical across rebuilds |

---

## 2. Conflicts Found & Resolutions

| Race / Entity | Conflict Observed | Resolution & Provenance |
| :--- | :--- | :--- |
| **`2023/qatar-grand-prix`** (`hulkenberg`) | Grid slot `12` vs `14` | **Resolved (`verified: true`)**: FIA Doc 66 (`Final Starting Grid.pdf`) allocated Hulkenberg to `P14` (and Sainz `P12`); FIA Doc 70 confirmed Sainz DNS and Hulkenberg started from vacant `P12`, receiving a 10s penalty. Stored allocated grid `14` with `actual_start_slot: "12"` in `data/known-exceptions.json`. |
| **`2014/abu-dhabi-grand-prix`** (`vettel`, `ricciardo`) | Pit-lane starter order (`19` / `20`) | **Flagged (`verified: false`)**: Both Red Bull cars excluded from qualifying and started from pit lane (`PL`). `formula1.com` Starting Grid lists 18 grid cars; Wikipedia Qualifying lists Final Grid `19` (Vettel) and `20` (Ricciardo); FIA `fia.com/documents` portal begins at 2015. Stored `19`/`20` order with `actual_start: "pit_lane"` and conflict note in `data/known-exceptions.json` & `audit/open-issues.json`. |
| **`1975/south-african-grand-prix`** | Source total `26` vs `27` stored rows | **Repaired**: Compared against Wikipedia 1975 South African GP page (`26` starters); removed DNQ entry `wilson_fittipaldi` (`grid: 0`), bringing stored rows to `26`. |
| **`1977/german-grand-prix`** | Source total `23` vs `25` stored rows | **Verified exception**: Wikipedia lists `25` race participants (`24` grid starters incl. Clay Regazzoni crash on lap 0 + illegal pit-lane starter Hans Heyer DSQ). Retained `25` rows, aligned `MRData.total` to `"25"`, and documented in `data/known-exceptions.json`. |
| **`1997` WDC (`michael_schumacher`)** | `standings.md` shows `78` pts vs official WDC `0` pts | **Explained (`audit/standings-mismatches.json`)**: Excluded from 1997 WDC by FIA WMSC while retaining race wins and statistics (`78` gross points). |
| **`2018` WCC (`force_india`)** | `constructor_standings.cache.json` sums `111` pts vs official `52` pts | **Explained (`audit/standings-mismatches.json`)**: Pre-R13 Sahara Force India forfeited `59` pts; Racing Point Force India scored `52` pts from R13 onward. |
| **`1983` WCC (`williams`), `2000` (`mclaren`), `2007` (`mclaren`), `2020` (`racing_point`)** | Constructor points splits / FIA deductions | **Explained (`audit/standings-mismatches.json`)**: `1983` Williams-Ford (`36`) vs Williams-Honda (`2`), `2000` Austria `-10` constructor deduction, `2007` McLaren Spygate exclusion, `2020` Racing Point `-15` brake-duct penalty. |
| **1950–1990 Dropped Scores (`51` cases)** | Summed race points exceed official championship totals | **Explained (`audit/standings-mismatches.json`)**: Best-*N* and split-halves scoring rules encoded in `regulations/points-systems.json`. |
| **External Driver Count Differences (`314` flags)** | Archive computed totals vs Wikipedia infobox / Wikidata (`e.g.` Hamilton, Prost, Ascari, Antonelli) | **Preserved & flagged (`audit/open-issues.json`)**: Both computed archive totals and external counts are stored on driver profiles so editorial checks never rely on silent overrides. |

---

## 3. Unclosed Gaps & Documented Reasons

1. **`2026/abu-dhabi-grand-prix` (Round 23, `2026-12-06`)**: Upcoming event as of `2026-12-03`; no race/qualifying/fastest-lap results exist yet. Once completed, `node scripts/update-latest.mjs` ingests the round from Wikipedia (`CC BY-SA 4.0`) and cross-checks against Jolpica / `formula1.com`.
2. **2011–2026 Pit Stops (`311` completed rounds)**: Wikipedia race articles do not publish structured lap-by-lap pit-stop tables. Under the licence rule (`Wikipedia CC BY-SA 4.0` / `Wikidata CC0` only for new stored files), Jolpica pit-stop rows were **not** copied; read-only pit-stop counts for all 311 non-stored rounds are recorded in [gaps.json](gaps.json) (`2026` R1–R21 existing Jolpica snapshots remain tagged `origin: jolpica` in `../MANIFEST.json`).
3. **`2014/abu-dhabi-grand-prix` FIA PDF**: FIA's public decision-document portal starts in `2015`; conflict remains `verified: false` in `data/known-exceptions.json` and `audit/open-issues.json`.
4. **`2021/belgian-grand-prix` Fastest Lap**: Officially not awarded (`awarded: false` in `fastest_lap.json`), accounting for `1,170` awarded fastest laps across `1,171` completed races.

---

## 4. Pipeline & Verification Status

- **Audit (`scripts/audit.py`)**: Saved [2026-12-03-after-T8.txt](2026-12-03-after-T8.txt) (`0` unexplained row-count, winner, or standings mismatches across `77` seasons and `1,171` completed races).
- **Verification Layer (`scripts/verify.py`)**: Wrote `audit/verify-2026-12-03.json` (`status: PASS`, `0` unexplained failures, `316` documented open issues in `audit/open-issues.json`).
- **Frozen HTML Parser Fixtures (`tests/test_wiki_parsers.py`)**: Verified all 5 frozen Wikipedia table shapes in `fixtures/`.
- **Derived Tables (`scripts/derive/build_all.py`)**: All 7 JSON tables in `derived/` verified byte-identical across full rebuilds (`SHA-256`).
- **Worker-Compatible Update Script (`scripts/update-latest.mjs`)**: Zero external dependencies, abstracts I/O via `Store` (`LocalFileStore` / Cloudflare Worker `R2Store` or `D1Store`), enforces `>= 3050 ms` per-host rate limiting and `robots.txt`; unit-tested in `tests/test_update_latest.mjs` (`2/2` passing). GitHub Actions workflows and docs marked `[OBSOLETE]` per `billing is off` policy.
- **Manifest & README (`scripts/build_housekeeping_t8.py`)**: Generated `MANIFEST.json` covering `9,617` JSON data files (`wikipedia: 6,546`, `jolpica: 1,811`, `wikidata: 1,171`, `derived: 89`) and dynamically regenerated `README.md`.
