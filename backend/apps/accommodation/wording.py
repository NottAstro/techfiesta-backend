"""No refund wording (FR-ACM-16, FR-ACM-19 (3), FR-ACM-19a).

No notification, screen or email template may state or imply that money will be returned. The check reads
text after NFKC folding and case folding, so a width or case variant is found too. It guards the three
accommodation email templates (an Admin edit is refused, ET-17) and the rejection reason an Admin types. The
non-refundable notice of the form (`texts.NON_REFUNDABLE_NOTICE`) is the one sentence that names the word, as
the SRS requires; it is not an email, a reason or a rejection screen.
"""

from __future__ import annotations

import re
import unicodedata

_MONEY = r"(?:money|payment|payments|amount|fee|fees|charge|charges|funds?|cash)"
_PATTERNS = (
    re.compile(r"refund"),
    re.compile(r"reimburs"),
    re.compile(r"repay"),
    re.compile(r"money\s+back"),
    re.compile(r"pay(?:ing|ment)?\s+back"),
    re.compile(r"paid\s+back"),
    re.compile(r"credit(?:ed|ing)?\s+back"),
    re.compile(r"give\s+(?:it\s+|them\s+)?back"),
    re.compile(r"\breturn(?:s|ed|ing)?\b[^.\n]{0,24}\b" + _MONEY + r"\b"),
    re.compile(r"\b" + _MONEY + r"\b[^.\n]{0,24}\b(?:be\s+)?(?:returned|reversed)\b"),
    re.compile(r"charge\s*back"),
    re.compile(r"revers"),
    re.compile(r"compensat"),
)
# Negations the SRS itself needs (FR-ACM-18) are removed before the search (adoption L-2). This is an accident
# guard, not a defence against a determined Admin (SD-111 residual).
_NEGATED = re.compile(
    r"non[\s-]*refundable|not\s+refundable|no\s+refunds?(?:\s+(?:is|are)\s+(?:given|made|possible))?"
)
_INVISIBLE = frozenset({"Cf", "Mn", "Me"})


def fold(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text).casefold()
    return "".join(ch for ch in folded if unicodedata.category(ch) not in _INVISIBLE)


def money_back_wording(text: str) -> str | None:
    """The first refund-family phrase found in `text`, or None."""
    folded = _NEGATED.sub(" ", fold(text or ""))
    for pattern in _PATTERNS:
        match = pattern.search(folded)
        if match:
            return match.group(0)
    return None


def template_check(spec, subject: str, body: str) -> dict[str, str]:
    """`TemplateSpec.extra_checks` rule (ET-17): refuse refund wording in the subject or the body."""
    problems: dict[str, str] = {}
    for name, text in (("subject", subject), ("body", body)):
        if money_back_wording(text):
            problems[name] = "Must not state or imply that money will be returned (FR-ACM-19)."
    return problems
