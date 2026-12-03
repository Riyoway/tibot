"""Resolve explicit context and apply Tibo's notification defaults."""

from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime
from typing import cast

from .models import Post
from .reset_types import ResetAnalysis, ResetType, analyze_reset_post

CONTEXT_MAX_AGE = 14 * 24 * 60 * 60
CONTEXT_MAX_POSTS = 512
CONTEXT_MAX_HOPS = 2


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


def bind_reset_context(post: Post, observed: Mapping[str, Post]) -> Post:
    """Use at most two explicit edges; never infer a link from a nearby date.

    The source adapters validate each observed author's identity. A parent
    must also match that author and source here. Mixed parents and completed
    Banked redemptions block a Global default for an ambiguous confirmation.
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

    return resolve(post, CONTEXT_MAX_HOPS, frozenset())
