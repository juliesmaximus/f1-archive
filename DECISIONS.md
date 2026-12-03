# Pole Formula Archive — Decisions Log

All autonomous technical and editorial decisions made where specifications left choices open.

## T0: Audit Baseline (2026-12-02 23:01 IST)
- **Audit script language**: Implemented `scripts/audit.py` in Python 3 (UTF-8 enforced via `encoding='utf-8'` and `sys.stdout.reconfigure(encoding='utf-8')`) to avoid Windows `cp1252` issues.
- **Standings check scope in T0**: `scripts/audit.py` checks `driver_standings.json`, `driver_standings.cache.json`, or `standings_by_round.json` when available, and sums both race `results.json` points and `sprint.json` points. Seasons with only `standings.md` (`59` seasons at baseline) are reported as `markdown_only` until `T3` produces `standings_by_round.json`.
- **Untracked baseline helper files**: Existing untracked `seasons/audit_archive_baseline.py` and `seasons/baseline-audit-output.json` present at session start were left untouched outside git commits.
- **Exception registry path**: `data/known-exceptions.json` and `audit/standings-mismatches.json` are read optionally by `scripts/audit.py`; left unpopulated in T0 so `audit/2026-12-02-baseline.txt` captures the raw unadjusted repository state.

## T1: Repair Truncated/Over-Stored Races, 2026 Qatar, and Grid Conflicts (2026-12-02 23:16 IST)
- **21 truncated races**: Refetched from Jolpica with `limit=100` (existing `origin: jolpica` files repaired in place) and cross-checked against Wikipedia race classification tables. Note: Ergast/Jolpica includes shared-drive co-drivers as separate rows (e.g., 1955 Argentina 35 driver-rows vs 21 car entries), which matches the repo's row-per-driver convention.
- **Over-stored races**:
  - `1975/south-african-grand-prix`: Removed `wilson_fittipaldi` (DNQ on Wikipedia and omitted by Jolpica), bringing stored rows from 27 to 26.
  - `1977/german-grand-prix`: Kept all 25 rows (24 grid starters including Clay Regazzoni + Hans Heyer DSQ illegal pit-lane start per Wikipedia) and updated `MRData.total` from `23` to `25` while preserving `source_total_jolpica: "23"` and logging the exception in `data/known-exceptions.json`.
- **2026 Round 22 (Qatar) & Round 23 (Abu Dhabi)**:
  - Populated `seasons/2026/races/qatar-grand-prix/results.json` and `qualifying.json` from Wikipedia (`2026_Qatar_Grand_Prix`, CC BY-SA 4.0) per the licence rule, and cross-checked against Jolpica and `formula1.com` (0 discrepancies).
  - Did not copy Jolpica pit-stop rows into `qatar-grand-prix/pitstops.json` (Wikipedia does not publish pit-stop tables); recorded the cross-check count (`41` pit stops) in `audit/gaps.json`.
  - Round 23 (Abu Dhabi, scheduled `2026-12-06`) has not run as of `2026-12-02` and is recorded under `upcoming_races` in `data/known-exceptions.json`.
- **Grid conflicts**:
  - `2023/qatar-grand-prix`: Verified against FIA Doc 66 (`Final Starting Grid.pdf`) and FIA Doc 70 (`Infringement - Car 27`). Stored official allocated grid `14` with `actual_start_slot: "12"` documented in `data/known-exceptions.json`.
  - `2014/abu-dhabi-grand-prix`: `fia.com/documents` portal begins at 2015, so 2014 FIA PDFs are not hosted there. Cross-checked Wikipedia Qualifying (`Final grid`: Vettel 19, Ricciardo 20; Race: `PL`) and `formula1.com` Starting Grid (lists 18 grid cars, omits both pit-lane starters). Kept `19`/`20` in `results.json` with `verified: false` and full conflict note in `data/known-exceptions.json`.

## T2: Historical Qualifying/Grid, Sprints, Fastest Laps, Penalties, Shared Drives (2026-12-03 13:59 IST)
- **Preserving existing Jolpica files**: Existing non-empty `results.json`, `qualifying.json`, `sprint.json`, and `pitstops.json` files were left untouched (`origin: jolpica` in `MANIFEST.json`). Missing/empty `qualifying.json` (`631` races) and missing `sprint.json` (`24` sprint races in 2021–2025) were populated from Wikipedia (`CC BY-SA 4.0`).
- **Supplemental structured per-race files**: Stored `wikipedia_supplement.json`, `grid.json` (with `grid_basis` and `pole_eligible`), `fastest_lap.json`, `penalties_and_status.json` (penalties, DSQs, non-finisher statuses, structured `shared_drives`), `wikidata_race.json` (`CC0`), and `sprint_qualifying.json` (2023–2026 sprint shootouts/qualifying) across all `1,171` completed races, plus `wikipedia_season.json` for all `77` seasons.
- **2026 Round 7 URL**: `results.json` held `https://en.wikipedia.org/wiki/2026_Barcelona-Catalunya` (404); resolved via Wikipedia's 2026 season table to `https://en.wikipedia.org/wiki/2026_Barcelona-Catalunya_Grand_Prix`.
- **Pit stops (2011–2026)**: Wikipedia does not carry pit-stop lap/duration tables; per the licence rule, Jolpica pit-stop rows were not copied into new files. Performed read-only `limit=1` count cross-checks against Jolpica for all `311` missing 2011–2026 races and recorded counts in `audit/gaps.json`.
- **2021 Belgian Grand Prix fastest lap**: Stored `awarded: false` with `driver: null` matching Wikipedia's `"Not recognised"` official record.

## T3: Round-by-Round Standings & Points Reconciliation (2026-12-03 14:05 IST)
- **Season scoring rules**: Encoded all 77 seasons' scoring tables, fastest-lap bonus rules, shared-drive splits (1950–1957), best-N / split-halves dropped-score rules (1950–1990), 2014 Abu Dhabi double points, 2021–2026 sprint scoring, 2022+ graduated shortened-race scale, 2025 end of fastest-lap bonus, and official FIA exclusions/deductions (`1984 Tyrrell`, `1995 Brazil Benetton/Williams WCC`, `1997 Michael Schumacher WDC`, `2000 Austria McLaren -10 WCC`, `2007 McLaren Spygate WCC`, `2018 Sahara Force India reset`, `2020 Racing Point -15 WCC`) in `regulations/points-systems.json`.
- **1958–1961 Constructors' Cup**: Computed WCC points using the constructor-specific tables (no fastest-lap bonus in 1958–1959; `8-6-4-3-2-1` in 1961; highest-scoring car only in 1958–1978; Indy 500 excluded in 1958–1960).
- **1983 Williams-Ford / Williams-Honda**: `results.json` groups all 1983 Williams entries under `constructorId: williams` (38 pts total), whereas FIA's 1983 WCC split `Williams-Ford` (36 pts, R1–R14) and `Williams-Honda` (2 pts, R15); documented in `audit/standings-mismatches.json`.
- **Tie-breaking**: Implemented FIA Article 7.2 countback (most 1st, 2nd, 3rd... places) in `scripts/build_standings_t3.py`.

## T4: Drivers, Constructors, Circuits, and On-This-Day (2026-12-03 15:14 IST)
- **Driver scope**: Built JSON + Markdown dossiers for all `821` drivers appearing in `results.json` (`793` with race starts, `28` DNQ/DNS/WD entrants) so every driver row in the database has a linked record.
- **Legacy duplicate Markdown slugs**: Preserved pre-existing `constructors/alfa-romeo.md` (alongside `alfa.json/.md`), `circuits/autodromo-hermanos-rodriguez.md` (alongside `hermanos-rodriguez.json/.md`), and `circuits/caesars-palace.md` (alongside `las-vegas.json/.md`) per Hard Rule 5 without deleting existing history.
- **Archive vs external count discrepancies**: Computed `starts`, `wins`, `poles` (`qualifying position 1 where grid_basis == 'qualifying'`), `podiums`, `fastest_laps`, `points`, and `titles` from stored rows, compared against Wikipedia infoboxes and Wikidata (`CC0`), stored both values, and flagged any discrepancy (`verified: false`) inside `source_discrepancies` (e.g., 2026 active WDC leader Antonelli, grid-penalty pole distinctions such as Alonso 23 vs 22, Hamilton 106 vs 105, Verstappen 54 vs 51).
- **On-this-day**: Derived `on-this-day.json` (`301` calendar days) deterministically from stored race dates, debuts, first wins, first qualifying poles, and title-deciding rounds.

## T5: Deterministic Derived Tables (2026-12-03 15:18 IST)
- **Byte-identical reproducibility**: Excluded wall-clock generation timestamps from all `derived/*.json` outputs so re-running `python scripts/derive/build_all.py` from scratch yields byte-identical SHA-256 hashes across all 7 tables.
- **Pole definition**: Strictly counted `qualifying` position 1 where `grid_basis == "qualifying"` (or 2021 Sprint Qualifying winner per 2021 rules), omitting non-qualifying sessions without guessing.
- **Streaks dual metric**: `derived/streaks.json` reports both `consecutive_championship_rounds` (e.g., Verstappen 10 wins) and `consecutive_driver_starts` (which includes Ascari's 1952–1953 streak skipping the 1953 Indy 500).
- **Title fight scope**: `scripts/derive/build_all.py` generates `derived/title_fight_2026.json`, while `scripts/derive/title_fight.py --season <YYYY>` (or `--all`) supports any season on demand.

## T6: Verification Layer & Parser Fixtures (2026-12-03 15:20 IST)
- **Representative `formula1.com` read-only sampling**: `scripts/verify.py` verifies winners, poles, standings, and external driver counts across all 77 seasons offline, and runs read-only `formula1.com` winner cross-checks across 10 representative eras (`1950`, `1961`, `1975`, `1988`, `1997`, `2007`, `2014`, `2021`, `2023`, `2026`; or `--full-f1` for all 77 seasons) with 3-second pacing.
- **Frozen HTML fixtures**: Stored 5 representative frozen Wikipedia race pages (`1950_british_gp.html`, `1957_indianapolis_500.html`, `1989_brazilian_gp.html`, `2021_british_gp.html`, `2023_qatar_gp.html`) under `fixtures/` so `tests/test_wiki_parsers.py` fails immediately if parser behaviour or table extraction regresses.
- **Documented open issues**: Unresolved historical/active external count differences (`314`), `2014/abu-dhabi-grand-prix` pit-lane order, and upcoming `2026/abu-dhabi-grand-prix` are emitted into `audit/open-issues.json` without silent overrides.

## T7: Worker-Ready Update Pipeline (2026-12-03 15:23 IST)
- **Zero-dependency Node `Store` abstraction**: Implemented `scripts/update-latest.mjs` with `LocalFileStore` (`exists`, `readJson`, `writeJson`, `listDirs`) and injected `fetchImpl` / rate limiting (`>= 3050 ms` per host, `robots.txt` respected) so a Cloudflare Worker cron can drop in an `R2Store` or `D1Store` adapter without touching update logic.
- **Licence-clean round construction**: When a new completed round is ingested, `results.json` rows are constructed directly from parsed Wikipedia (`CC BY-SA 4.0`) data, using Jolpica strictly as a read-only cross-check (`exit_code = 1` on podium/row-count mismatch).
- **Retirement of GitHub Actions**: Marked `.github/workflows/update-current-season.yml` (`if: false`, removed cron schedule) and all GitHub Actions references in `UPDATE_GUIDE.md` and `f1_archive_antigravity_prompt.md` as obsolete, directing operators to `docs/UPDATE.md`.

## T8: Housekeeping, Manifest & Final Report (2026-12-03 15:26 IST)
- **Data file manifest scope**: `MANIFEST.json` inventories all `9,617` structured data JSON files across `seasons/**/*.json`, `drivers/*.json`, `constructors/*.json`, `circuits/*.json`, `derived/*.json`, `regulations/*.json`, `data/*.json`, and `on-this-day.json` with SHA-256 hash, row count, origin (`wikipedia`, `jolpica`, `wikidata`, `derived`), licence, and last verified date, excluding ephemeral `audit/` reports so verification runs do not invalidate manifest hashes.
- **Dynamic README generation**: `README.md` is strictly script-generated by `scripts/build_housekeeping_t8.py` from stored files and uses **Pole Formula** branding throughout without restricted terms in the brand title, handle, or tagline.

## Task C: 2014 Abu Dhabi Grand Prix Pit-Lane Start Order (2026-12-03 20:25 IST)
- **2014 season, round 19 (`2014/abu-dhabi-grand-prix`)**: Populated all 20 starters in `seasons/2014/races/abu-dhabi-grand-prix/grid.json` (`starting_grid`), confirming `PL-1` = Sebastian Vettel (`#1`, allocated grid `19`, FP3 `1:42.679`) and `PL-2` = Daniel Ricciardo (`#3`, allocated grid `20`, FP3 `1:42.773`) per 2014 Sporting Regulations Art. 36.2(e), Wikipedia Qualifying `Final grid`, and Jolpica `results.json`. Flagged `verified: false` in `grid.json` and `data/known-exceptions.json` because `formula1.com` Starting Grid omits slots 19–20 and `fia.com/documents` begins in 2015 (HTTP `500`/`404` for 2014 PDFs).

## Task D: Remediation of 314 External Driver-Count Differences (2026-12-03 20:49 IST)
- **Canonical start classification (`compute_driver_is_start`)**: Extracted a single shared helper in `scripts/derive/common.py` used by `scripts/build_entities_t4.py` and `scripts/verify.py`. Drivers who ran `laps > 0` or achieved a numeric classification (`positionText.isdigit()`) are counted as starts even when Jolpica labels `status: "Withdrew"` (fixing 23 cases such as 1996 Monaco R6 Frentzen and 2013 Malaysia R2 Button). Drivers with `laps == 0` whose Wikipedia race table classifies `DNS`, `DNQ`, `DNPQ`, `WD`, or `EX` (or `grid == "0"` non-start entries) are excluded as non-starters.
- **Shared-drive deduplication**: Deduplicated per-race `starts`, `wins`, `podiums`, `poles`, and `fastest_laps` in `scripts/build_entities_t4.py` and `scripts/verify.py` so shared drives (e.g., Fangio, Ascari, Moss, Farina, Clark) never double-count poles or fastest laps. Shared podiums across two distinct cars in `1955 R1` (`farina`, `trintignant`) are documented in `data/known-exceptions.json` under cause `shared drive`.
- **Official pole position rule (`get_official_pole_driver_id`)**: Aligned official poles with FIA/Formula1.com/Wikipedia official P1 grid allocations across `1950–2026` (handling Indy 500 Day-1 poles in `1951–1960`, `1985 R13` Alain Prost, and `2005–2026` grid-penalty pole transfers, while preserving `2022 R21` Friday Q3 pole winner Kevin Magnussen).
- **Wikipedia Formula One infobox scoping**: Updated `parse_wiki_page_details` in `scripts/build_entities_t4.py` to scope career stats to `"Formula One"` infobox sections only (preventing Super GT / Stock Car / WEC / Formula E / USAC / MotoGP `350 cc` numbers from polluting F1 comparisons) and refreshed the affected multi-series driver pages.
- **Zero unexplained differences**: Reduced external driver discrepancies across all `821` drivers (`1950–2026`, rounds covered per driver career) from `314` down to `20`, all documented with exact cause and URL in `data/known-exceptions.json` (`driver_count_exceptions`), enforced by `scripts/audit.py` and `scripts/verify.py`.
