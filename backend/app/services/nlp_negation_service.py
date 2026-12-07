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
LIST_SCOPE_BREAK = re.compile(
    r"[.;:!?\n]|\b(?:but|however|although|though|except|yet|now|with|plus)\b", re.IGNORECASE
)
# Extend denial only through a symptom list, never through a new assertion such as
# "I have ...". Commas alone cannot distinguish those two constructions.
LIST_WORDS = set("""
    and or nor any a the signs sign evidence symptoms symptom of
    itch itchy itching pain painful severe high fever chills bleeding blood
    pus discharge yellow green difficulty shortness breathing breath
    rash rashes red redness burning blister blisters peeling scaling flaking
    dryness swelling swollen face facial lip lips skin open deep wound wounds
    ulcer ulcers changing mole moles lesion lesions crust crusting bumps
""".split())
WORD = re.compile(r"[a-z]+(?:'[a-z]+)?", re.IGNORECASE)

# Only explicit past AND affirmative resolution qualifies. An uncertain history
# or unresolved/recurrent symptom remains eligible for safety escalation.
HISTORY_BOUNDARY = re.compile(
    r"[.;:!?\n]|\b(?:but|however|although|though|except|yet|currently|today)\b"
    r"|\bnow\b(?!\s+(?:fully\s+)?(?:resolved|gone|recovered|cleared|subsided)\b)"
    r"|,\s*(?:and\s+)?(?:i|we|he|she|they|patient)\s+(?:have|has|feel|feels|report|reports)\b",
    re.IGNORECASE,
)
PAST_CONTEXT = re.compile(
    r"\b(?:ago|previous|previously|past|had|history of|used to|last (?:year|month|week))\b",
    re.IGNORECASE,
)
RESOLUTION = re.compile(r"\b(?:resolved|subsided|cleared|recovered|gone)\b", re.IGNORECASE)
ONGOING = re.compile(
    r"\b(?:still|ongoing|persists?|persistent|persisting|continues?|continuing|"
    r"recurred|recurring|returned|remains?)\b|\b(?:have|has) (?:a |an )?(?:new|severe|high)\b",
    re.IGNORECASE,
)
UNCERTAIN_RESOLUTION = re.compile(
    r"\b(?:if|unless|until|when|once|would|could|should|may|might|will|possibly|probably|perhaps)\b",
    re.IGNORECASE,
)
RESOLUTION_TIME_TAIL = re.compile(
    r"[\s,()]*(?:(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+"
    r"(?:days?|weeks?|months?|years?)\s+ago)?[\s,()]*$", re.IGNORECASE
)


def _denial(word: str) -> bool:
    return word in NEGATION_CUES or word.endswith("n't")


def is_negated(text: str, start: int) -> bool:
    """Check one mention, without carrying a denial across clauses or contrast words."""
    prefix = (text or "")[:start].lower().replace("\u2019", "'")
    clause = NEGATION_SCOPE_BREAK.split(prefix)[-1]
    words = WORD.findall(clause)[-3:]
    if any(_denial(word) for word in words):
        return True
    list_clause = LIST_SCOPE_BREAK.split(prefix)[-1]
    tokens = WORD.findall(list_clause)
    cues = [i for i, word in enumerate(tokens) if _denial(word)]
    if not cues:
        return False
    following = tokens[cues[-1] + 1:]
    if not following or not all(word in LIST_WORDS for word in following):
        return False
    # "No itching, fever is present" is a fresh assertion, not a denied list.
    segment = list_clause.rsplit(',', 1)[-1]
    suffix = re.split(r"[,.;:!?\n]|\b(?:and|or|but|however)\b", (text or '')[start:], maxsplit=1, flags=re.IGNORECASE)[0]
    if ',' in list_clause and not re.search(r"\b(?:and|or|nor)\b", segment) and re.search(
        r"\b(?:is|are|was|were|has|have|started|began|returned|persists?|continues?|developed|now|currently|today)\b", suffix, re.IGNORECASE
    ):
        return False
    return True


def resolved_history_spans(text: str) -> list[tuple[int, int]]:
    """Locate clearly past, resolved clauses without suppressing new warnings."""
    boundaries = list(HISTORY_BOUNDARY.finditer(text or ''))
    spans = []
    start = 0
    for boundary in [*boundaries, None]:
        end = boundary.start() if boundary else len(text or '')
        clause = (text or '')[start:end]
        if (PAST_CONTEXT.search(clause) and not ONGOING.search(clause)
                and not UNCERTAIN_RESOLUTION.search(clause)
                and not (boundary and boundary.group() == '?')):
            if any(not any(_denial(w.lower()) for w in WORD.findall(clause[:match.start()])[-6:])
                   and RESOLUTION_TIME_TAIL.fullmatch(clause[match.end():])
                   for match in RESOLUTION.finditer(clause)):
                spans.append((start, end))
        if boundary:
            start = boundary.end()
    return spans


def is_resolved_history(text: str, start: int) -> bool:
    return any(left <= start < right for left, right in resolved_history_spans(text))


def mask_resolved_history(text: str) -> str:
    """Preserve string offsets while excluding resolved history from current fields."""
    pieces = list(text or '')
    for left, right in resolved_history_spans(text):
        pieces[left:right] = ' ' * (right - left)
    return ''.join(pieces)


def term_mentions(text: str, term: str):
    """Match whole words/phrases; never treat 'lupus' or 'push' as 'pus'."""
    phrase = r"\s+".join(re.escape(word) for word in term.split())
    return re.finditer(rf"(?<!\w){phrase}(?!\w)", text or "", re.IGNORECASE)


def has_affirmed_term(text: str, term: str) -> bool:
    return any(not is_negated(text, match.start()) and not is_resolved_history(text, match.start())
               for match in term_mentions(text, term))


def detect_negated_terms(text: str, terms: list[str]) -> set[str]:
    return {
        term for term in terms
        if any(is_negated(text, match.start()) for match in term_mentions(text, term))
    }
