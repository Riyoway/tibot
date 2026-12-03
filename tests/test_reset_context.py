"""Explicit context survives restart without turning nearby chatter into alerts."""

import json
import tempfile
import unittest
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path

from tibot.models import Batch, Post, Translation
from tibot.reset_context import (
    CONTEXT_MAX_AGE,
    CONTEXT_MAX_POSTS,
    bind_reset_context,
    post_analysis,
)
from tibot.reset_types import analyze_reset_post
from tibot.routes import Routes
from tibot.state import State, matches_post

START = datetime(2026, 12, 2, tzinfo=UTC).timestamp()


def post(id, offset, text, **kwargs):
    return Post(id, text, datetime.fromtimestamp(START + offset, UTC).isoformat(), **kwargs)


class ResetContextTests(unittest.TestCase):
    def test_tibo_completion_default_does_not_rewrite_text_evidence(self):
        body = "My dot just confirmed that the reset is done"
        self.assertEqual(analyze_reset_post(body).reset_type, "unknown")
        for username in ("thsottiaux", "THSOTTIAUX"):
            with self.subTest(username=username):
                analysis = post_analysis(post("100", 0, body, username=username))
                self.assertEqual(analysis.reset_type, "global")
                self.assertEqual(analysis.phase, "completed")
                self.assertEqual(analysis.signals[0].rule, "tibo_completion_default")
        other = post_analysis(post("100", 0, body, username="someone_else"))
        self.assertEqual(other.reset_type, "unknown")
        self.assertEqual(other.phase, "completed")

    def test_completion_default_requires_an_asserted_reset_completion(self):
        for body in (
            "Done.",
            "The migration is done.",
            "Is the reset done?",
            "The reset is not done.",
            "Maybe the reset is done.",
            "The reset will be done tomorrow.",
            "The reset is propagating.",
            "The reset is almost done.",
            "The reset is done. Correction: it is not done yet.",
        ):
            with self.subTest(body=body):
                self.assertEqual(post_analysis(post("100", 0, body)).reset_type, "unknown")
        self.assertFalse(matches_post(post("100", 0, "Done."), ("reset",)))

    def test_explicit_banked_and_same_post_references_block_global_default(self):
        for body in (
            "The banked reset is done.",
            "Reset is done. Banked.",
            "Banked reset. Done.",
            "Banked reset tomorrow. The reset is done.",
            "The reset is done. A banked reset.",
        ):
            with self.subTest(body=body):
                analysis = post_analysis(post("100", 0, body))
                self.assertEqual(analysis.reset_type, "banked")
                self.assertFalse(any(signal.reset_type == "global" for signal in analysis.signals))

    def test_separate_future_banked_grant_does_not_retype_generic_completion(self):
        analysis = post_analysis(
            post("100", 0, "The reset is done. Another banked reset tomorrow.")
        )
        self.assertEqual(
            {(signal.reset_type, signal.phase) for signal in analysis.signals},
            {("global", "completed"), ("banked", "announced")},
        )
        untyped_plan = post_analysis(post("100", 0, "The reset is done. Another reset tomorrow."))
        self.assertEqual(
            {(signal.reset_type, signal.phase) for signal in untyped_plan.signals},
            {("global", "completed"), ("unknown", "announced")},
        )

    def test_default_and_explicit_completion_do_not_duplicate_an_event(self):
        for body in (
            "The reset is done. The global reset is complete.",
            "The global reset is complete. The reset is done.",
        ):
            with self.subTest(body=body):
                signals = post_analysis(post("100", 0, body)).signals
                self.assertEqual(len(signals), 1)
                self.assertEqual(signals[0].reset_type, "global")
                self.assertEqual(signals[0].phase, "completed")
                self.assertNotEqual(signals[0].rule, "tibo_completion_default")

    def test_verified_banked_context_overrides_tibo_default(self):
        parent = post("100", 0, "Loading a banked reset.")
        for body in ("Done.", "The reset is done."):
            with self.subTest(body=body):
                child = post("200", 60, body, reply_to_id="100")
                linked = bind_reset_context(child, {"100": parent})
                self.assertEqual(linked.reset_context_id, "100")
                self.assertEqual(post_analysis(linked).reset_type, "banked")

    def test_untyped_reset_parent_allows_tibo_completion_default(self):
        parent = post("100", 0, "Reset tomorrow.")
        child = post("200", 60, "Done.", reply_to_id="100")
        linked = bind_reset_context(child, {"100": parent})
        self.assertEqual(linked.reset_context_type, "unspecified")
        self.assertEqual(post_analysis(linked).reset_type, "global")
        self.assertEqual(post_analysis(linked).phase, "completed")
        self.assertTrue(matches_post(linked, ("reset",)))

    def test_ambiguous_context_blocks_default_even_with_explicit_reset_word(self):
        for body in ("Global and banked resets tomorrow.", "I applied a banked reset."):
            with self.subTest(parent=body):
                parent = post("100", 0, body)
                child = post("200", 60, "The reset is done.", reply_to_id="100")
                linked = bind_reset_context(child, {"100": parent})
                self.assertEqual(linked.reset_context_id, "100")
                self.assertEqual(linked.reset_context_type, "unknown")
                self.assertEqual(post_analysis(linked).reset_type, "unknown")
                final = post("300", 120, "Done.", quoted_post_id="200")
                chained = bind_reset_context(final, {p.id: p for p in (parent, child)})
                self.assertEqual(chained.reset_context_type, "unknown")
                self.assertEqual(post_analysis(chained).reset_type, "unknown")

    def test_ambiguous_context_survives_an_untyped_timing_or_rollout_update(self):
        for root_body in ("Global and banked resets tomorrow.", "I applied a banked reset."):
            for middle_body, expected in (
                ("Reset tomorrow.", "unknown"),
                ("The reset is propagating.", "unknown"),
                ("Global reset tomorrow.", "global"),
                ("Another reset tomorrow.", "global"),
            ):
                with self.subTest(root=root_body, middle=middle_body):
                    root = post("100", 0, root_body)
                    middle = post("200", 60, middle_body, reply_to_id="100")
                    child = post("300", 120, "Done.", quoted_post_id="200")
                    linked = bind_reset_context(child, {p.id: p for p in (root, middle)})
                    self.assertEqual(post_analysis(linked).reset_type, expected)
                    self.assertEqual(post_analysis(linked).phase, "completed")

    def test_legacy_json_is_hashable_and_keeps_defaults(self):
        old = '{"id":"100","text":"Reset done","created_at":"2026-12-02T00:00:00Z"}'
        value = Post(**json.loads(old))
        self.assertEqual(value.reply_to_id, "")
        self.assertEqual(value.reset_context_id, "")
        self.assertEqual({value: 1}[value], 1)

    def test_direct_quote_inherits_type_but_uses_child_phase(self):
        parent = post("100", 0, "Global reset by EOD.")
        child = post("200", 60, "All propagated.", quoted_post_id="100")
        linked = bind_reset_context(child, {parent.id: parent})
        self.assertEqual(linked.reset_context_id, "100")
        self.assertEqual(linked.reset_context_type, "global")
        self.assertEqual(post_analysis(linked).phase, "completed")
        banked = replace(parent, text="Loading a banked reset.")
        linked = bind_reset_context(child, {parent.id: banked})
        self.assertEqual(post_analysis(linked).reset_type, "banked")
        self.assertEqual(post_analysis(linked).phase, "available")

    def test_two_explicit_links_can_resolve_a_timing_reply(self):
        root = post("100", 0, "Global reset tomorrow.")
        timing = post("200", 60, "Lands by midnight PST.", reply_to_id="100")
        done = post("300", 120, "It is done.", quoted_post_id="200")
        linked = bind_reset_context(done, {p.id: p for p in (root, timing)})
        self.assertEqual(linked.reset_context_id, "100")
        self.assertEqual(post_analysis(linked).reset_type, "global")
        self.assertEqual(post_analysis(linked).phase, "completed")

    def test_missing_unrelated_ambiguous_and_wrong_author_parents_do_not_match(self):
        parent = post("100", 0, "Global reset tomorrow.")
        child = post("200", 60, "Done.", reply_to_id="100")
        cases = (
            (child, {}),
            (replace(child, reply_to_id=""), {"100": parent}),
            (child, {"100": replace(parent, text="A new plugin is coming tomorrow.")}),
            (child, {"100": replace(parent, username="someone_else")}),
            (child, {"100": replace(parent, source="tracker")}),
            (replace(child, quoted_post_id="99"), {"100": parent}),
            (child, {"100": replace(parent, text="Maybe a global reset tomorrow.")}),
            (
                child,
                {"100": replace(parent, created_at=child.created_at.replace("00:01", "00:02"))},
            ),
        )
        for value, observed in cases:
            with self.subTest(value=value, observed=observed):
                linked = bind_reset_context(value, observed)
                self.assertEqual(linked.reset_context_id, "")
                self.assertFalse(matches_post(linked, ("reset",)))

    def test_mixed_parent_does_not_confirm_both_types(self):
        parent = post("100", 0, "Global and banked resets tomorrow.")
        child = post("200", 60, "Done.", reply_to_id="100")
        linked = bind_reset_context(child, {"100": parent})
        self.assertEqual(linked.reset_context_type, "unknown")
        self.assertEqual(post_analysis(linked).reset_type, "unknown")
        self.assertEqual(post_analysis(linked).phase, "completed")

    def test_completed_banked_redemption_does_not_become_a_new_available_grant(self):
        parent = post("100", 0, "I applied a banked reset.")
        child = post("200", 60, "Done.", reply_to_id="100")
        linked = bind_reset_context(child, {"100": parent})
        self.assertEqual(linked.reset_context_type, "unknown")
        self.assertEqual(post_analysis(linked).reset_type, "unknown")
        self.assertEqual(post_analysis(linked).phase, "completed")

    def test_direct_child_type_wins_and_custom_keywords_stay_literal(self):
        parent = post("100", 0, "Global reset tomorrow.")
        child = post("200", 60, "The banked reset is online.", reply_to_id="100")
        linked = bind_reset_context(child, {"100": parent})
        self.assertEqual(post_analysis(linked).reset_type, "banked")
        done = bind_reset_context(replace(child, text="Done."), {"100": parent})
        self.assertTrue(matches_post(done, ("RESET",)))
        self.assertFalse(matches_post(done, ("billing",)))

    def test_expired_context_and_third_hop_are_rejected(self):
        parent = post("100", -CONTEXT_MAX_AGE, "Global reset tomorrow.")
        child = post("200", 60, "Done.", reply_to_id="100")
        self.assertEqual(bind_reset_context(child, {"100": parent}).reset_context_id, "")
        chain = [post("100", 0, "Global reset tomorrow.")]
        for index in range(1, 4):
            chain.append(
                post(
                    str((index + 1) * 100), index * 60, "By midnight PST.", reply_to_id=chain[-1].id
                )
            )
        self.assertEqual(
            bind_reset_context(chain[-1], {p.id: p for p in chain}).reset_context_id, ""
        )

    def test_entire_two_hop_chain_must_be_recent_enough_for_samples(self):
        day = 24 * 60 * 60
        root = post("100", -26 * day, "Global reset tomorrow.")
        timing = post("200", -13 * day, "By midnight PST.", reply_to_id="100")
        done = post("300", 0, "Done.", quoted_post_id="200")
        self.assertEqual(
            bind_reset_context(done, {p.id: p for p in (root, timing)}).reset_context_id, ""
        )


class PersistedResetContextTests(unittest.TestCase):
    def test_late_parent_refreshes_pending_context_and_preserves_translation(self):
        cases = (
            (State, "Global reset by EOD.", "global"),
            (Routes, "Global reset by EOD.", "global"),
            (State, "Loading a banked reset.", "banked"),
            (Routes, "Loading a banked reset.", "banked"),
        )
        for state_type, parent_text, expected_type in cases:
            with (
                self.subTest(state_type=state_type, parent=parent_text),
                tempfile.TemporaryDirectory() as directory,
            ):
                state = state_type(Path(directory))
                if isinstance(state, Routes):
                    state.enable("10", "guild", "20", now=START)

                def ingest(posts, now):
                    batch = Batch(posts)
                    if isinstance(state, Routes):
                        return state.ingest_routes("source", batch, ("reset",), now=now)
                    return state.ingest("source", "10", batch, ("reset",), now=now)

                ingest([], START)
                child = post("200", 10, "The reset is done.", reply_to_id="100")
                parent = post("100", -10, parent_text)
                self.assertEqual(ingest([child], START + 20), 1)
                self.assertEqual(
                    post_analysis(state.pending("10", now=START + 20)[0]["post"]).reset_type,
                    "global",
                )
                cached_translation = json.dumps(asdict(Translation("完了", "mymemory")))
                with state.db:
                    state.db.execute(
                        "UPDATE deliveries SET translation_json=? WHERE post_key='200'",
                        (cached_translation,),
                    )
                self.assertEqual(ingest([parent, child], START + 30), 0)
                pending = state.pending("10", now=START + 30)[0]
                self.assertEqual(pending["post"].reset_context_id, "100")
                self.assertEqual(post_analysis(pending["post"]).reset_type, expected_type)
                self.assertEqual(pending["translation"].text, "完了")
                state.sent("10", "200", "999", now=START + 31)
                self.assertEqual(ingest([child], START + CONTEXT_MAX_AGE + 60), 0)
                row = state.db.execute(
                    "SELECT post_json FROM deliveries WHERE post_key='200'"
                ).fetchone()
                self.assertEqual(json.loads(row["post_json"])["reset_context_id"], "100")
                state.close()

    def test_context_is_seeded_at_baseline_and_survives_restart_without_replay(self):
        for state_type in (State, Routes):
            with self.subTest(state_type=state_type), tempfile.TemporaryDirectory() as directory:
                state = state_type(Path(directory))
                if isinstance(state, Routes):
                    state.enable("10", "guild", "20", now=START)

                def ingest(batch, now):
                    if isinstance(state, Routes):
                        return state.ingest_routes("source", batch, ("reset",), now=now)
                    return state.ingest("source", "10", batch, ("reset",), now=now)

                parent = post("100", -10, "Global reset by EOD.")
                self.assertEqual(ingest(Batch([parent], "100"), START), 0)
                state.close()
                state = state_type(Path(directory))
                child = post("200", 10, "All propagated.", reply_to_id="100")
                self.assertEqual(ingest(Batch([child], "200"), START + 30), 1)
                pending = state.pending("10", now=START + 30)
                self.assertEqual(pending[0]["post"].reset_context_id, "100")
                state.sent("10", "200", "999", now=START + 31)
                self.assertEqual(ingest(Batch([child], "200"), START + 60), 0)
                self.assertEqual(state.source("source")["baseline_at"], START)
                state.close()

    def test_cache_is_bounded_and_source_scoped(self):
        with tempfile.TemporaryDirectory() as directory:
            state = State(Path(directory))
            posts = [post(str(i + 1), i, "A feature update") for i in range(CONTEXT_MAX_POSTS + 10)]
            state.ingest("one", "10", Batch(posts), ("reset",), now=START)
            count = state.db.execute("SELECT count(*) FROM observed_posts").fetchone()[0]
            self.assertEqual(count, CONTEXT_MAX_POSTS)
            parent = post("9999", 0, "Global reset tomorrow.")
            state.ingest("one", "10", Batch([parent]), ("reset",), now=START + 1)
            child = post("10000", 60, "Done.", reply_to_id=parent.id)
            state.ingest("two", "10", Batch([]), ("reset",), now=START)
            self.assertEqual(
                state.ingest("two", "10", Batch([child]), ("reset",), now=START + 70), 0
            )
            state.ingest("one", "10", Batch([]), ("reset",), now=START + CONTEXT_MAX_AGE + 1000)
            count = state.db.execute(
                "SELECT count(*) FROM observed_posts WHERE source_key='one'"
            ).fetchone()[0]
            self.assertEqual(count, 0)
            state.close()

    def test_cached_context_cannot_be_supplied_without_observed_parent(self):
        child = post("200", 60, "Done.", reset_context_id="100", reset_context_type="global")
        with tempfile.TemporaryDirectory() as directory:
            state = State(Path(directory))
            state.ingest("source", "10", Batch([]), ("reset",), now=START)
            self.assertEqual(
                state.ingest("source", "10", Batch([child]), ("reset",), now=START + 70), 0
            )
            cached = state.db.execute("SELECT post_json FROM observed_posts").fetchone()[0]
            self.assertEqual(json.loads(cached)["reset_context_id"], "")
            self.assertEqual(asdict(bind_reset_context(child, {}))["reset_context_type"], "")
            state.close()
