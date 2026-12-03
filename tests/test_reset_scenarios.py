"""Independently authored meaning cases, separate from historical regression data."""

import json
import unittest
from pathlib import Path

from tibot.models import Post
from tibot.reset_context import bind_reset_context, post_analysis
from tibot.state import matches_post

FIXTURES = Path(__file__).parent / "fixtures"


class ResetScenarioTests(unittest.TestCase):
    def test_meaning_and_notification_decisions(self):
        self.check_scenarios("reset_semantic_challenge.json")

    def test_independent_final_contrasts(self):
        self.check_scenarios("reset_semantic_contrasts.json")

    def check_scenarios(self, filename):
        data = json.loads((FIXTURES / filename).read_text(encoding="utf-8"))
        for case in data["cases"]:
            with self.subTest(case=case["id"], category=case["category"]):
                observed = {}
                relation = case.get("context")
                references = {}
                if relation:
                    references[
                        "reply_to_id" if relation["relation"] == "reply" else "quoted_post_id"
                    ] = "100"
                    if relation["parent_observed"]:
                        observed["100"] = Post(
                            "100",
                            relation["parent_text"],
                            "2026-12-03T00:00:00Z",
                            username=relation["parent_author"],
                        )
                original = Post(
                    "200",
                    case["text"],
                    "2026-12-03T00:01:00Z",
                    username=data["default_author"],
                    **references,
                )
                linked = bind_reset_context(original, observed)
                analysis = post_analysis(linked)
                actual = {
                    "known_event_pairs": sorted(
                        {
                            (signal.reset_type, signal.phase)
                            for signal in analysis.signals
                            if signal.phase != "unknown"
                        }
                    ),
                    "aggregate_type": analysis.reset_type,
                    "notification_eligible": matches_post(linked, (data["default_keyword"],)),
                }
                expected = {
                    **case["expected"],
                    "known_event_pairs": sorted(
                        tuple(pair) for pair in case["expected"]["known_event_pairs"]
                    ),
                }
                self.assertEqual(actual, expected, case["text"] + "\n" + case["rationale"])
