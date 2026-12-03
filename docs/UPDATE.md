# Pole Formula Post-Race Update Guide

This document describes the post-race update pipeline for the Pole Formula archive. GitHub Actions has been retired (billing is off); all updates run via plain scripts designed to operate either locally or on a Cloudflare Worker cron trigger.

## 1. Execution Order

Run the post-race pipeline via Node:

```bash
node scripts/update-latest.mjs
```

Steps executed in order:

1. **Detect New Completed Rounds**:
   - Reads the active season calendar (`seasons/<year>/calendar.json`) and checks which rounds have completed dates (`date <= today UTC`) without stored `results.json` rows.
   - Polls Wikipedia season page (`CC BY-SA 4.0`) and cross-checks Jolpica (`api.jolpi.ca`) / `formula1.com` (read-only) to confirm official classification availability.
2. **Fetch & Parse (Rate-Limited, Robots-Compliant)**:
   - Sends a descriptive `User-Agent`, honours `robots.txt`, and enforces at least 3 seconds between requests to the same host.
   - Parses race classification, qualifying (`grid_basis`), fastest lap, and sprint results (if applicable) from Wikipedia (`CC BY-SA 4.0`) into the round folder.
   - Cross-checks winner, podium, and points against `formula1.com` and Jolpica (read-only).
3. **Recompute Standings & Derived Tables**:
   - Runs `scripts/build_standings_t3.py` for the active season (updates `seasons/<year>/standings_by_round.json`).
   - Runs `scripts/derive/build_all.py` (rebuilds all JSON tables in `derived/`).
   - Runs `scripts/derive/on_this_day.py` (rebuilds `on-this-day.json`).
4. **Audit & Diff Check**:
   - Runs `scripts/audit.py` and writes a post-update diff report under `audit/update-<YYYY-MM-DD>.json`.
   - Exits **non-zero** if any mismatch, unverified podium conflict, or unexplained standings difference is detected.

## 2. Cloudflare Worker Cron Portability

`scripts/update-latest.mjs` uses only Node standard library modules (`node:fs/promises`, `node:path`, `node:child_process`) and global `fetch`, with all JSON reads and writes abstracted through a `Store` interface (`readJson`, `writeJson`, `exists`, `listRounds`).

To deploy on a Cloudflare Worker cron:
- Replace `LocalFileStore` with a `R2Store` or `D1Store` implementation of the same `Store` interface.
- Keep the per-host rate limiter (`>= 3000 ms` per host) and `User-Agent` header unchanged.
- In a Worker environment without Python subprocesses, run the TypeScript/JS audit/derive checks directly or trigger them in CI/local verification before publishing.

## 3. What Is Checked Before Publishing

- Stored race row count matches Wikipedia race classification count (or documented exception in `data/known-exceptions.json`).
- Exactly one winner (unless documented shared drive in `data/known-exceptions.json`).
- Podium (P1–P3) agrees between Wikipedia (`CC BY-SA 4.0`), Jolpica, and `formula1.com`.
- Summed race + sprint points match championship standings with zero unexplained mismatches.
- Fastest lap and qualifying `grid_basis` are present (`qualifying`, `practice`, or `other`).

## 4. Standing Loop & Posting System Handoff (`Task E`)

- **Post-Race Schedule (2026 & 2027 Calendars)**:
  - Run every **Monday** and **Wednesday** after a race weekend at **06:00 UTC or later**:
    1. `node scripts/update-latest.mjs` (fetches new completed rounds, updates standings, rebuilds career totals / `on-this-day.json`, derived tables, `MANIFEST.json`, and `README.md`).
    2. `python scripts/audit.py` and `python -m unittest discover -s tests -p "test_*.py" -v` and `node --test tests/test_update_latest.mjs`.
    3. If `audit.py` exits non-zero, do not publish a guess: log the mismatch in `audit/` and `data/known-exceptions.json`, commit only verified changes, and halt that round.
- **Monthly Random Historical Verification (`1950–2025`)**:
  - Run `python scripts/monthly_audit.py` (`--live` optional for live Jolpica cross-check) once per month; it selects a random season `1950–2025`, verifies winner, podium, points, and pole position across two sources, and appends the season and rounds covered to `VERIFICATION_LOG.md`.
- **Cloudflare KV Handoff (`audit/changed-numbers.json`)**:
  - Any task altering driver/season career statistics appends exact `{driver_id, driver_name, season, field, old_value, new_value, task, commit}` rows plus `duelin_kv_2018_2025_affected` (`duelin_2018`–`duelin_2025`: poles per driver, starts per driver, teammates per season) so the posting Worker owner knows whether any published post needs a correction.
- **Standing Loop Report Line**:
  - After every loop commit & push to `main`, prepend one status line at the top of `audit/final-report.md` with date, rounds updated, discrepancies found, and discrepancies resolved.
