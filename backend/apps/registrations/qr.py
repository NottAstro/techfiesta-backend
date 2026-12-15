"""The participant's check-in QR (plan 4.6b CF-10, section 5.7; FR-REG-19, 21, 22).

`qr_token` is 130 random bits in 26 Crockford characters, set once when a registration is CONFIRMED (a partial
unique index). The payload a device encodes is `R1.<EV-ref>.<token>:<signature>`, signed by
`Signer(salt=..., algorithm="sha256")` (which honours `SECRET_KEY_FALLBACKS`). It is computed at read time and
never stored, logged, audited or e-mailed. The salt differs from the stall QR's (RD-3), so neither
payload replays as the other.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from enum import StrEnum
from io import BytesIO

import segno
from django.core.signing import BadSignature, Signer

SALT = "techfiesta.registrations.checkin-qr.v1"
CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
MAX_PAYLOAD_LENGTH = 128
SHAPE = re.compile(r"^R1\.(EV-[0-9A-HJKMNP-TV-Z]{8})\.([0-9A-HJKMNP-TV-Z]{26}):[A-Za-z0-9_-]{43}$", re.ASCII)


class QrReason(StrEnum):
    MALFORMED = "MALFORMED"
    BAD_SIGNATURE = "BAD_SIGNATURE"
    WRONG_EVENT = "WRONG_EVENT"


@dataclass(frozen=True)
class QrInvalid:
    reason: QrReason


def new_token() -> str:
    return "".join(secrets.choice(CROCKFORD) for _ in range(26))


def _signer() -> Signer:
    return Signer(salt=SALT, algorithm="sha256")


def payload(*, event_ref: str, token: str) -> str:
    value = _signer().sign(f"R1.{event_ref}.{token}")
    if len(value) > MAX_PAYLOAD_LENGTH:  # cannot happen for a well-formed ref and token
        raise ValueError("The QR payload is too long.")
    return value


def render_png(*, event_ref: str, token: str) -> bytes:
    """PNG bytes of the per-event QR code encoding `payload(...)` (SD-120 A1; 4.6b2)."""
    code = segno.make(payload(event_ref=event_ref, token=token), error="m", micro=False)
    buf = BytesIO()
    code.save(buf, kind="png", scale=6, border=4)
    return buf.getvalue()


def verify(value: object, *, event_ref: str) -> str | QrInvalid:
    """The token, or a `QrInvalid` (never an exception): the shape is checked before any signature work, so a
    NUL character, non-ASCII text or an over-long string is simply MALFORMED."""
    if not isinstance(value, str) or len(value) > MAX_PAYLOAD_LENGTH or not SHAPE.fullmatch(value):
        return QrInvalid(QrReason.MALFORMED)
    try:
        signed = _signer().unsign(value)
    except BadSignature:
        return QrInvalid(QrReason.BAD_SIGNATURE)
    match = SHAPE.fullmatch(f"{signed}:{'A' * 43}")
    if match is None:
        return QrInvalid(QrReason.MALFORMED)
    if match.group(1) != event_ref:
        return QrInvalid(QrReason.WRONG_EVENT)
    return match.group(2)
