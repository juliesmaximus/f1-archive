# Pole Formula Archive — Decisions Log

All autonomous technical and editorial decisions made where specifications left choices open.

## T0: Audit Baseline (2026-12-02 23:01 IST)
- **Audit script language**: Implemented `scripts/audit.py` in Python 3 (UTF-8 enforced via `encoding='utf-8'` and `sys.stdout.reconfigure(encoding='utf-8')`) to avoid Windows `cp1252` issues.
- **Standings check scope in T0**: `scripts/audit.py` checks `driver_standings.json`, `driver_standings.cache.json`, or `standings_by_round.json` when available, and sums both race `results.json` points and `sprint.json` points. Seasons with only `standings.md` (`59` seasons at baseline) are reported as `markdown_only` until `T3` produces `standings_by_round.json`.
- **Untracked baseline helper files**: Existing untracked `seasons/audit_archive_baseline.py` and `seasons/baseline-audit-output.json` present at session start were left untouched outside git commits.
- **Exception registry path**: `data/known-exceptions.json` and `audit/standings-mismatches.json` are read optionally by `scripts/audit.py`; left unpopulated in T0 so `audit/2026-12-02-baseline.txt` captures the raw unadjusted repository state.
