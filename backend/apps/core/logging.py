"""Log redaction: secrets must never appear in logs (NFR-SEC-4; FR-RBAC-14h for temporary passwords).

`RedactSecretsFilter` is attached to every log handler in settings.LOGGING. It masks:
  * values of secret-looking keys inside mapping arguments (``logger.info("x %s", {"password": ...})``);
  * ``key=value`` / ``key: value`` pairs in the formatted message (``password=...``, ``token: ...``);
  * secret-looking attributes passed through ``extra=``.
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


class RedactSecretsFilter(logging.Filter):
    """Masks secrets on a record in place; never drops the record."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, Mapping):
            record.args = _redact_mapping(record.args)
        elif isinstance(record.args, tuple):
            record.args = tuple(_redact_mapping(a) for a in record.args)
        try:
            message = record.getMessage()
        except (TypeError, ValueError):
            message = str(record.msg)
        record.msg = _KEY_VALUE.sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", message)
        record.args = None
        for key in list(vars(record)):
            if key not in _STANDARD_ATTRS and _SECRET_KEY.search(key):
                setattr(record, key, REDACTED)
        return True
