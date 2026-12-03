"""Resolve explicit context and apply Tibo's notification defaults."""

import re
from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime
from typing import cast

from .models import Post
from .reset_types import ResetAnalysis, ResetType, analyze_reset_post

CONTEXT_MAX_AGE = 14 * 24 * 60 * 60
CONTEXT_MAX_POSTS = 512
CONTEXT_MAX_HOPS = 2
_SHORT_COMPLETION_MAX_LENGTH = 280
_SEPARATE_FOLLOWUP = re.compile(
    r"\b(?:separately|unrelated|meanwhile|additionally)\b|"
    r"\b(?:by\s+the\s+way|in\s+other\s+news|on\s+(?:a\s+)?separate\s+note)\b|"
    r"\b(?:different|separate|next|second|other)\s+"
    r"(?:(?:global|automatic|banked|stored|saved|full|hard|usage|rate|limit)\s+){0,3}"
    r"resets?\b|\b(?:we(?:'ve|\s+have)?\s+)?also\b",
    re.I,
)
_ADDITIONAL_GLOBAL_FOLLOWUP = re.compile(
    r"\b(?:another|additional|new)\s+"
    r"(?:(?:global|automatic|full|hard|usage|rate|limit)\s+){0,3}resets?\b|"
    r"\breset\s+(?:again|once\s+more)\b",
    re.I,
)


def post_analysis(post: Post) -> ResetAnalysis:
    """Prefer explicit types; default Tibo's untyped completion reports to Global.

    The text-only classifier keeps evidence separate from this author-specific
    policy. Ambiguous parents and possible same-post Banked references block
    the default. A separate future Banked grant does not retype a completion.
    """
    context = (
        cast(ResetType, post.reset_context_type)
        if post.reset_context_id and post.reset_context_type in ("global", "banked", "unknown")
        else None
    )
    if post.reset_context_id and post.reset_context_type == "unspecified":
        context = "unknown"
    analysis = analyze_reset_post(post.text, context_type=context)
    if (
        post.username.casefold() != "thsottiaux"
        or context == "banked"
        or (post.reset_context_id and post.reset_context_type == "unknown")
    ):
        return analysis
    unique = {}
    for index, signal in enumerate(analysis.signals):
        banked_context = any(
            other.reset_type == "banked"
            and (position < index or other.phase != "announced" or other.rule != "new_event_plan")
            for position, other in enumerate(analysis.signals)
        )
        if signal.reset_type == "unknown" and signal.phase == "completed" and not banked_context:
            signal = replace(signal, reset_type="global", rule="tibo_completion_default")
        key = (signal.reset_type, signal.phase)
        if key not in unique or unique[key].rule == "tibo_completion_default":
            unique[key] = signal
    return ResetAnalysis(tuple(unique.values()))


def _asserted(analysis: ResetAnalysis) -> bool:
    return any(signal.phase != "unknown" for signal in analysis.signals)


def _bind_followup_context(post: Post, observed: Mapping[str, Post]) -> Post:
    """Use one direct explanation of a short completion, never its phase.

    Only the top-level post can use this reverse edge. Parents are resolved
    independently, so a cached, reverse-enriched ancestor cannot extend the
    forward traversal budget. Mixed explanations and redemptions retain an
    unknown mechanism instead of enabling the author's completion default.
    An observed revision with the same canonical key can identify the reply's
    target; the current revision still supplies its own completion statement.
    """
    if (
        post.reset_context_type in ("global", "banked", "unknown")
        or len(post.text) > _SHORT_COMPLETION_MAX_LENGTH
        or len(observed) > CONTEXT_MAX_POSTS
    ):
        return post
    completion = analyze_reset_post(post.text, context_type="unknown")
    if not completion.signals or any(
        signal.reset_type != "unknown" or signal.phase != "completed"
        for signal in completion.signals
    ):
        return post
    original_time = datetime.fromisoformat(post.created_at.replace("Z", "+00:00"))
    if not original_time.tzinfo:
        return post
    original_refs = {post.reply_to_id, post.quoted_post_id}
    explanations: list[tuple[datetime, str, ResetType]] = []
    for reply in observed.values():
        target = post if reply.reply_to_id == post.id else observed.get(reply.reply_to_id)
        if (
            target is None
            or target.id != reply.reply_to_id
            or target.key != post.key
            or target.username.casefold() != post.username.casefold()
            or target.source != post.source
            or reply.key == post.key
            or reply.id in original_refs
            or reply.id in (target.reply_to_id, target.quoted_post_id)
            or reply.quoted_post_id not in ("", target.id, post.id)
            or reply.username.casefold() != post.username.casefold()
            or reply.source != post.source
            or _SEPARATE_FOLLOWUP.search(reply.text)
        ):
            continue
        try:
            reply_time = datetime.fromisoformat(reply.created_at.replace("Z", "+00:00"))
            target_time = datetime.fromisoformat(target.created_at.replace("Z", "+00:00"))
        except ValueError:
            continue
        if (
            not reply_time.tzinfo
            or not target_time.tzinfo
            or not 0 <= (original_time - target_time).total_seconds() <= CONTEXT_MAX_AGE
            or not 0 <= (reply_time - original_time).total_seconds() <= CONTEXT_MAX_AGE
            or (reply_time - target_time).total_seconds() > CONTEXT_MAX_AGE
        ):
            continue
        # Do not let the author's default, an inherited context, or a future
        # action supply independent evidence about the original completion.
        analysis = analyze_reset_post(reply.text)
        if not analysis.signals or any(
            signal.reset_type == "unknown" or signal.phase not in ("completed", "available")
            for signal in analysis.signals
        ):
            continue
        kind = analysis.reset_type
        if kind == "global" and _ADDITIONAL_GLOBAL_FOLLOWUP.search(reply.text):
            continue
        if kind == "mixed" or any(
            signal.reset_type == "banked" and signal.phase == "completed"
            for signal in analysis.signals
        ):
            kind = "unknown"
        explanations.append((reply_time, reply.id, kind))
    if not explanations:
        return post
    explanations.sort()
    kinds = {kind for _, _, kind in explanations}
    kind = next(iter(kinds)) if len(kinds) == 1 else "unknown"
    # A single observed reply is the entry point to the explanation thread;
    # conflicting replies deliberately leave the mechanism unresolved.
    return replace(post, reset_context_id=explanations[0][1], reset_context_type=kind)


def bind_reset_context(post: Post, observed: Mapping[str, Post]) -> Post:
    """Use bounded explicit relationships, never a link inferred from a date.

    The source adapters validate each observed author's identity. A parent
    must also match that author and source here. Mixed parents and completed
    Banked redemptions block a Global default for an ambiguous confirmation.
    At most two earlier edges establish parent context. A short unresolved
    completion can instead use one observed direct explanatory self-reply.
    """

    original_time = datetime.fromisoformat(post.created_at.replace("Z", "+00:00"))

    def resolve(current: Post, hops: int, visited: frozenset[str]) -> Post:
        current = replace(current, reset_context_id="", reset_context_type="")
        if not hops or current.id in visited:
            return current
        refs = {ref for ref in (current.reply_to_id, current.quoted_post_id) if ref}
        if len(refs) != 1:
            return current
        parent = observed.get(next(iter(refs)))
        if (
            parent is None
            or parent.id == current.id
            or parent.id in visited
            or parent.username.casefold() != current.username.casefold()
            or parent.source != current.source
        ):
            return current
        child_time = datetime.fromisoformat(current.created_at.replace("Z", "+00:00"))
        parent_time = datetime.fromisoformat(parent.created_at.replace("Z", "+00:00"))
        if not child_time.tzinfo or not parent_time.tzinfo:
            return current
        if not 0 <= (child_time - parent_time).total_seconds() <= CONTEXT_MAX_AGE:
            return current
        if (
            not original_time.tzinfo
            or (original_time - parent_time).total_seconds() > CONTEXT_MAX_AGE
        ):
            return current
        parent = resolve(parent, hops - 1, visited | {current.id})
        analysis = post_analysis(parent)
        if not _asserted(analysis):
            return current
        context_type = analysis.reset_type
        stored_context_type = context_type
        if context_type == "unknown" and parent.reset_context_type != "unknown":
            stored_context_type = "unspecified"
        known_signals = [signal for signal in analysis.signals if signal.reset_type != "unknown"]
        if known_signals and all(
            signal.rule == "tibo_completion_default" for signal in known_signals
        ):
            # The author policy is a fallback, not independent mechanism
            # evidence that could override a later explicit explanation.
            stored_context_type = "unspecified"
        if context_type == "mixed" or (
            context_type == "banked"
            and any(signal.phase == "completed" for signal in analysis.signals)
        ):
            # A completed banked redemption does not establish a newly available
            # grant. A bare follow-up retains completion without that inference.
            stored_context_type = "unknown"
        linked = replace(
            current,
            reset_context_id=parent.reset_context_id or parent.id,
            reset_context_type=stored_context_type,
        )
        contextual = post_analysis(linked)
        direct = post_analysis(current)
        # Context also matters when it prevents the author-specific default.
        contextual_pairs = {
            (signal.reset_type, signal.phase, signal.rule == "tibo_completion_default")
            for signal in contextual.signals
        }
        direct_pairs = {
            (signal.reset_type, signal.phase, signal.rule == "tibo_completion_default")
            for signal in direct.signals
        }
        preserves_ambiguity = stored_context_type == "unknown" and any(
            signal.reset_type == "unknown"
            and signal.phase != "unknown"
            and signal.rule != "new_event_plan"
            for signal in contextual.signals
        )
        if not _asserted(contextual) or (
            contextual_pairs == direct_pairs and not preserves_ambiguity
        ):
            return current
        return linked

    return _bind_followup_context(resolve(post, CONTEXT_MAX_HOPS, frozenset()), observed)
