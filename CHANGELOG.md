# Changelog

All notable additions and modifications to existing repository files are recorded here with reasons.

## 2026-12-02
- **T0 (`23:01 IST`)**: Added `scripts/audit.py`, `DECISIONS.md`, `CHANGELOG.md`, and generated `audit/2026-12-02-baseline.txt` as the baseline archive audit snapshot.
- **T1 (`23:16 IST`)**:
  - Repaired 21 truncated `results.json` files (`limit=100` offset refetch from Jolpica): `1950/indianapolis-500` (30→35), `1951/indianapolis-500` (30→34), `1952/british-grand-prix` (30→32), `1952/indianapolis-500` (30→33), `1953/german-grand-prix` (30→36), `1953/indianapolis-500` (30→47), `1953/italian-grand-prix` (30→31), `1954/british-grand-prix` (30→34), `1954/indianapolis-500` (30→55), `1955/argentine-grand-prix` (30→35), `1955/indianapolis-500` (30→35), `1956/indianapolis-500` (30→34), `1957/indianapolis-500` (30→33), `1958/indianapolis-500` (30→33), `1959/indianapolis-500` (30→33), `1960/indianapolis-500` (30→33), `1961/british-grand-prix` (30→32), `1961/french-grand-prix` (30→31), `1961/german-grand-prix` (30→33), `1961/italian-grand-prix` (30→38), `1972/united-states-grand-prix` (30→31).
  - Fixed `seasons/1975/races/south-african-grand-prix/results.json` (27→26 rows; removed DNQ `wilson_fittipaldi` per Wikipedia & Jolpica).
  - Fixed `seasons/1977/races/german-grand-prix/results.json` (`MRData.total` 23→25 matching 25 Wikipedia race entries incl. Regazzoni and DSQ Hans Heyer).
  - Populated `seasons/2026/races/qatar-grand-prix/results.json` and `qualifying.json` from Wikipedia (`CC BY-SA 4.0`), added `seasons/2026/crosscheck.json`, updated `seasons/2026/calendar.md`, `seasons/2026/standings.md`, and R19–R22 `notes.md`.
  - Added `scripts/lib/http_client.py`, `scripts/repair_t1.py`, `.gitignore`, `data/known-exceptions.json`, `audit/gaps.json`, and `audit/2026-12-02-after-T1.txt`.

## 2026-12-03
- **T2 (`13:59 IST`)**:
  - Updated `scripts/lib/http_client.py` (thread-safe per-host locking + UTF-8 URL percent-encoding) and added `scripts/lib/wiki_race_parser.py`, `scripts/fetch_parse_t2.py`.
  - Generated `seasons/<year>/wikipedia_season.json` for all 77 seasons (`1950–2026`).
  - Populated missing `qualifying.json` (`631` races) and `sprint.json` (`24` races in `2021–2025`), plus `sprint_qualifying.json`, `grid.json`, `fastest_lap.json`, `penalties_and_status.json`, `wikipedia_supplement.json`, and `wikidata_race.json` across all `1,171` completed races.
  - Populated `audit/gaps.json` with read-only Jolpica pit-stop counts for all `311` missing 2011–2026 races, and generated `audit/2026-12-03-after-T2.txt`.
- **T3 (`14:05 IST`)**:
  - Added `regulations/points-systems.json` and `scripts/build_standings_t3.py`.
  - Generated `seasons/<year>/standings_by_round.json` for all 77 seasons (`1950–2026`).
  - Reconciled all final standings in `audit/standings-mismatches.json` (0 unexplained) and saved `audit/2026-12-03-after-T3.txt`.
- **T4 (`15:14 IST`)**:
  - Added `scripts/build_entities_t4.py` and `scripts/derive/on_this_day.py` (plus `scripts/derive/common.py`).
  - Generated JSON and Markdown profiles for all `821` drivers (`drivers/`), `205` constructors (`constructors/`), and `78` circuits (`circuits/`), appending/refreshing verified archive stats blocks on existing Markdown profiles.
  - Generated `on-this-day.json` (`301` calendar days) and `audit/2026-12-03-after-T4.txt`.
- **T5 (`15:18 IST`)**:
  - Added `scripts/derive/pole_to_win.py`, `grid_to_finish.py`, `teammate_duels.py`, `streaks.py`, `career_by_season.py`, `records.py`, `title_fight.py`, and `build_all.py`.
  - Generated all 7 deterministic tables in `derived/`, verified byte-identical rebuilds via SHA-256 comparison, and saved `audit/2026-12-03-after-T5.txt`.
- **T6 (`15:20 IST`)**:
  - Added `scripts/verify.py`, `docs/VERIFICATION.md`, `tests/test_wiki_parsers.py`, and frozen HTML fixtures in `fixtures/`.
  - Generated `audit/verify-2026-12-03.json`, `audit/open-issues.json`, and `audit/2026-12-03-after-T6.txt`.
- **T7 (`15:23 IST`)**:
  - Added `scripts/update-latest.mjs`, `docs/UPDATE.md`, and `tests/test_update_latest.mjs`.
  - Marked GitHub Actions references obsolete in `UPDATE_GUIDE.md`, `f1_archive_antigravity_prompt.md`, and `.github/workflows/update-current-season.yml`.
  - Generated `audit/update-2026-12-03.json` and `audit/2026-12-03-after-T7.txt`.
- **T8 (`15:26 IST`)**:
  - Added `scripts/build_housekeeping_t8.py` and generated `MANIFEST.json` (`9,617` JSON files) and script-computed `README.md`.
  - Saved `audit/2026-12-03-after-T8.txt` and `audit/final-report.md`.
- **Task C (`2026-12-03 20:25 IST`)**:
  - Updated `seasons/2014/races/abu-dhabi-grand-prix/grid.json` (`starting_grid` populated to 20 cars with `pit_lane_start_order` and all cross-check URLs) and `data/known-exceptions.json` for 2014 season, round 19.
  - Added `audit/changed-numbers.json` (`Task E`), appended Task C verification entry in `VERIFICATION_LOG.md`, refreshed `MANIFEST.json`, and saved `audit/2026-12-03-after-task-C.txt`.
- **Task D (`2026-12-03 20:49 IST`)**:
  - Exported and classified all `314` baseline external driver differences (`1950–2026`) into `audit/2026-12-03-external-driver-diffs-314.json`.
  - Fixed shared-drive pole/FL/podium double counting, `is_start` DNS/Withdrew classification, official pole attribution in `scripts/derive/common.py`, tied fastest laps in `1960 R5` (`belgian-grand-prix/fastest_lap.json`) and `1970 R9` (`austrian-grand-prix/fastest_lap.json`), and Formula One section parsing in `scripts/build_entities_t4.py`.
  - Rebuilt all `821` driver profiles, `derived/*.json`, and `on-this-day.json`; documented the remaining `20` explained external count differences in `data/known-exceptions.json` (`driver_count_exceptions`); updated `scripts/audit.py` and `scripts/verify.py` to enforce zero unexplained differences.
  - Updated `audit/changed-numbers.json` (`108` stat changes recorded for `Task E`), refreshed `MANIFEST.json` / `README.md`, and saved `audit/2026-12-03-after-task-D.txt`.
- **Task B (`2026-12-03 21:22 IST`)**:
  - Updated `scripts/lib/http_client.py` to track and halt any host immediately on HTTP `429` (`HostRateLimitedError`, `0` halted hosts during run) while keeping `>= 3.05s` per-host pacing.
  - Added `scripts/fetch_pitstops_b.py` and populated `seasons/<YYYY>/races/<slug>/pitstops.json` across `2011–2026` (`331/332` completed rounds: `300` two-source agreed `verified: true`, `31` two-source conflicted with both `PitStops` & `formula1_com_PitStops` saved, `1` `no_source` in `2021 R12` Belgium 1-lap Safety Car race, `1` upcoming `2026 R23` Abu Dhabi; repaired `13` truncated `2026` pit-stop files).
  - Generated `audit/2026-12-03-pitstop-coverage.json` and `.md`, and updated `audit/gaps.json` (`before_missing: 311`, `after_missing: 1` across `2011–2026` completed rounds).
  - Added `scripts/derive/pit_stops.py` and wired it into `scripts/derive/build_all.py`, building deterministic `derived/pit_stops.json` (`300` complete rounds, `11,653` stops, `32` omitted rounds).
  - Updated `scripts/build_housekeeping_t8.py` to report dynamic `2011–2026` pit-stop coverage in `README.md`, updated `audit/changed-numbers.json` (`d6a1e25b` commit reference + Task B history), refreshed `MANIFEST.json`, and saved `audit/2026-12-03-after-task-B.txt`.
- **Task E & Standing Loop (`2026-12-03 21:25 IST`)**:
  - Updated `audit/changed-numbers.json` with `duelin_kv_2018_2025_affected` mapping all `14` `2018–2025` era stat updates (`d6a1e25b`) and Task B/C/D commit hashes (`12038e54`, `d6a1e25b`, `95c77b47`).
  - Updated `scripts/update-latest.mjs` to invoke `scripts/build_entities_t4.py --recompute-all` and `scripts/build_housekeeping_t8.py` whenever new completed rounds are written.
  - Added `scripts/monthly_audit.py` for monthly random `1950–2025` season winner/podium/points/pole verification logging into `VERIFICATION_LOG.md`, updated `docs/UPDATE.md`, and prepended top standing-loop status line to `audit/final-report.md`.

## 2026-12-04
- **Task A Pipeline Readiness (`15:12 IST`)**:
  - Updated `scripts/update-latest.mjs` to map canonical `driverId` and `constructorId` slugs cleanly (avoiding split multi-word IDs such as `verstappen` vs `max_verstappen` or `red_bull`), write per-round `notes.md`, and invoke `scripts/fetch_parse_t2.py --seasons <season> --refresh-season-pages` plus `scripts/fetch_pitstops_b.py --seasons <season> --merge-existing` so future post-race runs populate `qualifying.json`, `grid.json`, `fastest_lap.json`, `penalties_and_status.json`, `pitstops.json`, `wikipedia_supplement.json`, and `wikidata_race.json` before standings, entities, derived tables, and housekeeping run.
  - Added `--seasons`, `--refresh-season-pages`, and `--rebuild-gaps` options to `scripts/fetch_parse_t2.py` so seasonal post-race runs preserve `audit/gaps.json` pit-stop telemetry.
  - Fixed `wikipedia_season.json` `rounds` dict lookup in `scripts/monthly_audit.py` (`1960` rounds 1–10, `2014` rounds 1–19, and `2024` rounds 1–24 checked with `0` discrepancies).
