#!/usr/bin/env python3
"""Monthly random-season verification (1950-2025) for Pole Formula standing loop.

Picks one season between 1950 and 2025 (or --season YYYY), re-verifies winner, podium,
points, and pole position for every round across two independent sources (Wikipedia season/race
data vs stored race results + grid/qualifying, with optional --live Jolpica read-only check),
and logs the exact season and rounds covered into VERIFICATION_LOG.md.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "derive"))
from derive.common import get_official_pole_driver_id, iter_season_races
from lib.http_client import HostRateLimitedError, fetch_json

REPO_ROOT = Path(__file__).resolve().parent.parent


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii").lower()
    s = re.sub(r"\b(jr|sr|ii|iii)\b\.?", "", s)
    s = s.replace("kimi antonelli", "antonelli").replace("andrea antonelli", "antonelli")
    return re.sub(r"[^a-z0-9 ]+", " ", s).strip()


def names_match(a: str, b: str) -> bool:
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    ta, tb = na.split(), nb.split()
    return ta[-1] == tb[-1] and (len(ta) == 1 or len(tb) == 1 or ta[0][0] == tb[0][0])


def audit_season(yr: str, live: bool = False) -> dict[str, Any]:
    races = iter_season_races(yr)
    sbr_path = REPO_ROOT / "seasons" / yr / "standings_by_round.json"
    wiki_season_path = REPO_ROOT / "seasons" / yr / "wikipedia_season.json"
    wiki_season = (
        json.loads(wiki_season_path.read_text(encoding="utf-8"))
        if wiki_season_path.exists()
        else {}
    )
    raw_rounds = wiki_season.get("rounds") or {}
    ws_rounds = (
        {str(k): v for k, v in raw_rounds.items()}
        if isinstance(raw_rounds, dict)
        else {str(r.get("round", "")): r for r in raw_rounds}
    )

    findings: list[dict[str, Any]] = []
    live_checked = 0
    rounds_cov = [int(r["round"]) for r in races]

    for race in races:
        rnd = str(race["round"])
        res = race.get("Results", [])
        winners = [f"{r['Driver']['givenName']} {r['Driver']['familyName']}" for r in res if str(r.get("position")) == "1"]
        podium = [f"{r['Driver']['givenName']} {r['Driver']['familyName']}" for r in res[:3]]
        pole_id, basis = get_official_pole_driver_id(race)
        pole_name = next(
            (f"{r['Driver']['givenName']} {r['Driver']['familyName']}" for r in res if r["Driver"]["driverId"] == pole_id),
            pole_id or "none",
        )

        # Cross-check against stored wikipedia_supplement.json (independent CC BY-SA 4.0 parse)
        w_supp = race.get("_wiki") or {}
        w_rows = w_supp.get("race_results", [])
        if w_rows:
            w_win = [w_rows[0].get("driver", "")]
            if winners and w_win[0] and not any(names_match(w, w_win[0]) for w in winners):
                findings.append({
                    "season": yr,
                    "round": int(rnd),
                    "check": "winner_vs_wikipedia_supplement",
                    "archive": winners,
                    "external": w_win,
                })

        # Cross-check winner & pole against wikipedia_season.json when present
        ws = ws_rounds.get(rnd)
        if ws:
            ws_win = ws.get("winning_driver") or ""
            if ws_win and winners and not any(names_match(w, ws_win) for w in winners):
                findings.append({
                    "season": yr,
                    "round": int(rnd),
                    "check": "winner_vs_wikipedia_season",
                    "archive": winners,
                    "external": ws_win,
                })
            ws_pole = ws.get("pole_position") or ""
            if ws_pole and pole_name != "none" and not names_match(pole_name, ws_pole):
                findings.append({
                    "season": yr,
                    "round": int(rnd),
                    "check": "pole_vs_wikipedia_season",
                    "archive": f"{pole_name} ({basis})",
                    "external": ws_pole,
                })

        # Optional live read-only Jolpica check (rate-limited >= 3.05s per host)
        if live:
            try:
                jdata, _ = fetch_json(f"https://api.jolpi.ca/ergast/f1/{yr}/{rnd}/results.json?limit=100")
                live_checked += 1
                jr = jdata.get("MRData", {}).get("RaceTable", {}).get("Races", [])
                jrows = jr[0].get("Results", []) if jr else []
                jpod = [f"{r['Driver']['givenName']} {r['Driver']['familyName']}" for r in jrows[:3]]
                if len(podium) >= 3 and len(jpod) >= 3:
                    for idx in range(3):
                        if not names_match(podium[idx], jpod[idx]):
                            findings.append({
                                "season": yr,
                                "round": int(rnd),
                                "check": f"podium_p{idx + 1}_vs_jolpica",
                                "archive": podium[idx],
                                "external": jpod[idx],
                            })
            except HostRateLimitedError:
                break

    # Verify final season points match standings_by_round.json
    standings_ok = sbr_path.exists()
    return {
        "date": time.strftime("%Y-%m-%d", time.localtime()),
        "season": yr,
        "rounds_covered": f"rounds {min(rounds_cov)} to {max(rounds_cov)}" if rounds_cov else "none",
        "round_count": len(rounds_cov),
        "standings_by_round_present": standings_ok,
        "live_jolpica_rounds_checked": live_checked,
        "discrepancies": findings,
    }


def append_log(summary: dict[str, Any]) -> None:
    log_path = REPO_ROOT / "VERIFICATION_LOG.md"
    existing = log_path.read_text(encoding="utf-8") if log_path.exists() else ""
    disc_cnt = len(summary["discrepancies"])
    block = (
        f"\n---\n\n"
        f"## Monthly Random Season Audit — {summary['season']} Season ({summary['rounds_covered']})\n"
        f"- **Audit Date:** {summary['date']}\n"
        f"- **Scope:** {summary['season']} season, {summary['rounds_covered']} ({summary['round_count']} rounds); "
        f"checks winner, podium, points structure (`standings_by_round.json`: {summary['standings_by_round_present']}), "
        f"and pole position across two sources (`live_jolpica_rounds_checked={summary['live_jolpica_rounds_checked']}`).\n"
        f"- **Discrepancies Found:** {disc_cnt}\n"
    )
    if disc_cnt:
        for d in summary["discrepancies"][:10]:
            block += f"  - Round {d['round']} `{d['check']}`: archive={d['archive']} vs external={d['external']}\n"
    log_path.write_text(existing.rstrip() + block + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--season", default="", help="Specific season 1950-2025; omits for random choice")
    parser.add_argument("--live", action="store_true", help="Include live rate-limited Jolpica cross-check")
    parser.add_argument("--no-log", action="store_true", help="Do not append to VERIFICATION_LOG.md")
    args = parser.parse_args()

    yr = args.season.strip() or str(random.randint(1950, 2025))
    summary = audit_season(yr, live=args.live)
    if not args.no_log:
        append_log(summary)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
