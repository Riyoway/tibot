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
from tibot.routes import Routes
from tibot.state import State, matches_post

START = datetime(2026, 12, 2, tzinfo=UTC).timestamp()


def post(id, offset, text, **kwargs):
    return Post(id, text, datetime.fromtimestamp(START + offset, UTC).isoformat(), **kwargs)


class ResetContextTests(unittest.TestCase):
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
        for state_type in (State, Routes):
            with self.subTest(state_type=state_type), tempfile.TemporaryDirectory() as directory:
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
                parent = post("100", -10, "Global reset by EOD.")
                self.assertEqual(ingest([child], START + 20), 1)
                cached_translation = json.dumps(asdict(Translation("完了", "mymemory")))
                with state.db:
                    state.db.execute(
                        "UPDATE deliveries SET translation_json=? WHERE post_key='200'",
                        (cached_translation,),
                    )
                self.assertEqual(ingest([parent, child], START + 30), 0)
                pending = state.pending("10", now=START + 30)[0]
                self.assertEqual(pending["post"].reset_context_id, "100")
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
