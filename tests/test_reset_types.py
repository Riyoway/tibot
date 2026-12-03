"""Reset categories use original wording and conservative, offline rules."""

import unittest
from dataclasses import FrozenInstanceError

from tibot.reset_types import (
    ResetAnalysis,
    ResetSignal,
    analyze_reset_post,
    classify_reset_status,
    classify_reset_type,
)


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

    def test_automatic_usage_action_supplies_type_without_the_global_adjective(self):
        # The mechanism is an applied usage reset; an unrelated outage adjective
        # contributes nothing. An eligible subset need not include every account.
        for original in (
            "We reset the rate limits.",
            "A global outage was fixed. We reset the rate limits.",
            "I have reset Codex usage limits.",
            "We have reset usage limits for some affected users.",
        ):
            with self.subTest(original=original):
                self.assertEqual(classify_reset_type(original), "global")
                self.assertEqual(classify_reset_status(original), "completed")
        self.assertEqual(
            classify_reset_type("A global outage was fixed. Reset tomorrow."), "unknown"
        )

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


class ResetAnalysisTests(unittest.TestCase):
    """Synthetic behavioral cases; historical evaluation has separate provenance."""

    def assert_signals(self, text, expected, *, context_type=None):
        analysis = analyze_reset_post(text, context_type=context_type)
        self.assertEqual(
            [(signal.reset_type, signal.phase) for signal in analysis.signals], expected
        )
        for signal in analysis.signals:
            self.assertTrue(signal.evidence)
            self.assertTrue(signal.rule)
        return analysis

    def test_actions_keep_their_own_phases(self):
        for text in (
            "The global reset is done. One banked reset will be added tomorrow.",
            "The global reset is done and a banked reset will be added tomorrow.",
            "The global reset is done, but one banked reset will be added tomorrow.",
        ):
            with self.subTest(text=text):
                result = self.assert_signals(
                    text, [("global", "completed"), ("banked", "announced")]
                )
                self.assertEqual(result.reset_type, "mixed")
                self.assertEqual(result.phase, "unknown")
                self.assertEqual(classify_reset_status(text), "completed")
        self.assert_signals(
            "A banked reset is now available. Global reset tomorrow.",
            [("banked", "available"), ("global", "announced")],
        )

    def test_coordinated_types_share_only_their_own_local_phase(self):
        result = self.assert_signals(
            "Global and banked resets tomorrow.",
            [("global", "announced"), ("banked", "announced")],
        )
        self.assertEqual(result.reset_type, "mixed")
        self.assertEqual(result.phase, "announced")

    def test_typo_and_active_rollout_are_not_reported_as_completed(self):
        cases = {
            "We will be reseting rate limits in a bit.": [("global", "announced")],
            "We are reseting rate limits now.": [("global", "in_progress")],
            "We are resetting everyone's Codex usage limits now.": [("global", "in_progress")],
            "Reset button pressed, you should see it in a bit.": [("unknown", "in_progress")],
            "We are loading a banked reset into paid accounts.": [("banked", "in_progress")],
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assert_signals(text, expected)
                self.assertEqual(classify_reset_status(text), "unknown")

    def test_banked_grant_readiness_is_not_an_applied_usage_reset(self):
        for text in (
            "The banked reset has landed.",
            "One banked reset is now available.",
            "We have added a banked reset to your account.",
            "An extra reset was deposited into the reset bank.",
        ):
            with self.subTest(text=text):
                self.assert_signals(text, [("banked", "available")])
                self.assertEqual(classify_reset_status(text), "unknown")

    def test_eligibility_and_past_causes_do_not_hide_current_actions(self):
        self.assert_signals(
            "A banked reset is available to users who used Codex last week.",
            [("banked", "available")],
        )
        self.assert_signals(
            "We had a billing problem so we are granting one banked reset.",
            [("banked", "in_progress")],
        )
        self.assert_signals(
            "Some users won't receive the feature yet, we have added a banked reset.",
            [("banked", "available")],
        )
        self.assert_signals(
            "What I wanted to say yesterday is that we reached a milestone "
            "and to celebrate we have now reset usage for paid users.",
            [("global", "completed")],
        )

    def test_prior_banked_balance_is_not_a_new_grant(self):
        self.assert_signals(
            "I have reset everyone's Codex usage limits. This is a hard reset "
            "given some users had stacked up to three banked resets already.",
            [("global", "completed")],
        )

    def test_partial_completion_and_pending_propagation_remain_in_progress(self):
        for text in (
            "The global reset is complete for some accounts; the rest are still being reset.",
            "We have reset usage limits. This should propagate over the next ten minutes.",
            "We have partially completed the global reset.",
        ):
            with self.subTest(text=text):
                self.assert_signals(text, [("global", "in_progress")])
                self.assertEqual(classify_reset_status(text), "unknown")

    def test_subset_eligibility_is_distinct_from_partial_rollout(self):
        self.assert_signals(
            "We have reset usage limits for some affected users.",
            [("global", "completed")],
        )
        self.assert_signals(
            "The global reset is complete for all eligible accounts.",
            [("global", "completed")],
        )
        self.assert_signals(
            "Global reset tomorrow. This should propagate within ten minutes.",
            [("global", "announced")],
        )

    def test_corrections_retract_only_the_named_action(self):
        self.assert_signals(
            "The reset is done. Correction: it is not done yet.",
            [("unknown", "unknown")],
        )
        self.assert_signals(
            "Global reset done. Banked reset completed. Correction: the banked reset is not done.",
            [("global", "completed"), ("banked", "unknown")],
        )
        self.assert_signals(
            "Global reset tomorrow. Correction: the global reset is cancelled.",
            [("global", "unknown")],
        )
        self.assert_signals(
            "Banked reset is available. Correction: the banked reset is not available yet.",
            [("banked", "unknown")],
        )

    def test_unrelated_incident_and_adjectives_never_supply_completion(self):
        for text in (
            "The incident is complete. A global reset will happen tomorrow.",
            "We finished the deployment and announced a global reset tomorrow.",
        ):
            with self.subTest(text=text):
                self.assertEqual(classify_reset_status(text), "unknown")
        self.assert_signals("An applied reset refreshes your usage.", [])
        self.assert_signals("We want a completed reset.", [])
        self.assert_signals(
            "Global reset done. Update: the deployment is not done yet.",
            [("global", "completed")],
        )

    def test_requests_uncertainty_and_comparisons_supply_no_event(self):
        for text in (
            "I think the reset is done.",
            "It seems the reset is done.",
            "The reset is probably done.",
            "I hope we have reset usage limits.",
            "If the global reset is done, tell me.",
            "The reset is done if every check passed.",
            "Please confirm that the global reset is complete.",
            "Banked resets are different from global resets.",
            "What is the difference between global and banked resets?",
            "I wish we had a global reset.",
            "Maybe a banked reset is available.",
            "@Someone I demand a banked reset.",
            "Can you confirm that the reset is done",
            "I wanted the reset done.",
            "I hope that after all the testing and deployment work "
            "we have done the global reset is complete.",
            "You forgot the part where I reset usage twice in the middle.",
            "The day we reach perfection it will be resets from there onwards.",
            "We will either improve the product or ship a full reset each day.",
        ):
            with self.subTest(text=text):
                self.assert_signals(text, [])

    def test_conditional_display_instruction_does_not_qualify_the_reset(self):
        self.assert_signals(
            "The reset is done, if the display is stale then refresh it.",
            [("unknown", "completed")],
        )
        self.assert_signals("Once again, the reset is done.", [("unknown", "completed")])

    def test_known_parent_type_is_inherited_without_inheriting_parent_phase(self):
        self.assert_signals("Done.", [], context_type=None)
        self.assert_signals("Done.", [("global", "completed")], context_type="global")
        self.assert_signals("Done.", [("banked", "available")], context_type="banked")
        self.assert_signals(
            "Global reset tomorrow.", [("global", "announced")], context_type="banked"
        )
        self.assert_signals(
            "Banked reset is online.", [("banked", "available")], context_type="global"
        )

    def test_ambiguous_parent_does_not_invent_a_type(self):
        for context_type in ("unknown", "mixed"):
            with self.subTest(context_type=context_type):
                self.assert_signals(
                    "It is done.", [("unknown", "completed")], context_type=context_type
                )

    def test_bounded_context_followups(self):
        for text in (
            "All propagated.",
            "It is all propagated.",
            "And it's done.",
            "Landed in all accounts.",
            "Confirmed landed across all accounts.",
        ):
            with self.subTest(text=text):
                self.assert_signals(text, [])
                self.assert_signals(text, [("global", "completed")], context_type="global")
                self.assert_signals(text, [("banked", "available")], context_type="banked")
        for text in (
            "Lands by midnight PST.",
            "By midnight PST.",
            "Landing tomorrow before 10am PST.",
        ):
            with self.subTest(text=text):
                self.assert_signals(text, [])
                self.assert_signals(text, [("global", "announced")], context_type="global")
        self.assert_signals(
            "Pressed the button. Propagation may take a while.",
            [("global", "in_progress")],
            context_type="global",
        )

    def test_activation_with_pending_delivery_is_in_progress(self):
        self.assert_signals(
            "The banked reset has been activated and should land in accounts sometime soon.",
            [("banked", "in_progress")],
        )

    def test_a_new_event_does_not_inherit_the_previous_events_type(self):
        for text in (
            "Another reset tomorrow.",
            "A different reset tomorrow.",
            "More resets tomorrow.",
        ):
            with self.subTest(text=text):
                self.assert_signals(text, [("unknown", "announced")], context_type="global")
        self.assert_signals(
            "The reset is done. Tomorrow, we reset again.",
            [("global", "completed"), ("unknown", "announced")],
            context_type="global",
        )
        self.assert_signals(
            "Took longer to propagate, but all done. Tomorrow, we reset again.",
            [("global", "completed"), ("unknown", "announced")],
            context_type="global",
        )
        self.assert_signals(
            "Took longer to propagate, but all done. Tomorrow, we reset again.",
            [("unknown", "announced")],
        )

    def test_context_does_not_turn_other_completed_work_into_a_reset(self):
        for text in (
            "The incident is done.",
            "Done with the migration.",
            "Tomorrow we fix the database.",
            "Maybe it is done.",
            "Done?",
            "It is done if all checks passed.",
            "By midnight we should have more information.",
        ):
            with self.subTest(text=text):
                self.assert_signals(text, [], context_type="global")

    def test_local_anaphora_requires_an_immediately_adjacent_reset_referent(self):
        self.assert_signals("A reset for you. All propagated.", [("unknown", "completed")])
        self.assert_signals("Do you want a reset? It's done.", [("unknown", "completed")])
        self.assert_signals(
            "A banked reset for affected users. Lands by end of day.",
            [("banked", "announced")],
        )
        self.assert_signals("A reset for you. Database work is ongoing. Done.", [])
        self.assert_signals("I wish for a reset. Done.", [])

    def test_late_type_modifier_and_repeated_emphasis_do_not_add_grants(self):
        self.assert_signals(
            "Tomorrow there will be resets... banked...",
            [("banked", "announced")],
        )
        self.assert_signals(
            "The banked reset has landed. The banked reset has landed!",
            [("banked", "available")],
        )

    def test_result_is_frozen_hashable_and_aggregates_only_known_phases(self):
        known = ResetSignal("global", "completed", "reset is done", "explicit_completion")
        unknown = ResetSignal("banked", "unknown", "banked reset", "type_only")
        result = ResetAnalysis((known, unknown))
        self.assertEqual(result.reset_type, "mixed")
        self.assertEqual(result.phase, "completed")
        self.assertEqual(ResetAnalysis(()).phase, "unknown")
        self.assertEqual(len({result, result}), 1)
        with self.assertRaises(FrozenInstanceError):
            known.phase = "available"
        with self.assertRaises(FrozenInstanceError):
            result.signals = ()


if __name__ == "__main__":
    unittest.main()
