"""Source-attributed historical regressions, distinct from synthetic edge cases."""

import json
import unittest
from pathlib import Path

from tibot.reset_types import analyze_reset_post

FIXTURE = Path(__file__).parent / "fixtures/reset_history.json"


class HistoricalResetTests(unittest.TestCase):
    def test_primary_excerpts(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        for row in data["posts"]:
            with self.subTest(post=row["id"], url=row["url"]):
                analysis = analyze_reset_post(row["text"])
                self.assertEqual(analysis.reset_type, row["expected_type"])
                events = sorted(
                    {
                        (signal.reset_type, signal.phase)
                        for signal in analysis.signals
                        if signal.phase != "unknown"
                    }
                )
                self.assertEqual(events, sorted(tuple(pair) for pair in row["expected_events"]))

    def test_verified_same_author_quote_context(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        posts = {row["id"]: row for row in data["posts"]}
        for case in data["linked_cases"]:
            with self.subTest(post=case["child_id"]):
                parent = analyze_reset_post(posts[case["quoted_post_id"]]["text"])
                child = analyze_reset_post(
                    posts[case["child_id"]]["text"], context_type=parent.reset_type
                )
                self.assertEqual(child.reset_type, case["expected_type"])
                self.assertEqual(child.phase, case["expected_phase"])
