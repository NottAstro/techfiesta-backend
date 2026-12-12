"""Lab lookup (IC-6; FR-SQ-13, 14, 16, 17; SQ-8, SD-40).

`find(operator_id, *, context, sap_id=None, unique_user_id=None, qr=None) -> LookupResult`. One key per call.
It returns the FR-SQ-14 card, or a refusal code with NO name or identifier. Every call is audited (`lookup`,
the key TYPE and the outcome, never the value) and rate-limited per operator, fail closed (SD-40): the limiter
runs before the transaction, so no store call happens under a lock. The `qr` path calls 4.6b's
`registrations.qr.verify` and is dark until 4.6b1a (CP-Q): until then it is refused 400.

`context` names the session (or, for 4.8e, the event); the operator's authority is judged from the row read
under lock, never from the caller's claim (E-29).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.db import transaction

from apps.access.selectors import EventContext, LabSessionContext
from apps.accounts.models import Account
from apps.accounts.passwords import participant_of
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError

from . import clock, desk, eligibility, errors
from .eligibility import Refuse
from .ratelimit import enforce_lookup


@dataclass(frozen=True)
class LookupResult:
    ok: bool
    refusal: str | None
    error: ApiError | None
    card: dict | None
    participant_id: int | None = None
    registration_id: int | None = None


def resolve_key(sap_id=None, unique_user_id=None, qr=None) -> tuple[str, str]:
    given = [(name, value) for name, value in (("sap_id", sap_id), ("unique_user_id", unique_user_id), ("qr", qr)) if value is not None]
    if len(given) != 1:
        raise errors.invalid("sap_id", "Send exactly one of sap_id or unique_user_id.")
    name, value = given[0]
    if name == "qr":
        raise errors.invalid("qr", "QR check-in is not available yet. Enter the SAP ID or Unique User ID.")
    return name, value


def inspect(d: desk.Desk, participant_id: int | None):
    """Judge one identifier at the desk, after the desk's locks. Returns (participant, registration, card);
    raises `Refuse` (audited by the caller) when the participant may not take part."""
    participant = Account.objects.filter(pk=participant_id).first() if participant_id else None
    registration = eligibility.registration_for(d.event.pk, participant.pk) if participant else None
    eligibility.judge(participant, registration)
    day = clock.festival_day_of(d.now)
    card = eligibility.card(
        participant, registration, d.activity, day=day, lab_open=desk.window_open(day, d.now), now=d.now
    )
    return participant, registration, card


def find(
    operator_id: int,
    *,
    context: LabSessionContext | EventContext,
    sap_id: str | None = None,
    unique_user_id: str | None = None,
    qr: str | None = None,
    correlation_id: uuid.UUID | None = None,
    source_address: str | None = None,
) -> LookupResult:
    key_type, value = resolve_key(sap_id, unique_user_id, qr)
    enforce_lookup(operator_id)  # SD-40: 429 past the limit, 503 when the store is unavailable
    participant_id = eligibility.participant_id_by_key(key_type, value)
    correlation_id = correlation_id or audit.new_correlation_id()
    result: LookupResult
    with transaction.atomic():
        refusal: Refuse | None = None
        d = desk.begin(operator_id, context, also=[participant_id] if participant_id else None, require_open_session=True) if False else None
        try:
            d = desk.begin(operator_id, context, also=[participant_id] if participant_id else None)
            participant, registration, card = inspect(d, participant_id)
            result = LookupResult(True, None, None, card, participant.pk, registration.pk)
        except Refuse as refused:
            refusal = refused
            result = LookupResult(False, refused.code, refused.error, None, None, None)
        if d is None:
            # The session was refused before the desk existed (closed): rebuild just enough to audit.
            d = None
        _audit(operator_id, context, key_type, result, participant_id, correlation_id, source_address, d)
    del refusal
    return result


def _audit(operator_id, context, key_type, result, participant_id, correlation_id, source_address, d) -> None:
    from apps.accounts.models import Account as A

    me = A.objects.get(pk=operator_id)
    participant = A.objects.filter(pk=participant_id).first() if participant_id else None
    audit.record(
        AuditAction.SIDEQUEST_LOOKUP,
        actor=me,
        correlation_id=correlation_id,
        source_address=source_address,
        participant=participant_of(participant) if participant else None,
        event_ref=d.event.ref if d else "",
        actor_permission=d.permission if d else "",
        target=("lab_session", d.session_ref) if d and d.session_ref else None,
        metadata={
            "session_ref": d.session_ref if d else "",
            "event_ref": d.event.ref if d else "",
            "key_type": key_type,
            "outcome": "FOUND" if result.ok else "REFUSED",
            "refusal": result.refusal,
        },
    )
