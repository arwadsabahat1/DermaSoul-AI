from __future__ import annotations

import re

NEGATION_CUES = {
    "no",
    "not",
    "without",
    "denies",
    "never",
    "denied",
    "none",
    "dont",
    "doesnt",
    "didnt",
    "isnt",
}

NEGATION_SCOPE_BREAK = re.compile(
    r"[.;:!?,\n]|\b(?:but|however|although|though|except|yet|now)\b", re.IGNORECASE
)


def is_negated(text: str, start: int) -> bool:
    """Check one mention, without carrying a denial across clauses or contrast words."""
    prefix = (text or "")[:start].lower().replace("\u2019", "'")
    clause = NEGATION_SCOPE_BREAK.split(prefix)[-1]
    words = re.findall(r"[a-z]+(?:'[a-z]+)?", clause)[-3:]
    return any(word in NEGATION_CUES or word.endswith("n't") for word in words)


def term_mentions(text: str, term: str):
    """Match whole words/phrases; never treat 'lupus' or 'push' as 'pus'."""
    phrase = r"\s+".join(re.escape(word) for word in term.split())
    return re.finditer(rf"(?<!\w){phrase}(?!\w)", text or "", re.IGNORECASE)


def has_affirmed_term(text: str, term: str) -> bool:
    return any(not is_negated(text, match.start()) for match in term_mentions(text, term))


def detect_negated_terms(text: str, terms: list[str]) -> set[str]:
    return {
        term for term in terms
        if any(is_negated(text, match.start()) for match in term_mentions(text, term))
    }
