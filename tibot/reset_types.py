"""Conservative reset categories from original post text, without remote inference.

A category describes the kind of reset discussed, not whether it has happened
or whether any particular account is eligible. Bare ``reset`` stays unknown.
"""

import re
import unicodedata
from typing import Literal

ResetType = Literal["global", "banked", "mixed", "unknown"]

_URL = re.compile(r"(?:\bhttps?://|\bwww\.|\b(?:[a-z0-9-]+\.)+[a-z]{2,}/)\S+", re.I)
_SENTENCES = re.compile(r"(?<=[.!?;])")
_CLAUSES = re.compile(r",|\bbut\b")
_RESET = r"(?:(?:rate\s+limit|usage)\s+)?resets?"
_JOIN = r"(?:and|plus|\+|&)"
_GLOBAL = re.compile(rf"\b(?:global|automatic)\s+(?:{_JOIN}\s+banked\s+)?{_RESET}\b")
_BANKED = re.compile(rf"\bbanked\s+(?:{_JOIN}\s+(?:global|automatic)\s+)?{_RESET}\b")
_APPLIED_GLOBAL = re.compile(
    r"\b(?:full|hard)\s+reset\s+"
    r"(?:(?:is|was|has\s+been|will\s+be)\s+)?"
    r"(?:applied|done|complete|completed|within\s+the\s+hour|today|tomorrow|now)\b"
    r"|\b(?:we|i)(?:'ve|\s+have|\s+will|\s+have\s+just)?\s+reset\s+"
    r"(?:everyone's|all\s+users'?|all)\s+(?:codex\s+)?(?:usage\s+|rate\s+)?limits\b"
)
_DEPOSITED = re.compile(
    r"\breset\s+(?:(?:is|was|has\s+been|will\s+be)\s+)?"
    r"(?:deposited|added|saved)\s+(?:in|into|to)\s+(?:your\s+|the\s+)?(?:reset\s+)?bank\b"
    r"|\b(?:adding|added|depositing|deposited)\s+(?:a|one|another)\s+"
    r"(?:(?:extra|additional)\s+)?reset\s+(?:in|into|to)\s+"
    r"(?:your\s+|the\s+)?(?:reset\s+)?bank\b"
)
_NEGATED = re.compile(
    r"\b(?:(?:no|without)(?!\s+(?:(?:extra|additional)\s+)?(?:charge|cost|fee)\b)|"
    r"not(?!\s+(?:only|just)\b)|never|neither|nor|cannot)\b"
    r"|\b[a-z]+n't\b"
)
_DISCUSSION = re.compile(
    r"\b(?:vs|versus|difference|compared?|comparing|means?|definition|explained|"
    r"maybe|perhaps|might|could|would|hopefully|rather\s+than|instead\s+of)\b"
    r"|^\s*(?:if|unless|when|whether|imagine|suppose)\b"
)
_HISTORY = re.compile(
    r"\b(?:had|used|redeemed|spent|consumed|expired|stacked|previous|previously|"
    r"yesterday|earlier)\b|\blast\s+(?:week|month|year|time)\b"
)
_ADDITIVE = re.compile(
    r"(?:\b(?:plus|and|also)|[+&])\s+(?:(?:an?|one|another|extra|additional)\s+)*$"
)
_PAST_START = re.compile(r"^\s*(?:yesterday|previously|earlier|last\s+(?:week|month|year|time))\b")


def classify_reset_type(text: str) -> ResetType:
    """Return a subtype only when the post itself supplies matching evidence.

    Explicit names, applied usage resets, and bank deposits are recognized.
    Questions, negation, comparisons, and historical asides do not establish a
    new subtype. This deliberately favors an unknown result over a false label.
    """
    normalized = unicodedata.normalize("NFKC", text).casefold()
    normalized = _URL.sub(" ", normalized)
    normalized = normalized.translate(
        str.maketrans({"’": "'", "‘": "'", **dict.fromkeys("-‐‑‒–—−", " ")})
    )
    normalized = re.sub(r"\s+", " ", normalized)
    found_global = False
    found_banked = False
    for sentence in _SENTENCES.split(normalized):
        if "?" in sentence or _DISCUSSION.search(sentence) or _PAST_START.search(sentence):
            continue
        global_match = _GLOBAL.search(sentence)
        banked_match = _BANKED.search(sentence) or _DEPOSITED.search(sentence)
        if (
            global_match
            and banked_match
            and re.search(
                r"\bor\b",
                sentence[
                    min(global_match.start(), banked_match.start()) : max(
                        global_match.end(), banked_match.end()
                    )
                ],
            )
        ):
            continue
        for clause in _CLAUSES.split(sentence):
            if _NEGATED.search(clause) or _HISTORY.search(clause):
                continue
            explicit_global = bool(_GLOBAL.search(clause))
            banked = _BANKED.search(clause) or _DEPOSITED.search(clause)
            applied = _APPLIED_GLOBAL.search(clause)
            # A full banked reset may itself be applied. Require a connector
            # between distinct reset phrases before calling it a second grant.
            if banked and applied and not explicit_global:
                between = (
                    clause[applied.end() : banked.start()]
                    if applied.start() < banked.start()
                    else clause[banked.end() : applied.start()]
                )
                if not _ADDITIVE.search(between):
                    applied = None
            found_global |= explicit_global or bool(applied)
            found_banked |= bool(banked)
    if found_global and found_banked:
        return "mixed"
    if found_global:
        return "global"
    if found_banked:
        return "banked"
    return "unknown"
