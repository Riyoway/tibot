"""Reset categories use original wording and conservative, offline rules."""

import unittest

from tibot.reset_types import classify_reset_status, classify_reset_type


class ResetTypeTests(unittest.TestCase):
    def test_explicit_reset_types_and_common_formatting(self):
        cases = {
            "Global reset tomorrow around 4pm PST. We're so back": "global",
            "Automatic usage reset is rolling out.": "global",
            "GLOBAL\tRESET tomorrow": "global",
            "Banked\nreset is online": "banked",
            "Global-reset tomorrow": "global",
            "Ｇｌｏｂａｌ　ｒｅｓｅｔ tomorrow": "global",
            "Banked reset is online": "banked",
            "A banked rate-limit reset is available": "banked",
            "We’ll be adding one banked reset for everyone on Go, Plus, Pro, and Business.": "banked",
            "We have two things for you, a banked reset and fast mode at no extra charge.": "banked",
            "An extra reset deposited into the reset bank": "banked",
            "We are adding a reset to your bank.": "banked",
            "Global and banked resets tomorrow": "mixed",
            "Banked + global resets today": "mixed",
            "Full reset within the hour plus one additional banked reset": "mixed",
            "Full reset applied plus an extra reset deposited into the reset bank.": "mixed",
        }
        for original, expected in cases.items():
            with self.subTest(original=original):
                self.assertEqual(classify_reset_type(original), expected)

    def test_historical_banked_aside_does_not_turn_a_global_reset_into_a_mixed_grant(self):
        original = (
            "As we are still investigating, I have reset everyone’s Codex usage limits. "
            "This is a hard reset given some users had stacked up to three banked resets "
            "already that they can apply."
        )
        self.assertEqual(classify_reset_type(original), "global")
        self.assertEqual(
            classify_reset_type("Global reset today. The banked reset was used yesterday."),
            "global",
        )

    def test_generic_and_uncertain_posts_remain_unknown(self):
        cases = (
            "",
            "My dot just confirmed that the reset is done",
            "Tomorrow we reset again",
            "Everyone will get a reset.",
            "A global outage was fixed. We reset the rate limits.",
            "No global reset today.",
            "The banked reset is not available.",
            "We won't grant a banked reset.",
            "Will there be a global reset?",
            "Maybe a banked reset tomorrow.",
            "If a global reset happens, check your settings.",
            "The difference between a global reset and a banked reset.",
            "Global reset vs banked reset",
            "Is this a global reset, or a banked reset?",
            "Global reset or banked reset tomorrow.",
            "No global reset, or a banked reset.",
            "Yesterday, we announced a banked reset.",
            "The previous banked reset expired.",
            "Banked reset yesterday. Global reset last week.",
            "A banked reset would be nice.",
            "nonglobal reset and unbanked reset",
        )
        for original in cases:
            with self.subTest(original=original):
                self.assertEqual(classify_reset_type(original), "unknown")

    def test_negated_other_type_does_not_override_an_affirmative_clause(self):
        self.assertEqual(classify_reset_type("Not a global reset, but a banked reset."), "banked")
        self.assertEqual(classify_reset_type("Global reset today, no banked reset."), "global")

    def test_links_are_not_classification_evidence(self):
        for url in (
            "https://example.com/global-reset",
            "https://example.com/banked-reset",
            "www.example.com/global-reset",
            "example.com/banked-reset",
        ):
            with self.subTest(url=url):
                self.assertEqual(classify_reset_type("Reset details: " + url), "unknown")
        self.assertEqual(
            classify_reset_type("Banked reset is online https://example.com/global-reset"),
            "banked",
        )

    def test_an_applied_banked_reset_is_not_automatically_a_global_grant(self):
        for original in (
            "Your banked reset is a full reset applied to your account.",
            "Your banked reset is a full reset applied to your account and restores your limits.",
            "Your banked reset was added and is a full reset applied to your account.",
        ):
            with self.subTest(original=original):
                self.assertEqual(classify_reset_type(original), "banked")


class ResetStatusTests(unittest.TestCase):
    def test_actual_confirmation_has_completion_without_implying_a_global_type(self):
        original = "My dot just confirmed that the reset is done"
        self.assertEqual(classify_reset_type(original), "unknown")
        self.assertEqual(classify_reset_status(original), "completed")

    def test_explicit_completed_resets(self):
        cases = (
            "The reset is done.",
            "The global reset is complete.",
            "The banked reset has been completed.",
            "The reset has now been successfully applied.",
            "Both resets are finished.",
            "We have completed the global reset.",
            "We finished the reset.",
            "I applied a banked reset.",
            "I have reset everyone’s Codex usage limits.",
            "We've just reset all usage limits.",
            "Usage limits have been reset.",
            "Reset complete.",
            "Global reset done.",
            "Full reset applied plus an extra reset deposited into the reset bank.",
            "THE RESET\nIS DONE",
        )
        for original in cases:
            with self.subTest(original=original):
                self.assertEqual(classify_reset_status(original), "completed")

    def test_unconfirmed_or_planned_completion_stays_unknown(self):
        cases = (
            "",
            "The reset is not done.",
            "We haven't completed the global reset.",
            "I don't believe the reset is done.",
            "Is the reset done?",
            "The reset is done, right?",
            "I'll notify you when the reset is done.",
            "When the reset is done, we will post.",
            "If the reset is done, check your usage.",
            "The reset is done if everything went well.",
            "We hope the reset is done.",
            "Maybe the reset is done.",
            "Perhaps the reset is done.",
            "The reset will be done tomorrow.",
            "We will have completed the reset tomorrow.",
            "We could have completed the reset.",
            "The reset is almost done.",
            "We have almost completed the reset.",
            "We have partially completed the reset.",
            "An applied reset refreshes your usage.",
            "A completed reset would restore usage.",
            "We want a completed reset.",
            "Please confirm that the reset is done.",
            "Check that the reset has been completed.",
            "The reset is done tomorrow.",
            "Reset done tomorrow.",
            "Full reset applied?",
            "Banked reset is online.",
            "Global reset tomorrow around 4pm PST.",
            "The update is done. We will reset tomorrow.",
        )
        for original in cases:
            with self.subTest(original=original):
                self.assertEqual(classify_reset_status(original), "unknown")

    def test_confirmation_can_coexist_with_a_later_reset_announcement(self):
        for original in (
            "The reset is done. Tomorrow we reset again.",
            "The reset is done, and we'll reset again tomorrow.",
            "The reset is done and we will reset again tomorrow.",
            "We have completed the global reset, but another reset is planned tomorrow.",
        ):
            with self.subTest(original=original):
                self.assertEqual(classify_reset_status(original), "completed")

    def test_completion_in_links_does_not_count(self):
        for url in (
            "https://example.com/reset-is-done",
            "www.example.com/reset-is-complete",
            "example.com/completed-the-reset",
        ):
            with self.subTest(url=url):
                self.assertEqual(classify_reset_status("Reset details: " + url), "unknown")


if __name__ == "__main__":
    unittest.main()
