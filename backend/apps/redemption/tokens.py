"""The stall QR (RD-3; FR-RDM-9, 10).

`qr_token` is 130 random bits (26 Crockford characters). The payload a participant's device scans is
`Signer(salt=..., algorithm="sha256").sign(qr_token)`, which honours `SECRET_KEY_FALLBACKS`. It holds no
amount
and no id. Rotation replaces the stored token, so the old payload stops resolving at scan and at start.
"""

from __future__ import annotations

import io
import secrets

from django.core.signing import BadSignature, Signer

from .constants import CROCKFORD, MAX_TOKEN_LENGTH, QR_TOKEN_PATTERN, TOKEN_PATTERN

SALT = "techfiesta.redemption.vendor-qr.v1"


def new_qr_token() -> str:
    return "".join(secrets.choice(CROCKFORD) for _ in range(26))


def _signer() -> Signer:
    return Signer(salt=SALT, algorithm="sha256")


def sign(qr_token: str) -> str:
    return _signer().sign(qr_token)


def unsign(payload: object) -> str | None:
    """The stall's `qr_token`, or None when the payload is malformed, tampered or not ours. The format is
    checked before any signature work, so a NUL character or a huge string is simply "not a token"."""
    if (
        not isinstance(payload, str)
        or len(payload) > MAX_TOKEN_LENGTH
        or not TOKEN_PATTERN.fullmatch(payload)
    ):
        return None
    try:
        value = _signer().unsign(payload)
    except BadSignature:
        return None
    return value if QR_TOKEN_PATTERN.fullmatch(value) else None


def render_svg(qr_token: str) -> bytes:
    """The QR as an SVG document (segno, pure Python; plan RD-3). Only our own signed payload is rendered."""
    import segno

    buffer = io.BytesIO()
    segno.make(sign(qr_token), error="m", micro=False).save(
        buffer, kind="svg", scale=8, border=4, xmldecl=False, svgns=True, nl=False, omitsize=False
    )
    return buffer.getvalue()
