#!/usr/bin/env python3
"""Regression tests against frozen Wikipedia HTML fixtures per parser type.

Fails immediately if Wikipedia table shapes change or parser output regresses,
recording the fixture page rather than guessing.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES_DIR = REPO_ROOT / "fixtures"
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from lib.wiki_race_parser import parse_wikipedia_race_page


class TestWikiRaceParserFixtures(unittest.TestCase):
    def test_fixtures_present(self) -> None:
        manifest_path = FIXTURES_DIR / "fixtures.json"
        self.assertTrue(manifest_path.exists(), "fixtures/fixtures.json must exist")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(manifest["fixtures"]), 4)

        for fx in manifest["fixtures"]:
            html_path = FIXTURES_DIR / fx["file"]
            self.assertTrue(html_path.exists(), f"Missing fixture HTML: {fx['file']}")
            html = html_path.read_text(encoding="utf-8")
            parsed = parse_wikipedia_race_page(html, fx["source_url"], fx["retrieved_at"])

            self.assertEqual(parsed["grid_basis"], fx["expected"]["grid_basis"], fx["file"])
            self.assertGreaterEqual(len(parsed["race_results"]), fx["expected"]["min_race_rows"], fx["file"])
            self.assertGreaterEqual(len(parsed["qualifying"]), fx["expected"]["min_qualifying_rows"], fx["file"])
            if fx["expected"].get("expect_pre_qualifying"):
                self.assertGreater(len(parsed["pre_qualifying"]), 0, fx["file"])
            if fx["expected"].get("expect_sprint_results"):
                self.assertGreater(len(parsed["sprint_results"]), 0, fx["file"])
            if fx["expected"].get("expect_sprint_qualifying"):
                self.assertGreater(len(parsed["sprint_qualifying"]), 0, fx["file"])
            if fx["expected"].get("expect_shared_drives"):
                self.assertGreater(len(parsed["shared_drives_wiki"]), 0, fx["file"])


if __name__ == "__main__":
    unittest.main()
