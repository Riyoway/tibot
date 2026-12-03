"""Synthetic mechanism tests; independent historical fixtures remain unchanged."""

import unittest

from tibot.reset_mechanisms import is_explicitly_unrelated_reset
from tibot.reset_types import analyze_reset_post


class ResetMechanismTests(unittest.TestCase):
    def pairs(self, text, *, context_type=None):
        return [
            (s.reset_type, s.phase)
            for s in analyze_reset_post(text, context_type=context_type).signals
        ]

    def test_replenishment_binds_a_predicate_to_usage(self):
        for text in (
            "Usage has already been replenished for all Codex users.",
            "We have restored Codex usage allowances.",
            "We refilled the weekly allowance for paid users.",
            "Your Codex limits are back to 100%.",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.pairs(text), [("global", "completed")])

    def test_replenishment_retains_future_and_progress(self):
        cases = {
            "We will replenish usage limits tomorrow.": [("global", "announced")],
            "Usage will be restored tomorrow.": [("global", "announced")],
            "Usage is being restored now.": [("global", "in_progress")],
            "We are refilling Codex usage allowances.": [("global", "in_progress")],
            "Your Codex limits will be back to 100% tomorrow.": [("global", "announced")],
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(self.pairs(text), expected)

    def test_saved_grant_is_available_without_a_category_name(self):
        for text in (
            "We have added a reset to your bank.",
            "A reset credit has been stored in your balance for later use.",
            "Your saved reset is ready; use the button when you need it.",
            "We added one reset to your balance.",
            "We added one reset that you can save and use later.",
            "We added a reset that you can apply using the button.",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.pairs(text), [("banked", "available")])

    def test_saved_grants_keep_their_phase(self):
        for text, expected in (
            ("We will add one reset to your balance tomorrow.", "announced"),
            ("We are adding one reset to your balance now.", "in_progress"),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.pairs(text), [("banked", expected)])

    def test_composed_optional_entitlements_are_available_to_redeem(self):
        for text in (
            "An optional Codex quota-refill token has just been credited to every Plus "
            "account. You can activate it now; unused tokens expire on Sunday.",
            "Every Pro account now has a spare Codex allowance refill to activate whenever "
            "needed. Using it restores the week's spending balance; we have not applied "
            "it automatically.",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.pairs(text), [("banked", "available")])

    def test_elapsed_redemption_history_does_not_mask_new_replenishment(self):
        self.assertEqual(
            self.pairs(
                "For context, June's reset vouchers were redeemed months ago. "
                "We have just replenished eligible accounts' current Codex usage "
                "allowances automatically."
            ),
            [("global", "completed")],
        )

    def test_redemption_is_not_a_second_automatic_grant(self):
        for text in (
            "I redeemed a saved reset.",
            "I used a reset credit.",
            "I applied a saved reset to restore my usage limits.",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.pairs(text), [("banked", "completed")])
        self.assertEqual(
            self.pairs("I applied the reset.", context_type="banked"), [("banked", "completed")]
        )
        self.assertEqual(
            self.pairs("The reset is done.", context_type="banked"), [("banked", "available")]
        )

    def test_promised_redemption_effect_is_not_a_second_reset(self):
        self.assertEqual(
            self.pairs(
                "We added a saved reset. You can apply the reset in your account "
                "and it will restore your weekly usage."
            ),
            [("banked", "available")],
        )
        self.assertEqual(
            self.pairs("We added a saved reset. We will restore Codex usage tomorrow."),
            [("banked", "available"), ("global", "announced")],
        )
        self.assertEqual(
            self.pairs("I applied a saved reset. It restored the Codex usage allowance."),
            [("banked", "completed")],
        )
        self.assertEqual(
            self.pairs("We added a saved reset. It restores your Codex usage limits."),
            [("banked", "available")],
        )
        self.assertEqual(
            self.pairs("We added a saved reset. We have restored Codex usage allowances."),
            [("banked", "available"), ("global", "completed")],
        )

    def test_bare_personal_balance_is_not_a_provider_reset(self):
        for text in (
            "My usage is back to 100%.",
            "My Codex usage has been restored.",
            "My usage limits have been reset.",
            "Your Codex usage is back to 100% used.",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.pairs(text), [])

    def test_negative_question_conditional_and_historical_claims_abstain(self):
        for text in (
            "Usage has not been replenished.",
            "Has Codex usage been restored?",
            "I hope usage has been restored.",
            "Usage may be replenished.",
            "If usage has been restored, check your balance.",
            "Usage has been restored if all checks passed.",
            "Yesterday we restored Codex usage limits.",
            "We had restored Codex usage limits.",
            "A saved reset has not been added.",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.pairs(text), [])

    def test_reference_to_failed_redemption_supports_a_current_replacement(self):
        self.assertEqual(
            self.pairs(
                "A stored reset did not apply. "
                "Users who redeemed one during the outage are receiving a replacement."
            ),
            [("banked", "in_progress")],
        )
        self.assertEqual(self.pairs("Users who redeemed one are receiving a replacement."), [])
        separated = self.pairs(
            "A saved reset failed. A plugin is coming. Everyone is getting another one."
        )
        self.assertFalse(any(phase != "unknown" for _, phase in separated))

    def test_adjectivally_reset_usage_is_a_completed_replenishment(self):
        self.assertEqual(
            self.pairs("Enjoy your already reset Codex usage limits."),
            [("global", "completed")],
        )

    def test_unrelated_objects_do_not_generate_usage_signals(self):
        for text in (
            "The database maintenance reset is complete.",
            "The Codex server reset is done.",
            "Your password reset is complete.",
            "We have reset the device.",
            "The conversation reset is done.",
            "The reset of the database is complete.",
            "The database-reset is done.",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.pairs(text), [])
                self.assertTrue(is_explicitly_unrelated_reset(text))
        self.assertEqual(self.pairs("Reset the database. The reset is done."), [])

    def test_mixed_domain_post_keeps_only_the_usage_action(self):
        for text in (
            "The password reset is done. Codex usage has been replenished.",
            "The password reset is done and Codex usage has been replenished.",
        ):
            with self.subTest(text=text):
                self.assertFalse(is_explicitly_unrelated_reset(text))
                self.assertEqual(self.pairs(text), [("global", "completed")])

    def test_predicates_cannot_borrow_an_unrelated_usage_mention(self):
        for text in (
            "We restored the database and discussed Codex usage limits.",
            "Codex usage reporting has been restored.",
            "The database limits have been restored for Codex.",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.pairs(text), [])

    def test_partial_propagation_is_not_completed(self):
        for text in (
            "Usage has been replenished. This will take ten minutes to reach everyone.",
            "We have reset usage limits. It will take ten minutes to reach everyone.",
            "Usage has been restored for some accounts; others are still waiting.",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.pairs(text), [("global", "in_progress")])

    def test_independent_mechanisms_keep_independent_phases(self):
        self.assertEqual(
            self.pairs("Usage has been replenished. Another saved reset will be added tomorrow."),
            [("global", "completed"), ("banked", "announced")],
        )

    def test_scope_guard_preserves_generic_and_neutral_reset_reports(self):
        for text in (
            "The reset is done.",
            "We have not reset usage limits.",
            "Will there be a reset?",
            "Details: https://example.com/database-reset",
        ):
            with self.subTest(text=text):
                self.assertFalse(is_explicitly_unrelated_reset(text))
        self.assertEqual(self.pairs("The reset is done."), [("unknown", "completed")])

    def test_correction_retracts_replenishment_claim(self):
        self.assertEqual(
            self.pairs("Usage has been restored. Correction: usage is not restored yet."),
            [("global", "unknown")],
        )


if __name__ == "__main__":
    unittest.main()
