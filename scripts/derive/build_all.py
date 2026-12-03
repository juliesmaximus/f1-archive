#!/usr/bin/env python3
"""Rebuild every derived table in derived/ deterministically in one command."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

DERIVE_DIR = Path(__file__).resolve().parent


def main() -> int:
    scripts = [
        ("pole_to_win.py", []),
        ("grid_to_finish.py", []),
        ("teammate_duels.py", []),
        ("streaks.py", []),
        ("career_by_season.py", []),
        ("records.py", []),
        ("pit_stops.py", []),
        ("title_fight.py", ["--season", "2026"]),
    ]
    for name, extra in scripts:
        cmd = [sys.executable, str(DERIVE_DIR / name)] + extra
        res = subprocess.run(cmd, check=False)
        if res.returncode != 0:
            return res.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
