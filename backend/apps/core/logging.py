"""Log redaction: secrets must never appear in logs (NFR-SEC-4; FR-RBAC-14h for temporary passwords).

`RedactSecretsFilter` is attached to every log handler in settings.LOGGING. It masks:
  * values of secret-looking keys inside mapping arguments (``logger.info("x %s", {"password": ...})``);
  * ``key=value`` / ``key: value`` pairs in the formatted message (``password=...``, ``token: ...``);
  * secret-looking attributes passed through ``extra=``;
  * exception and stack text (``exc_info``, ``stack_info``); the whole tail of a PostgreSQL ``DETAIL:``
    line is replaced.
It is a last line of defence; code should still avoid logging credentials in the first place.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from typing import Any

REDACTED = "[REDACTED]"

# A pattern of key *names* to redact, not a credential (hence the S105 suppression).
_SECRET_WORDS = r"password|passwd|pwd|token|otp|secret|signature|authorization|cookie|api[_-]?key|credential"  # noqa: S105
_SECRET_KEY = re.compile(_SECRET_WORDS, re.IGNORECASE)
# Public name for other guards that must refuse credential-like keys (the audit service, FR-RBAC-14m).
SECRET_KEY_PATTERN = _SECRET_KEY
_KEY_VALUE = re.compile(
    rf"(?i)\b(\w*(?:{_SECRET_WORDS})\w*)(\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|[^\s,;&]+)",
)
# PostgreSQL error detail: the whole tail of a ``DETAIL:`` line is data (B-02), e.g.
# ``DETAIL:  Key (lower(email::text))=(x@y) already exists.`` (nested parentheses) or
# ``DETAIL:  Failing row contains (12, <password hash>, ...)`` (CHECK / NOT NULL violations).
_DETAIL_LINE = re.compile(r"\bDETAIL:[^\n]*")
# A bare ``Key (col)=(value)`` outside a DETAIL line (e.g. a message that quotes it).
_DETAIL_KEY = re.compile(r"(?i)(\bKey \([^)]*\)=\()([^)]*)(\))")
# Attributes every LogRecord has; anything else on a record came from `extra=`.
_STANDARD_ATTRS = frozenset(vars(logging.LogRecord("", 0, "", 0, "", (), None))) | {"message", "asctime"}


def _redact_mapping(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            k: (REDACTED if isinstance(k, str) and _SECRET_KEY.search(k) else _redact_mapping(v))
            for k, v in value.items()
        }
    if isinstance(value, list | tuple):
        return type(value)(_redact_mapping(v) for v in value)
    return value


def redact_text(text: str) -> str:
    """Mask ``key=value`` secrets, whole PostgreSQL ``DETAIL:`` lines and bare ``Key (col)=(value)`` text."""
    text = _DETAIL_LINE.sub(f"DETAIL: {REDACTED}", text)
    text = _KEY_VALUE.sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", text)
    return _DETAIL_KEY.sub(lambda m: f"{m.group(1)}{REDACTED}{m.group(3)}", text)


class RedactSecretsFilter(logging.Filter):
    """Masks secrets on a record in place, including exception and stack text; never drops the record.

    An exception's text can carry a credential (``ValueError("password=...")``, a database error's DETAIL), so
    `exc_info` is rendered here, redacted into `exc_text` and cleared: the formatter then prints the redacted
    text and never re-renders the raw traceback (B-02).
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, Mapping):
            record.args = _redact_mapping(record.args)
        elif isinstance(record.args, tuple):
            record.args = tuple(_redact_mapping(a) for a in record.args)
        try:
            message = record.getMessage()
        except (TypeError, ValueError):
            message = str(record.msg)
        record.msg = redact_text(message)
        record.args = None
        if record.exc_info:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
            record.exc_info = None
        if record.exc_text:
            record.exc_text = redact_text(record.exc_text)
        if record.stack_info:
            record.stack_info = redact_text(record.stack_info)
        for key in list(vars(record)):
            if key not in _STANDARD_ATTRS and _SECRET_KEY.search(key):
                setattr(record, key, REDACTED)
        return True
