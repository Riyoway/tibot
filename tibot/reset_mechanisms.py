"""Small predicate/object rules for usage replenishment and redeemable resets.

These are bounded grammatical patterns, not a general language model. They
identify an action's mechanism; the caller still checks assertion, tense,
negation, and event context before producing a notification signal.
"""

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class MechanismCandidate:
    reset_type: Literal["global", "banked"]
    phase: Literal["announced", "completed", "available", "in_progress", "unknown"]
    anchor: re.Match[str]
    rule: str
    assertion_end: int = 0


_RESET = re.compile(r"\breset(?:s|t?ing)?\b")
_CREDIT_NOUN = r"(?:credits?|tokens?|entitlements?|vouchers?|passes)"
_RESET_NOUN = re.compile(rf"\bresets?(?:\s+{_CREDIT_NOUN})?\b")
_ENTITLEMENT_NOUN = re.compile(rf"\b(?:refills?(?:\s+{_CREDIT_NOUN})?|{_CREDIT_NOUN})\b")
_URL = re.compile(r"(?:\bhttps?://|\bwww\.|\b(?:[a-z0-9-]+\.)+[a-z]{2,}/)\S+", re.I)
_DOMAIN = r"(?:passwords?|passcodes?|credentials?|databases?|servers?|devices?|phones?|laptops?|routers?|computers?|conversations?|chats?|sessions?|browsers?|caches?|themes?|displays?|settings?|preferences|factory|maintenance)"
_DOMAIN_MODIFIER = r"(?:the|a|an|my|your|our|all|codex|global|full|hard|staging|production|development|test|local|remote|demonstration)"
_UNRELATED = re.compile(
    rf"\b{_DOMAIN}(?:\s+(?:settings?|context|maintenance|factory)){{0,2}}\s+reset(?:s|t?ing)?\b|"
    rf"\breset(?:s|t?ing)?\s+(?:(?:of|for)\s+)?(?:{_DOMAIN_MODIFIER}\s+){{0,5}}{_DOMAIN}\b"
)
_ALLOWANCE = re.compile(
    r"\b(?:(?:codex|chatgpt(?:\s+work)?)\s+)?(?:usage(?:\s+(?:limits?|allowances?|balances?|meters?|budgets?))?|"
    r"rate\s+limits?|(?:weekly|daily|remaining|available)\s+(?:usage|allowances?|limits?|balances?)|"
    r"allowances?|limits?|quotas?|budgets?|balances?|meters?)\b"
)
_REPLENISH = re.compile(
    r"\b(?:replenish(?:ed|es|ing)?|refill(?:ed|s|ing)?|restore(?:d|s)?|restoring)\b"
)
_FULL_BALANCE = re.compile(
    r"\bback\s+(?:up\s+)?(?:to|at)\s+(?:100\s*%|full(?:\s+capacity)?|"
    r"(?:its|their|the)\s+(?:initial|starting|original)\s+(?:amount|balance))"
)
_GRANT = re.compile(
    r"\b(?:add(?:ed|ing)?|credit(?:ed|ing)?|deposit(?:ed|ing)?|load(?:ed|ing)?|"
    r"grant(?:ed|ing)?|save|saved|saving|store|stored|storing|give|given|giving|"
    r"provide|provided|providing|distribute|distributed|distributing|issue|issued|issuing|"
    r"receive|received|receiving|place|placed|placing)\b"
)
_REDEEM = re.compile(r"\b(?:redeem(?:ed|ing)?|apply|applied|applying|use|used|using)\b")
_AVAILABLE = re.compile(r"\b(?:available|online|ready|landed|waiting(?=\s+(?:in|on)\b))\b")
_NAMED_STORED = re.compile(
    r"\b(?:banked|saved|stored|unused|spare|redeemable|optional)\s+(?:usage\s+)?resets?\b|"
    rf"\bresets?\s+{_CREDIT_NOUN}\b"
)
_COMPOSED_STORED = re.compile(
    r"\b(?:banked|saved|stored|unused|spare|redeemable|optional|one\s+use)\s+"
    r"(?:(?:codex|usage|quota|allowance|weekly|daily)\s+){0,4}"
    rf"(?:resets?|refills?)(?:\s+{_CREDIT_NOUN})?\b"
)
_LATER_USE = re.compile(
    r"\bresets?\s+(?:that\s+)?you\s+can\s+(?:use|redeem|apply|save)\b|"
    r"\b(?:save|saved|saving|store|stored|storing)\b.{0,65}\b(?:for\s+later|for\s+future\s+use)\b|"
    r"\bresets?\b.{0,45}\b(?:for\s+later\s+use|to\s+use\s+later)\b"
)
_BANK_DESTINATION = re.compile(
    r"\b(?:in|into|to)\s+(?:(?:your|the|their|an?|everyone's)\s+)?(?:reset\s+)?(?:bank|balance)\b"
)
_AUX = re.compile(
    r"^\s*(?:(?:is|are|was|were|has|have|had|been|being|will|be|now|just|already|fully|"
    r"successfully|finally|not|never|yet|may|might|should|could|can|almost|partially|going|to|"
    r"credits?|tokens?|entitlements?)\s+){0,9}$"
)
_NOUN_MODIFIER = (
    r"(?:the|a|an|one|another|extra|additional|all|each|every|any|our|your|their|its|"
    r"eligible|paid|current|remaining|full|entire|weekly|daily|initial|starting|"
    r"codex|chatgpt|work|go|plus|pro|business|accounts?|users?|saved|stored|banked|unused|"
    r"spare|usage|quota|allowance|"
    r"redeemable|optional|you|us|them|with|to|[a-z]+(?:'s|'))"
)
_OBJECT_PREFIX = re.compile(rf"^\s*(?:{_NOUN_MODIFIER}\s+){{0,12}}$")
_PERSONAL = re.compile(r"\b(?:my|our\s+own|your\s+own)\s+(?:codex\s+)?$")
_FINITE_PREFIX = re.compile(
    r"(?:^|\b(?:we|i|they|team|have|has|is|are|was|were|will|be)(?:'ve|'re|'m)?)"
    r"\s*(?:(?:have|has|is|are|been|will|be|now|just|already|not|also)\s+){0,5}$"
)
_ELIGIBILITY = re.compile(
    r"\b(?:everyone|anyone|users|people)\b(?P<relative>\s+who\b.+?)"
    r"(?=\s+(?:is|are|will\s+be|has|have)\s+(?:(?:now|already|not|just)\s+){0,2}"
    r"(?:getting|receiving|given|credited|getting|granted)\b)"
)
_REPLACEMENT = re.compile(
    r"\b(?P<verb>getting|receiving|received|given|granted|credited)\s+"
    r"(?:(?:a|one|an)\s+)?(?:another\s+one|replacement(?:\s+one)?|additional\s+one)\b"
)
_ADJECTIVAL_RESET = re.compile(
    r"\b(?:enjoy|enjoying)\s+(?:(?:the|your|fully|already|now)\s+){0,3}"
    r"(?P<verb>reset)\s+(?:codex\s+)?(?:usage\s+limits?|rate\s+limits?|usage\s+allowance)\b|"
    r"\b(?:already|fully)\s+(?P<adjective>reset)\s+(?:codex\s+)?(?:usage\s+limits?|usage\s+allowance)\b"
)
_REFILL_NOUN = re.compile(r"\b(?:refill|replenishment|restoration)(?:\s+(?:job|operation))?\b")
_NOMINAL_PROGRESS = re.compile(
    r"^\s+(?:is|are|was|were)\s+(?:(?:now|currently|only|still)\s+){0,2}"
    r"(?:underway|in\s+progress|halfway\s+through|rolling\s+out)\b"
)
_NOMINAL_PLAN = re.compile(r"^\s+(?:will\b|is\s+(?:planned|scheduled)\b)")
_CONSUMED_PORTION = re.compile(r"\b(?:used|consumed|spent)\s+(?:portion|amount|part)\s+of\b")
_CLEARED = re.compile(r"\b(?:cleared|zeroed|wiped)\b")
_FULL_ALLOCATION = re.compile(r"\b(?:has|have)\s+(?:its|their|a|the|your)\s+(?:full|entire)\s+")
_POSSESSION = re.compile(r"\b(?:has|have)\b")
_COLLECTIVE_RECIPIENT = re.compile(r"\b(?:every|each|all)\b.*\b(?:accounts?|users?)\b")


def _clean(text: str) -> str:
    value = unicodedata.normalize("NFKC", text).casefold().replace("’", "'")
    value = _URL.sub(" ", value)
    value = value.translate(str.maketrans({"*": "", **dict.fromkeys("-‐‑‒–—−", " ")}))
    return re.sub(r"\s+", " ", value)


def assertion_text(action: str) -> str:
    """Mask a relative eligibility clause, retaining offsets and outer modality.

    In 'everyone who used one is getting another one', 'used' describes the
    recipients, not the tense or polarity of the new grant.
    """
    return _ELIGIBILITY.sub(
        lambda match: match[0].replace(match["relative"], " " * len(match["relative"]), 1),
        action,
    )


def _unrelated_spans(action: str) -> tuple[tuple[int, int], ...]:
    return tuple(match.span() for match in _UNRELATED.finditer(action))


def _is_unrelated_anchor(anchor: re.Match[str], spans: tuple[tuple[int, int], ...]) -> bool:
    return any(start <= anchor.start() < end for start, end in spans)


def stored_reset_reference(action: str) -> bool:
    """Recognize a redeemable reset referent without claiming a new grant."""
    resets = list(_RESET_NOUN.finditer(action))
    spans = _unrelated_spans(action)
    usage_object = any(_allowance_object(action, obj) for obj in _ALLOWANCE.finditer(action))
    entitlement = _ENTITLEMENT_NOUN.search(action)
    if entitlement and usage_object and not spans:
        if (
            _COMPOSED_STORED.search(action)
            or (_REDEEM.search(action) and _REPLENISH.search(action))
            or re.search(r"\b(?:saved|stored|saving|storing)\b", action)
        ):
            return True
    if not any(not _is_unrelated_anchor(reset, spans) for reset in resets):
        return False
    return bool(
        _NAMED_STORED.search(action)
        or _LATER_USE.search(action)
        or (_BANK_DESTINATION.search(action) and _GRANT.search(action))
        or re.search(r"\breset\s+bank\b", action)
    )


def is_personal_usage_statement(action: str) -> bool:
    """A personal balance observation does not establish a provider-wide reset."""
    return any(_PERSONAL.search(action[: obj.start()]) for obj in _ALLOWANCE.finditer(action))


def is_stored_redemption_effect(action: str, *, stored_context: bool) -> bool:
    """A saved reset's promised effect is not a separate provider reset."""
    referent = re.match(r"^(?:and\s+)?(?:it|this|that)\s+", action)
    if not stored_context or not referent:
        return False
    predicate = action[referent.end() :]
    return bool(
        _REPLENISH.match(predicate)
        or (re.match(r"(?:will|can|does|is|has)\b", predicate) and _REPLENISH.search(predicate))
    )


def candidate_assertion_text(action: str, candidate: MechanismCandidate) -> str:
    """Keep a grant's redemption instructions outside its assertion scope."""
    if candidate.reset_type == "banked" and candidate.rule != "banked_redemption":
        end = candidate.assertion_end
        if end and re.match(
            r"\s+(?:(?:that|which)\s+(?:you\s+(?:can|may)|restores?|replenishes?|refills?)|"
            r"to\s+(?:activate|use|redeem|apply))\b",
            action[end:],
        ):
            return action[:end] + " " * (len(action) - end)
    return action


def _allowance_object(action: str, obj: re.Match[str]) -> bool:
    before = action[: obj.start()]
    if _PERSONAL.search(before):
        return False
    if re.search(rf"\b{_DOMAIN}\s+(?:\w+\s+){{0,1}}$", before):
        return False
    # Restoring the existence of a 5h limit is not replenishing its allowance.
    if re.search(r"\b(?:5h|five\s+hour|five\s+hourly)\s+$", before):
        return False
    return bool(
        re.search(r"\b(?:usage|rate|codex|weekly|daily|remaining|available)\b", obj[0])
        or re.search(r"\b(?:codex|chatgpt\s+work)\b", action)
    )


def _bound(predicate: re.Match[str], obj: re.Match[str], action: str) -> bool:
    if predicate.end() <= obj.start():
        return bool(_OBJECT_PREFIX.fullmatch(action[predicate.end() : obj.start()]))
    if obj.end() <= predicate.start():
        return bool(_AUX.fullmatch(action[obj.end() : predicate.start()]))
    return False


def _asserted_verb_form(verb: re.Match[str], action: str) -> bool:
    before = action[: verb.start()]
    if verb[0].endswith("ing") and not before.strip():
        return False
    return bool(_FINITE_PREFIX.search(before))


def _assertion_end(verb: re.Match[str], objects: list[re.Match[str]], action: str) -> int:
    end = verb.end()
    for obj in objects:
        if _bound(verb, obj, action):
            object_end = obj.end()
            credit = re.match(r"\s+(?:credits?|tokens?|entitlements?)\b", action[object_end:])
            if credit:
                object_end += credit.end()
            end = max(end, object_end)
    return end


def _phase(
    verb: str, *, grant: bool = False
) -> Literal["completed", "available", "in_progress", "unknown"]:
    if grant and verb == "waiting":
        return "available"
    if verb.endswith("ing"):
        return "in_progress"
    if verb.endswith("ed") or verb in {"given", "back", "available", "online", "ready"}:
        return "available" if grant else "completed"
    return "unknown"


def mechanism_candidates(
    action: str, *, stored_context: bool = False
) -> tuple[MechanismCandidate, ...]:
    """Find locally bound mechanisms; the caller must reject unasserted claims."""
    candidates: list[MechanismCandidate] = []
    unrelated_spans = _unrelated_spans(action)
    resets = [
        reset
        for reset in _RESET_NOUN.finditer(action)
        if not _is_unrelated_anchor(reset, unrelated_spans)
    ]
    stored = stored_reset_reference(action)
    if stored:
        resets += [
            obj
            for obj in _ENTITLEMENT_NOUN.finditer(action)
            if not any(reset.start() <= obj.start() < reset.end() for reset in resets)
        ]
    if stored or stored_context:
        for verb in _REDEEM.finditer(action):
            if any(
                _bound(verb, reset, action)
                and (reset.end() <= verb.start() or _asserted_verb_form(verb, action))
                for reset in resets
            ):
                candidates.append(
                    MechanismCandidate(
                        "banked",
                        _phase(verb[0]),
                        verb,
                        "banked_redemption",
                        _assertion_end(verb, resets, action),
                    )
                )
        # A redemption's resulting allowance is not a second automatic grant.
        if candidates:
            return tuple(candidates)
    if stored:
        for verb in (*_GRANT.finditer(action), *_AVAILABLE.finditer(action)):
            if any(
                _bound(verb, reset, action)
                and (
                    (reset.end() <= verb.start() and _phase(verb[0], grant=True) != "unknown")
                    or (_GRANT.fullmatch(verb[0]) and _asserted_verb_form(verb, action))
                )
                for reset in resets
            ):
                candidates.append(
                    MechanismCandidate(
                        "banked",
                        _phase(verb[0], grant=True),
                        verb,
                        "stored_reset_grant",
                        _assertion_end(verb, resets, action),
                    )
                )
        for possession in _POSSESSION.finditer(action):
            if not _COLLECTIVE_RECIPIENT.search(action[: possession.start()]):
                continue
            if any(
                possession.end() <= reset.start() and _bound(possession, reset, action)
                for reset in resets
            ):
                candidates.append(
                    MechanismCandidate(
                        "banked",
                        "available",
                        possession,
                        "stored_reset_available",
                        _assertion_end(possession, resets, action),
                    )
                )
        if candidates:
            return tuple(candidates)
    if stored_context:
        for replacement in _REPLACEMENT.finditer(action):
            verb = re.compile(r"\w+").search(
                action, replacement.start("verb"), replacement.end("verb")
            )
            if verb:
                candidates.append(
                    MechanismCandidate(
                        "banked", _phase(verb[0], grant=True), verb, "stored_reset_replacement"
                    )
                )
        if candidates:
            return tuple(candidates)
    if not stored:
        allowances = [obj for obj in _ALLOWANCE.finditer(action) if _allowance_object(action, obj)]
        for noun in _REFILL_NOUN.finditer(action):
            for obj in allowances:
                if noun.end() >= obj.start():
                    continue
                bridge = action[noun.end() : obj.start()]
                relation = re.match(r"\s+(?:of|for)\s+", bridge)
                if not relation or not _OBJECT_PREFIX.fullmatch(bridge[relation.end() :]):
                    continue
                tail = action[obj.end() :]
                if _NOMINAL_PROGRESS.search(tail):
                    candidates.append(
                        MechanismCandidate(
                            "global", "in_progress", noun, "usage_refill_underway", obj.end()
                        )
                    )
                elif _NOMINAL_PLAN.search(tail):
                    candidates.append(
                        MechanismCandidate(
                            "global", "announced", noun, "usage_refill_plan", obj.end()
                        )
                    )
        for verb in _REPLENISH.finditer(action):
            if any(_bound(verb, obj, action) for obj in allowances):
                candidates.append(
                    MechanismCandidate(
                        "global",
                        _phase(verb[0]),
                        verb,
                        "usage_replenishment",
                        _assertion_end(verb, allowances, action),
                    )
                )
        for allocation in _FULL_ALLOCATION.finditer(action):
            if not _COLLECTIVE_RECIPIENT.search(action[: allocation.start()]):
                continue
            for obj in allowances:
                if (
                    allocation.end() <= obj.start()
                    and _OBJECT_PREFIX.fullmatch(action[allocation.end() : obj.start()])
                    and re.match(r"\s+(?:once\s+)?again\b", action[obj.end() :])
                ):
                    candidates.append(
                        MechanismCandidate(
                            "global", "completed", allocation, "usage_balance_restored", obj.end()
                        )
                    )
        if _CONSUMED_PORTION.search(action):
            for cleared in _CLEARED.finditer(action):
                if any(_bound(cleared, obj, action) for obj in allowances):
                    candidates.append(
                        MechanismCandidate(
                            "global",
                            "completed",
                            cleared,
                            "usage_consumption_cleared",
                            _assertion_end(cleared, allowances, action),
                        )
                    )
        for balance in _FULL_BALANCE.finditer(action):
            if re.match(r"\s*(?:used|consumed|spent|exhausted)\b", action[balance.end() :]):
                continue
            anchor = re.compile(r"\bback\b").search(action, balance.start(), balance.end())
            if anchor and any(_bound(anchor, obj, action) for obj in allowances):
                candidates.append(
                    MechanismCandidate(
                        "global", "completed", anchor, "usage_balance_restored", balance.end()
                    )
                )
        for adjective in _ADJECTIVAL_RESET.finditer(action):
            name = "verb" if adjective["verb"] else "adjective"
            anchor = _RESET_NOUN.search(action, adjective.start(name), adjective.end(name))
            if anchor and not is_personal_usage_statement(action):
                candidates.append(
                    MechanismCandidate("global", "completed", anchor, "already_reset_usage")
                )
    return tuple(candidates)


def is_explicitly_unrelated_reset(text: str) -> bool:
    """True only when every reset reference has a clear non-usage object.

    Generic reset reports remain eligible. A separate usage replenishment or
    redeemable grant keeps a mixed post eligible; a bare mention of Codex does
    not turn its database/password/device reset into a usage reset.
    """
    action = _clean(text)
    resets = list(_RESET.finditer(action))
    if not resets:
        return False
    spans = _unrelated_spans(action)
    return (
        bool(spans)
        and all(_is_unrelated_anchor(reset, spans) for reset in resets)
        and not (mechanism_candidates(assertion_text(action)) or stored_reset_reference(action))
    )
