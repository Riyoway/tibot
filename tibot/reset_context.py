"""Resolve short updates only through explicit, observed same-author links."""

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
    context = (
        cast(ResetType, post.reset_context_type)
        if post.reset_context_id and post.reset_context_type in ("global", "banked", "unknown")
        else None
    )
    return analyze_reset_post(post.text, context_type=context)


def _asserted(analysis: ResetAnalysis) -> bool:
    return any(signal.phase != "unknown" for signal in analysis.signals)


def bind_reset_context(post: Post, observed: Mapping[str, Post]) -> Post:
    """Use at most two explicit edges; never infer a link from a nearby date.

    The source adapters validate each observed author's identity. A parent
    must also match that author and source here. Mixed/unspecified parents
    supply reset context without assigning their types to a bare confirmation.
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
        if context_type == "mixed" or (
            context_type == "banked"
            and any(signal.phase == "completed" for signal in analysis.signals)
        ):
            # A completed banked redemption does not establish a newly available
            # grant. A bare follow-up retains completion without that inference.
            context_type = "unknown"
        contextual = analyze_reset_post(current.text, context_type=context_type)
        direct = analyze_reset_post(current.text)
        # Do not attach a context link when it adds no classification evidence.
        contextual_pairs = {(signal.reset_type, signal.phase) for signal in contextual.signals}
        direct_pairs = {(signal.reset_type, signal.phase) for signal in direct.signals}
        if not _asserted(contextual) or contextual_pairs == direct_pairs:
            return current
        return replace(
            current,
            reset_context_id=parent.reset_context_id or parent.id,
            reset_context_type=context_type,
        )

    return resolve(post, CONTEXT_MAX_HOPS, frozenset())
