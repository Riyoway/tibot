"""Conservative, offline interpretation of the reset actions in a post.

Phases describe what the text reports, not an independently verified account
change. Separate actions keep their own phase: a completed usage reset does not
make a banked grant planned for tomorrow complete. Unknown wording stays unknown.
"""

import re
import unicodedata
from dataclasses import dataclass, replace
from typing import Literal

from .reset_mechanisms import (
    MechanismCandidate,
    assertion_text,
    candidate_assertion_text,
    is_explicitly_unrelated_reset,
    is_personal_usage_statement,
    is_stored_redemption_effect,
    mechanism_candidates,
    stored_reset_reference,
)

ResetType = Literal["global", "banked", "mixed", "unknown"]
ResetSignalType = Literal["global", "banked", "unknown"]
ResetPhase = Literal["announced", "in_progress", "completed", "available", "unknown"]
ResetStatus = Literal["completed", "unknown"]


@dataclass(frozen=True)
class ResetSignal:
    """One locally supported action; evidence is a normalized action excerpt."""

    reset_type: ResetSignalType
    phase: ResetPhase
    evidence: str
    rule: str


@dataclass(frozen=True)
class ResetAnalysis:
    signals: tuple[ResetSignal, ...]

    @property
    def reset_type(self) -> ResetType:
        types = {signal.reset_type for signal in self.signals} - {"unknown"}
        if types == {"global", "banked"}:
            return "mixed"
        return next(iter(types), "unknown")

    @property
    def phase(self) -> ResetPhase:
        """Return a shared known phase, never merge different actions' phases."""
        phases = {signal.phase for signal in self.signals} - {"unknown"}
        return next(iter(phases)) if len(phases) == 1 else "unknown"


_URL = re.compile(r"(?:\bhttps?://|\bwww\.|\b(?:[a-z0-9-]+\.)+[a-z]{2,}/)\S+", re.I)
_SENTENCES = re.compile(r"(?<=[.!?;])\s+|\n\s*\n")
_RESET_WORD = re.compile(r"\breset(?:s|t?ing)?\b")
_RESET_NOUN = r"(?:(?:rate\s+limit|usage)\s+)?resets?"
_JOIN = r"(?:and|plus|\+|&)"
_GLOBAL = re.compile(rf"\b(?:global|automatic)\s+(?:{_JOIN}\s+banked\s+)?{_RESET_NOUN}\b")
_BANKED = re.compile(rf"\bbanked\s+(?:{_JOIN}\s+(?:global|automatic)\s+)?{_RESET_NOUN}\b")
_FULL = re.compile(r"\b(?:full|hard)\s+reset\b")
_USAGE_NOUN = re.compile(r"\b(?:usage|quota|rate\s+limit)\s+resets?\b")
_BANK = re.compile(r"\b(?:reset\s+bank|reset\s+(?:in|into|to)\s+(?:your|the)\s+bank)\b")
_USAGE = r"(?:(?:everyone's|all\s+users'?|all|your|the)\s+)?(?:codex\s+)?(?:usage(?:\s+limits)?|rate\s+limits?|limits)"
_USAGE_ACTION = re.compile(
    rf"\breset(?:t?ing)?\s+{_USAGE}\b"
    r"|\b(?:codex\s+)?(?:usage(?:\s+limits)?|rate\s+limits?)\s+"
    r"(?:(?:will|have|has|are|were|been|be|being|now|just|fully|again)\s+){1,5}reset\b"
)
_SELF_USAGE = re.compile(r"\breset(?:t?ing)?\s+(?:my|our\s+own|your\s+own)\b")
_GRANT = re.compile(
    r"\b(?:add(?:ing|ed)?|credit(?:ing|ed)?|deposit(?:ing|ed)?|load(?:ing|ed)?|grant(?:ing|ed)?|sav(?:ing|ed)|getting|giving)\b"
)
_CLAUSES = re.compile(r",|\bbut\b|\b(?:given|whereas)\b")
_CONJUNCTION = re.compile(r"\s+(?:and|plus|[+&])\s+")
_NEW_ACTION = re.compile(
    r"^(?:(?:we|i|team)(?:\b|'ll|'re|'ve)|"
    r"(?:(?:an?|the|one|another|extra|additional)\s+){0,3}"
    r"(?:(?:global|automatic|banked|full|hard)\s+)?(?:usage\s+)?reset\b|"
    r"(?:global|banked)\s+(?:today|tomorrow|later|next|by|is|will)\b)"
)
_CHOICE = re.compile(
    r"\b(?:global|automatic|banked)\b.+\bor\b.+\b(?:global|automatic|banked)\b|"
    r"\beither\b.+\bor\b"
)
_COMPARISON = re.compile(
    r"\b(?:vs|versus|difference|different\s+from|compared?\s+(?:to|with)|"
    r"definition|explained|rather\s+than|instead\s+of)\b|\bresets?\s+means?\b"
)
_UNCERTAIN = re.compile(
    r"\b(?:maybe|perhaps|might|could|would|hopefully|wish|wishes|hope|hoping|"
    r"imagine|suppose|guess|wonder|want|wants|demand|request|probably|possibly|seems?|appears?)\b|"
    r"\b(?:i|we)\s+(?:think|believe|expect)\b|\b(?:i|we)'d\s+(?:like|love)\b"
)
_CONDITIONAL = re.compile(
    r"\b(?:if|unless|when|whenever|until|whether|assuming)\b|\bonce\b(?!\s+again\b)|"
    r"\bthe\s+day\s+(?:we|i|you|they)\s+(?!will\b|shall\b)"
)
_REQUEST = re.compile(
    r"(?:^|\b(?:please|can\s+you|could\s+you|would\s+you)\s+)(?:confirm|check|verify)\b"
)
_PAST_DESIRE = re.compile(
    r"\bwanted\s+(?:(?:an?|the|another|global|banked|full|hard|usage|rate|limit)\s+){0,5}$"
)
_NEGATED = re.compile(
    r"\b(?:(?:no|without)(?!\s+(?:(?:extra|additional)\s+)?(?:charge|cost|fee)\b)|"
    r"not(?!\s+(?:only|just)\b)|never|neither|nor|cannot|nobody|none)\b|\b[a-z]+n't\b"
)
_PAST_PERIOD = (
    r"(?:week|month|year|time|night|monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
)
_PAST_START = re.compile(rf"^\s*(?:yesterday|previously|earlier|last\s+{_PAST_PERIOD})\b")
_HISTORY_BEFORE = re.compile(
    r"\b(?:previous|expired|used|redeemed|spent|consumed|stacked)\b(?:\s+\w+){0,7}\s*$"
)
_HISTORY_AFTER = re.compile(
    r"^\s+(?:(?:credits?|vouchers?|passes|tokens?|as|is|are|was|were|has|have|been|already)\s+){0,4}"
    rf"(?:used|redeemed|spent|consumed|expired|stacked|yesterday|last\s+{_PAST_PERIOD})\b"
)
_RETROSPECTIVE = re.compile(
    rf"\b(?:remember|recall|forgot|forget)\b.*\b(?:when|where|time|part)\b|\blast\s+{_PAST_PERIOD}\b|\brecap\b"
)
_ELAPSED_HISTORY = re.compile(
    r"\b(?:(?:\d+|a|an|one|two|three|several|many)\s+)?(?:days?|weeks?|months?|years?)\s+ago\b"
)
_PROPOSAL = re.compile(r"\b(?:proposal|no\s+commitment|uncommitted)\b")
_NEW_EVENT = re.compile(
    r"\b(?:another|new|second|additional|different|separate|next|other|more|fresh)\s+"
    r"(?:(?:global|banked|usage|saved|stored|redeemable)\s+)?resets?\b|\breset\s+(?:again|once\s+more)\b"
)
_FUTURE_BEFORE = re.compile(
    r"\b(?:will|going\s+to|plan(?:ning)?\s+to|scheduled\s+to|promis(?:e|ed))\b(?:\s+\w+){0,9}\s*$"
    r"|'ll\b(?:\s+\w+){0,9}\s*$"
    r"|\b(?:today|tomorrow|tonight)\s+(?:we|i|the\s+team)\s*$"
)
_FUTURE_AFTER = re.compile(
    r"^\s+(?:(?:is|are|was|were|has|have|been|now|fully|again|a|the|extra|additional)\s+){0,4}"
    r"(?:will\b|planned\b|scheduled\b|coming\b|incoming\b|landing\b|tomorrow\b|today\b|later\b|soon\b|"
    r"within\b|in\s+(?:(?:the\s+)?next\b|a\s+bit\b|\d)|by\b|next\s+(?:week|month)\b)"
)
_FUTURE_SUFFIX = re.compile(
    r"^\s+(?:tomorrow|later|soon|next\s+(?:week|month)|in\s+(?:the\s+)?next)\b"
)
_FINISH = r"(?:done|complete|completed|finished|applied|propagated)"
_COMPLETED_AFTER = re.compile(
    rf"^\s+(?:(?:is|are|was|were|has|have|been|now|just|already|successfully|fully|all)\s+){{0,6}}{_FINISH}\b"
)
_COMPLETED_BEFORE = re.compile(
    r"(?:^|\b(?:we|i|they)(?:'ve|\s+have)?\s+)"
    r"(?:(?:now|just|successfully|fully|almost|nearly|partially)\s+){0,3}"
    r"(?:completed|finished|applied)\s+"
    r"(?:(?:the|a|our|your|global|automatic|banked|full|hard|usage|rate|limit)\s+){0,5}$"
)
_PERFECT_USAGE = re.compile(
    rf"\b(?:(?:we|i)'ve|have|has)\s+(?:(?:now|just|already|successfully)\s+){{0,3}}reset\s+{_USAGE}\b"
    rf"|\b(?:we|i|team)\s+reset\s+{_USAGE}\b"
    r"|\b(?:usage(?:\s+limits)?|rate\s+limits?)\s+(?:have|has)\s+(?:now\s+|just\s+)?been\s+reset\b"
)
_AVAILABLE_AFTER = re.compile(
    r"^\s+(?:(?:is|are|was|were|has|have|been|now|just|already)\s+){0,4}"
    r"(?:available|online|live|ready|landed|added|credited|deposited|loaded|granted|saved)\b"
)
_AVAILABLE_BEFORE = re.compile(
    r"\b(?:added|credited|deposited|loaded|granted|saved)\s+"
    r"(?:(?:an?|the|one|another|extra|additional|banked)\s+){0,5}$"
)
_DELIVERED_AFTER = re.compile(
    r"^\s+(?:(?:has|have|now|already|fully)\s+){0,3}reached\s+"
    r"(?:all|every|each)\s+(?:(?:eligible|paid)\s+)?(?:accounts?|users?)\b"
)
_PROGRESS = re.compile(
    r"\breset(?:t?ing)\b|\bbeing\s+reset\b|\b(?:rolling\s+out|propagating)\b|"
    r"\b(?:reset\s+)?button\s+(?:(?:has|been|was|just)\s+){0,3}pressed\b|"
    r"\b(?:pressed|pushed)\s+(?:the\s+)?(?:reset\s+)?button\b"
)
_ACTIVATED_PENDING = re.compile(
    r"^\s+(?:(?:is|was|has|have|been|now|just)\s+){0,4}(?:activated|triggered)\b"
    r".*\b(?:should|will)\s+(?:land|appear|show\s+up)\b"
)
_PARTIAL = re.compile(
    r"\b(?:almost|nearly|partially)\b|\bnot\s+(?:yet\s+)?all\b|"
    r"\b(?:the\s+)?rest\s+(?:are|is)\s+still\b"
)
_CANCELLED = re.compile(r"\b(?:cancelled|canceled|postponed|called\s+off)\b")
_PROPAGATION_PENDING = re.compile(
    r"\b(?:still\s+(?:being\s+)?(?:reset|propagating)|"
    r"(?:should|will|may)\s+(?:take\s+\w+\s+to\s+)?propagate|"
    r"propagat(?:e|ion|ing)\s+(?:may\s+take|in\s+(?:the\s+)?next|will\s+take)|"
    r"(?:will|may|should)\s+take\s+(?:\w+\s+){1,4}(?:seconds?|minutes?|mins?|hours?)\s+"
    r"(?:to|before)\s+(?:\w+\s+){0,3}(?:reach|propagate|appear|show))\b"
)
_CORRECTION = re.compile(r"\b(?:correction|actually|update|sorry)\b")
_CORRECTED_NEGATIVE = re.compile(
    rf"\b(?:not|no\s+longer|isn't|wasn't|aren't)\s+(?:yet\s+)?(?:{_FINISH}|available|online|ready|landed|replenished|restored|refilled)\b"
)
_REMAINING = re.compile(
    r"^(?:the\s+rest|others|other\s+(?:users|accounts))\s+"
    r"(?:are|is)\s+(?:still\s+)?(?:being\s+(?:reset|replenished|restored|refilled)|waiting|pending)\b"
)
_TYPE_CONTINUATION = re.compile(r"^(global|automatic|banked)[.!;\s]*$")
_CONTEXT_COMPLETE = re.compile(
    rf"^(?:(?:and|now|yes|ok|confirmed)\W+)?(?:(?:it\s+is|it's|this\s+is|all)\s+)?"
    rf"(?:(?:now|all|fully)\s+)?(?:{_FINISH}|landed)\b"
    r"|^landed\s+(?:in|on|for)\s+all\s+accounts\b"
)
_CONTEXT_PLAN = re.compile(
    r"^(?:it\s+)?(?:lands?|landing|arrives?)\s+(?:tomorrow|today|by|in|within)\b"
)
_CONTEXT_TIME_ONLY = re.compile(
    r"^(?:by\s+(?:midnight|eod|end\s+of\s+day|\d{1,2}(?::\d{2})?\s*(?:am|pm)?)"
    r"(?:\s+(?:pst|pdt|pt|utc|gmt|time|today|tomorrow)){0,3}|"
    r"(?:in|within)\s+(?:(?:the|next)\s+){0,2}(?:an?\s+|\d+\s+)?(?:hours?|minutes?))"
    r"[.!;]*$"
)
_CONTEXT_REMAINDER = re.compile(
    r"^\s*(?:[.!;]|$|now\b|(?:for|to|in|on|across)\s+(?:all\s+(?:users|accounts)|everyone)\b)"
)
_CONTEXT_REDEEMABLE = re.compile(
    r"^(?:it|this|that)\s+is\s+(?:now\s+)?(?:available|ready)\s+to\s+(?:redeem|use|apply)[.!;]*$"
)


def _normalize(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    normalized = _URL.sub(" ", normalized)
    normalized = normalized.translate(
        str.maketrans({"’": "'", "‘": "'", "*": "", **dict.fromkeys("-‐‑‒–—−", " ")})
    )
    return re.sub(r"[^\S\n]+", " ", normalized).strip()


def _actions(sentence: str) -> list[str]:
    """Split separate reset clauses, retaining shared 'global and banked resets'."""
    actions = []
    clauses = _CLAUSES.split(sentence)
    if len(clauses) > 1 and re.fullmatch(
        r"\s*(?:tomorrow|today|tonight|later|soon)\s*", clauses[0]
    ):
        clauses = [clauses[0].strip() + " " + clauses[1].strip(), *clauses[2:]]
    for clause in clauses:
        start = 0
        for join in _CONJUNCTION.finditer(clause):
            left, right = clause[start : join.start()], clause[join.end() :]
            if (_RESET_WORD.search(left) or mechanism_candidates(assertion_text(left))) and (
                _NEW_ACTION.match(right) or mechanism_candidates(assertion_text(right))
            ):
                actions.append(clause[start : join.start()].strip())
                start = join.end()
        actions.append(clause[start:].strip())
    return actions


def _types(action: str) -> tuple[ResetSignalType, ...]:
    global_type = bool(_GLOBAL.search(action))
    banked = bool(
        _BANKED.search(action)
        or (_BANK.search(action) and _GRANT.search(action))
        or stored_reset_reference(action)
    )
    # A banked reset can be described as a full reset. That is still one action.
    automatic = not banked and bool(
        _FULL.search(action)
        or _USAGE_NOUN.search(action)
        or (_USAGE_ACTION.search(action) and not _SELF_USAGE.search(action))
    )
    if global_type and banked:
        return ("global", "banked")
    if banked:
        return ("banked",)
    if global_type or automatic:
        return ("global",)
    return ("unknown",)


def _excluded(action: str, anchor: re.Match[str], *, check_history_before: bool = True) -> bool:
    before, after = action[: anchor.start()], action[anchor.end() :]
    if (
        (check_history_before and _HISTORY_BEFORE.search(before))
        or _HISTORY_AFTER.search(after)
        or _RETROSPECTIVE.search(before)
    ):
        return True
    if _PROPOSAL.search(action):
        return True
    # A desire for a reset is not an action. Past "wanted to say" preambles do
    # not qualify a later, independently asserted "we have reset" action.
    if (
        _UNCERTAIN.search(before)
        or _PAST_DESIRE.search(before)
        or _CONDITIONAL.search(before)
        or _REQUEST.search(before)
    ):
        return True
    # Qualifiers after the reset must modify its assertion, not eligible users.
    assertion_tail = re.split(r"\b(?:for|to|who|that\s+you|so\s+you)\b", after, maxsplit=1)[0]
    if _ELAPSED_HISTORY.search(before) or _ELAPSED_HISTORY.search(assertion_tail):
        return True
    if _UNCERTAIN.search(assertion_tail) or _CONDITIONAL.search(assertion_tail):
        return True
    if _NEGATED.search(assertion_tail):
        return True
    for negative in _NEGATED.finditer(before):
        tail = before[negative.end() :]
        if len(tail.split()) <= 8 and not re.search(r"\b(?:so|and)\s+(?:we|i)\b", tail):
            return True
    return False


def _phase(
    action: str, anchor: re.Match[str], reset_type: ResetSignalType
) -> tuple[ResetPhase, str]:
    before, after = action[: anchor.start()], action[anchor.end() :]
    if _CANCELLED.search(action):
        return "unknown", "cancelled_or_postponed"
    completed = _COMPLETED_AFTER.search(after)
    completed_usage = _PERFECT_USAGE.search(action)
    available = _AVAILABLE_AFTER.search(after) if reset_type == "banked" else None
    if (
        _FUTURE_BEFORE.search(before)
        or _FUTURE_AFTER.search(after)
        or (completed and _FUTURE_SUFFIX.search(after[completed.end() :]))
        or (available and _FUTURE_SUFFIX.search(after[available.end() :]))
        or (completed_usage and _FUTURE_SUFFIX.search(action[completed_usage.end() :]))
    ):
        return "announced", "new_event_plan" if _NEW_EVENT.search(action) else "explicit_plan"
    if (
        completed
        or _COMPLETED_BEFORE.search(before)
        or completed_usage
        or re.search(r"^all\s+reset\s+(?:for\s+everyone|now)\b", action)
    ):
        if _PARTIAL.search(action) or _PROPAGATION_PENDING.search(action):
            return "in_progress", "partial_or_propagating"
        return "completed", "explicit_completion"
    if reset_type == "banked" and available:
        return "available", "banked_grant_available"
    if _DELIVERED_AFTER.search(after):
        return ("available" if reset_type == "banked" else "completed"), "explicit_delivery"
    if (
        _PROGRESS.search(action)
        or _ACTIVATED_PENDING.search(after)
        or (
            reset_type == "banked"
            and re.search(
                r"\b(?:adding|crediting|loading|granting|depositing|getting|giving)\b", before
            )
        )
        or (reset_type == "global" and re.search(r"\b(?:we\s+are|we're)\s+giving\b", before))
    ):
        return "in_progress", "explicit_rollout"
    return "unknown", "type_only"


def _evidence(action: str) -> str:
    """Keep a short diagnostic excerpt around the action, not a copy of a post."""
    if len(action) <= 280:
        return action
    anchor = _RESET_WORD.search(action)
    start = max(0, anchor.start() - 100) if anchor else 0
    return action[start : start + 280].strip()


def _mechanism_phase(action: str, candidate: MechanismCandidate) -> tuple[ResetPhase, str]:
    before, after = action[: candidate.anchor.start()], action[candidate.anchor.end() :]
    if _CANCELLED.search(action):
        return "unknown", "cancelled_or_postponed"
    if (
        _FUTURE_BEFORE.search(before)
        or _FUTURE_AFTER.search(after)
        or (candidate.assertion_end and _FUTURE_SUFFIX.search(action[candidate.assertion_end :]))
    ):
        return "announced", "new_event_plan" if _NEW_EVENT.search(action) else "explicit_plan"
    if re.search(r"\bbeing\s+$", before):
        return "in_progress", candidate.rule
    if candidate.phase in ("completed", "available") and (
        _PARTIAL.search(action) or _PROPAGATION_PENDING.search(action)
    ):
        return "in_progress", "partial_or_propagating"
    return candidate.phase, candidate.rule


def _context_signal(action: str, context_type: ResetType) -> ResetSignal | None:
    assertion = re.split(r"\band\s+if\s+you\b", action, maxsplit=1)[0]
    if (
        "?" in assertion
        or _NEGATED.search(assertion)
        or _UNCERTAIN.search(assertion)
        or _CONDITIONAL.search(assertion)
        or _REQUEST.search(assertion)
    ):
        return None
    reset_type: ResetSignalType = (
        context_type if context_type in ("global", "banked") else "unknown"
    )
    if reset_type == "banked" and _CONTEXT_REDEEMABLE.fullmatch(action):
        return ResetSignal("banked", "available", _evidence(action), "verified_parent_available")
    completion = _CONTEXT_COMPLETE.search(action)
    if completion and _CONTEXT_REMAINDER.search(action[completion.end() :]):
        phase: ResetPhase = "completed"
        if _PARTIAL.search(action) or _PROPAGATION_PENDING.search(action):
            phase = "in_progress"
        elif reset_type == "banked":
            phase = "available"
        if not _FUTURE_SUFFIX.search(_CONTEXT_COMPLETE.sub("", action, count=1)):
            return ResetSignal(reset_type, phase, _evidence(action), "verified_parent_completion")
    if _CONTEXT_PLAN.search(action) or _CONTEXT_TIME_ONLY.fullmatch(action):
        return ResetSignal(reset_type, "announced", _evidence(action), "verified_parent_timing")
    if _PROGRESS.search(action) and re.search(r"\b(?:button|propagating)\b", action):
        return ResetSignal(reset_type, "in_progress", _evidence(action), "verified_parent_rollout")
    return None


def analyze_reset_post(text: str, *, context_type: ResetType | None = None) -> ResetAnalysis:
    """Analyze independent reset actions, optionally using a verified parent type.

    The caller must verify a same-author explicit reply/quote link before passing
    context. ``None`` means no verified reset parent. ``unknown``/``mixed`` mean a
    verified reset topic whose type cannot safely be inherited. Parent phases,
    nearby dates, account impact, and source calendars never supply evidence.
    """
    signals: list[ResetSignal] = []
    local_topic: ResetType | None = None
    stored_topic = False
    unrelated_topic = False
    for sentence in _SENTENCES.split(_normalize(text)):
        sentence = re.sub(r"\s+", " ", sentence).strip()
        preceding_topic = local_topic
        preceding_stored = stored_topic
        preceding_unrelated = unrelated_topic
        local_topic = None
        stored_topic = stored_reset_reference(sentence) and _types(sentence) != ("global", "banked")
        unrelated_topic = is_explicitly_unrelated_reset(sentence)
        inherited_topic = preceding_topic if preceding_topic is not None else context_type
        if unrelated_topic:
            continue
        if not sentence or _COMPARISON.search(sentence) or _CHOICE.search(sentence):
            continue
        if _PAST_START.search(sentence):
            continue
        if "?" in sentence:
            # A question supplies a referent for the author's next explicit
            # answer, but supplies neither its type nor a lifecycle assertion.
            if _RESET_WORD.search(sentence) and not is_personal_usage_statement(sentence):
                local_topic = "unknown"
            continue
        type_continuation = _TYPE_CONTINUATION.fullmatch(sentence)
        if preceding_topic is not None and signals and type_continuation:
            explicit_type: ResetSignalType = (
                "banked" if type_continuation[1] == "banked" else "global"
            )
            if signals[-1].reset_type == "unknown":
                signals[-1] = replace(signals[-1], reset_type=explicit_type)
                local_topic = explicit_type
            continue
        # An immediate, explicit correction can retract a prior assertion. Do not
        # let a negated later sentence leave a stale 'completed' result behind.
        correction_target = _RESET_WORD.search(sentence) or re.search(
            r"\b(?:usage|allowances?|limits)\b|"
            r"\b(?:it|this|that)\s+(?:is|was|has)\b|^(?:correction|actually)\W+not\b",
            sentence,
        )
        if (
            _CORRECTION.search(sentence)
            and correction_target
            and (_CORRECTED_NEGATIVE.search(sentence) or _CANCELLED.search(sentence))
        ):
            corrected_types = set(_types(sentence)) - {"unknown"}
            if not corrected_types and re.search(r"\b(?:usage|allowances?|limits)\b", sentence):
                corrected_types = {"global"}
            signals = [
                replace(
                    signal,
                    phase="unknown",
                    evidence=_evidence(sentence),
                    rule="explicit_correction",
                )
                if not corrected_types or signal.reset_type in corrected_types
                else signal
                for signal in signals
            ]
            continue
        if (
            signals
            and preceding_topic is not None
            and signals[-1].phase != "announced"
            and (
                _REMAINING.search(sentence)
                or (
                    re.search(
                        r"^(?:this|it|the\s+changes|the\s+reset|propagation|propagating)\b",
                        sentence,
                    )
                    and _PROPAGATION_PENDING.search(sentence)
                )
            )
        ):
            # A directly following propagation qualification refines the action,
            # without borrowing a completion from an unrelated incident.
            signals[-1] = replace(signals[-1], phase="in_progress", rule="propagation_pending")
            continue
        topic_types: set[ResetSignalType] = set()
        for action in _actions(sentence):
            if is_explicitly_unrelated_reset(action):
                continue
            asserted_action = assertion_text(action)
            if is_stored_redemption_effect(
                asserted_action,
                stored_context=preceding_stored or stored_topic or inherited_topic == "banked",
            ):
                continue
            mechanisms = mechanism_candidates(
                asserted_action,
                stored_context=preceding_stored or inherited_topic == "banked",
            )
            if mechanisms:
                for candidate in mechanisms:
                    candidate_action = candidate_assertion_text(asserted_action, candidate)
                    if (
                        _excluded(
                            candidate_action,
                            candidate.anchor,
                            check_history_before=candidate.reset_type != "global",
                        )
                        or re.search(
                            r"\b(?:may|should|can)\b|\bhad\s+(?:(?:already|previously)\s+)?$",
                            candidate_action[: candidate.anchor.start()],
                        )
                        or (
                            candidate.assertion_end
                            and _HISTORY_AFTER.search(candidate_action[candidate.assertion_end :])
                        )
                    ):
                        continue
                    phase, rule = _mechanism_phase(candidate_action, candidate)
                    topic_types.add(candidate.reset_type)
                    signals.append(
                        ResetSignal(candidate.reset_type, phase, _evidence(action), rule)
                    )
                continue
            if is_personal_usage_statement(action):
                continue
            anchor = _RESET_WORD.search(asserted_action)
            if (
                preceding_unrelated
                and not _GLOBAL.search(action)
                and not stored_reset_reference(action)
            ):
                # A pronoun or generic reset immediately after a database/device
                # reset does not acquire the usage-reset topic from its wording.
                unrelated_topic = bool(anchor) or bool(_CONTEXT_COMPLETE.search(action))
                continue
            if anchor is None:
                if inherited_topic is not None:
                    contextual = _context_signal(action, inherited_topic)
                    if contextual:
                        if preceding_topic is not None:
                            contextual = replace(
                                contextual,
                                rule=contextual.rule.replace("verified_parent_", "same_post_"),
                            )
                        if (
                            preceding_topic is not None
                            and signals
                            and signals[-1].reset_type == contextual.reset_type
                            and signals[-1].phase == "unknown"
                        ):
                            signals[-1] = contextual
                        else:
                            signals.append(contextual)
                continue
            if _excluded(asserted_action, anchor):
                continue
            if preceding_topic is not None and re.search(
                r"^(?:this|it|that)\s+is\s+(?:a\s+)?(?:hard|full)\s+reset\b", action
            ):
                # A description of the preceding action is not a second grant.
                continue
            action_types = _types(action)
            topic_types.update(action_types)
            for reset_type in action_types:
                phase, rule = _phase(asserted_action, anchor, reset_type)
                if reset_type == "unknown" and phase == "unknown":
                    continue
                if (
                    reset_type in ("unknown", "banked")
                    and phase == "completed"
                    and inherited_topic == "banked"
                ):
                    reset_type, phase, rule = "banked", "available", "contextual_grant_available"
                signals.append(ResetSignal(reset_type, phase, _evidence(action), rule))
        if topic_types:
            known_types = topic_types - {"unknown"}
            local_topic = "mixed" if len(known_types) > 1 else next(iter(known_types), "unknown")
    # Direct type evidence in the child takes precedence over inherited context.
    if context_type in ("global", "banked") and not any(
        signal.reset_type != "unknown" for signal in signals
    ):
        signals = [
            replace(
                signal,
                reset_type=context_type,
                phase="available"
                if context_type == "banked" and signal.phase == "completed"
                else signal.phase,
            )
            if signal.rule != "new_event_plan"
            else signal
            for signal in signals
        ]
    # Repeated emphasis is not a second grant. Distinct phases remain separate.
    unique = {}
    for signal in signals:
        unique.setdefault((signal.reset_type, signal.phase), signal)
    return ResetAnalysis(tuple(unique.values()))


def classify_reset_type(text: str) -> ResetType:
    """Compatibility category: combine only the types of supported actions."""
    return analyze_reset_post(text).reset_type


def classify_reset_status(text: str) -> ResetStatus:
    """Compatibility status: at least one action explicitly reports completion."""
    return (
        "completed"
        if any(signal.phase == "completed" for signal in analyze_reset_post(text).signals)
        else "unknown"
    )
