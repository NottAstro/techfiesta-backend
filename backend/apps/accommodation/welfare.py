"""Welfare declarations (ED-33, owner ACC-2): medical information, accessibility requirements and an
emergency contact and the city each person travels from, REQUIRED for every occupant of a booking.

* Stored in `OccupantWelfare`: a separate, purgeable table (never on the profile, never append-only).
* Entered by the applicant for every occupant at submission, with an attestation that each named person agreed
  (the applicant must tick it) and the accepted version of the purpose disclosure. Each occupant can read and
  correct their own declaration until the stay ends; a correction is audited.
* Read by an Admin only: one application (`read_for_admin`), one person (`lookup_one_person`) or, since
  4.13d (owner decision D5), the offline emergency sheet (`emergency_rows`); every read is audited. It is
  in no list, no email, no log line, no warden export and no audit metadata (an AST test and a
  planted-value sweep prove it).
* Purged by `purge_due` after `welfare_retention_days` past the covered period's end, one audit row per
  application (counts only).
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from datetime import date, timedelta
from typing import Any

from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Now
from django.utils import timezone

from apps.accounts.models import Account
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict

from . import locks
from .errors import conflict, invalid_many, not_found
from .models import Application, Occupant, OccupantWelfare, Settings, WelfareAccessNote
from .texts import WELFARE_NOTICE_VERSION

PHONE = re.compile(r"^[6-9][0-9]{9}\Z")
STATUSES = ("NONE", "DECLARED")
DECLARATION_KEYS = frozenset({"medical", "accessibility", "emergency_contact", "travelling_from"})
PART_KEYS = frozenset({"status", "description"})
CONTACT_KEYS = frozenset({"name", "relationship", "phone"})
MAX_DESCRIPTION = 500


def normalise_phone(raw: object) -> str | None:
    """An Indian mobile after removing spaces, hyphens and a leading +91: ten digits starting 6 to 9."""
    if not isinstance(raw, str) or len(raw) > 20:
        return None
    text = re.sub(r"[ \-]", "", raw)
    if text.startswith("+91"):
        text = text[3:]
    return text if PHONE.fullmatch(text) else None


def _own_digits(account: Account) -> str:
    return re.sub(r"\D", "", account.mobile or "")[-10:]


def _text(value: object, low: int, high: int) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    if not low <= len(stripped) <= high or any(unicodedata.category(ch).startswith("C") for ch in stripped):
        return None
    return stripped


def _part(raw: object, path: str, errors: dict[str, str]) -> tuple[str, str | None]:
    if not isinstance(raw, dict) or set(raw) - PART_KEYS or "status" not in raw:
        errors[path] = "Send {status, description}."
        return "NONE", None
    status = raw.get("status")
    description = raw.get("description")
    if status not in STATUSES:
        errors[f"{path}.status"] = "Choose NONE or DECLARED."
        return "NONE", None
    if status == "NONE":
        if description not in (None, ""):
            errors[f"{path}.description"] = "Leave this empty when the answer is NONE."
        return "NONE", None
    text = _text(description, 1, MAX_DESCRIPTION)
    if text is None:
        errors[f"{path}.description"] = f"Describe it in 1 to {MAX_DESCRIPTION} characters."
        return "DECLARED", None
    return "DECLARED", text


def parse_declaration(
    raw: object, path: str, errors: dict[str, str], *, own_mobile: str
) -> dict[str, Any] | None:
    """One occupant's declaration, every part required; refusals are added to `errors` keyed by payload path
    and the value is never echoed."""
    before = len(errors)
    if not isinstance(raw, dict) or set(raw) - DECLARATION_KEYS or DECLARATION_KEYS - set(raw):
        errors[path] = "Send medical, accessibility, emergency_contact and travelling_from."
        return None
    medical = _part(raw["medical"], f"{path}.medical", errors)
    access = _part(raw["accessibility"], f"{path}.accessibility", errors)
    city = _text(raw["travelling_from"], 2, 100)
    if city is None:
        errors[f"{path}.travelling_from"] = "2 to 100 characters."
    contact = raw["emergency_contact"]
    name = relation = phone = None
    if not isinstance(contact, dict) or set(contact) != CONTACT_KEYS:
        errors[f"{path}.emergency_contact"] = "Send name, relationship and phone."
    else:
        name = _text(contact["name"], 2, 100)
        relation = _text(contact["relationship"], 1, 50)
        phone = normalise_phone(contact["phone"])
        if name is None:
            errors[f"{path}.emergency_contact.name"] = "2 to 100 characters."
        if relation is None:
            errors[f"{path}.emergency_contact.relationship"] = "1 to 50 characters."
        if phone is None:
            errors[f"{path}.emergency_contact.phone"] = "An Indian mobile number: 10 digits starting 6 to 9."
        elif own_mobile and phone == own_mobile:
            errors[f"{path}.emergency_contact.phone"] = "Give someone else's number, not the person's own."
    if len(errors) > before:
        return None
    return {
        "medical_status": medical[0],
        "medical_description": medical[1],
        "accessibility_status": access[0],
        "accessibility_description": access[1],
        "contact_name": name,
        "contact_relationship": relation,
        "contact_phone": phone,
        "travelling_from": city,
    }


def parse_all(raw: object, *, count: int, applicant: Account) -> list[dict[str, Any]]:
    """The submission's `welfare` list: exactly one declaration per person, applicant first.

    Security review M-1: the "not the person's own number" rule applies to the applicant's OWN row only. A
    named person's registered mobile is never compared (a refusal would confirm it), and the whole
    list is checked BEFORE any named person is resolved, so no welfare error can tell a person who exists and
    is eligible from one who cannot be added."""
    errors: dict[str, str] = {}
    if not isinstance(raw, list) or len(raw) != count:
        raise invalid_many({"welfare": "Send one declaration for each person, you first."})
    parsed = [
        parse_declaration(
            item, f"welfare[{index}]", errors, own_mobile=_own_digits(applicant) if index == 0 else ""
        )
        for index, item in enumerate(raw)
    ]
    if errors:
        raise invalid_many(errors)
    return [p for p in parsed if p is not None]


def create_rows(
    occupants: list[Occupant], declarations: list[dict[str, Any]], *, applicant: Account, notice_version: int
) -> None:
    now = timezone.now()
    for occupant, values in zip(occupants, declarations, strict=True):
        OccupantWelfare.objects.create(
            occupant=occupant,
            notice_version=notice_version,
            attested_by=applicant,
            attested_at=now,
            entered_by=applicant,
            **values,
        )


def _view(row: OccupantWelfare) -> dict[str, Any]:
    return {
        "medical": {"status": row.medical_status, "description": row.medical_description},
        "accessibility": {"status": row.accessibility_status, "description": row.accessibility_description},
        "emergency_contact": {
            "name": row.contact_name,
            "relationship": row.contact_relationship,
            "phone": row.contact_phone,
        },
        "travelling_from": row.travelling_from,
    }


def emergency_rows(states: tuple[str, ...], *, today: date) -> list[OccupantWelfare]:
    """Every unpurged declaration of an application in `states` whose stay has not ended (departure `today` or
    later), for the Admin's offline emergency sheet (the only bulk read; the caller audits it before anything
    is released)."""
    return list(
        OccupantWelfare.objects.filter(
            occupant__application__state__in=states, occupant__application__departure_date__gte=today
        ).select_related(
            "occupant",
            "occupant__account",
            "occupant__application",
            "occupant__application__gender",
        )
    )


def keep_note(entry, note: str) -> None:
    """Store the free-text note beside, not in, the append-only audit row (security review M-4)."""
    if note:
        WelfareAccessNote.objects.create(audit_id=entry.audit_id, note=note)


def read_for_admin(
    *, actor: Account, ref: str, purpose: str, note: str, correlation_id: uuid.UUID
) -> list[dict[str, Any]]:
    """An Admin read of one application's welfare data. Audited in the same transaction as the read with ids,
    the purpose and the note (audit text); never a welfare value."""
    with transaction.atomic():
        application = Application.objects.filter(ref=ref).first()
        if application is None:
            raise not_found()
        rows = list(
            OccupantWelfare.objects.filter(occupant__application=application)
            .select_related("occupant")
            .order_by("occupant__position")
        )
        entry = audit.record(
            AuditAction.ACCOMMODATION_WELFARE_VIEWED,
            actor=actor,
            correlation_id=correlation_id,
            target=("accommodation_application", ref),
            metadata={"accounts": [row.occupant.account_id for row in rows], "purpose": purpose},
        )
        keep_note(entry, note)
        return [{"account_id": row.occupant.account_id, **_view(row)} for row in rows]


def lookup_one_person(
    *, actor: Account, uid: str, purpose: str, note: str, correlation_id: uuid.UUID
) -> list[dict[str, Any]]:
    """Emergency retrieval: ONE person's current declaration(s), from their active applications only (no list,
    no export). Audited like every welfare read."""
    with transaction.atomic():
        subject = Account.objects.filter(unique_user_id=uid, role="PARTICIPANT").first()
        if subject is None:
            raise not_found("There is no such participant.")
        rows = list(
            OccupantWelfare.objects.filter(
                occupant__account=subject,
                occupant__released_at__isnull=True,
                occupant__application__state__in=["SUBMITTED", "PAID", "CONFIRMED", "COMPLETED"],
            )
            .select_related("occupant", "occupant__application")
            .order_by("-occupant__application__created_at")
        )
        entry = audit.record(
            AuditAction.ACCOMMODATION_WELFARE_VIEWED,
            actor=actor,
            correlation_id=correlation_id,
            participant=subject,
            target=("accommodation_welfare_lookup", str(subject.pk)),
            metadata={"accounts": [subject.pk], "purpose": purpose, "lookup": True},
        )
        keep_note(entry, note)
        return [
            {
                "application_ref": row.occupant.application.ref,
                "application_state": row.occupant.application.state,
                "account_id": subject.pk,
                **_view(row),
            }
            for row in rows
        ]


def record_disclosure(
    *, actor: Account, uid: str, purpose: str, disclosed_to: str, note: str, correlation_id: uuid.UUID
) -> None:
    """Audit-only note that an Admin shared information outside the system (for example with a Hostel Warden).
    The row holds the actor, the subject's id, the purpose and the free-text recipient: nothing sensitive."""
    with transaction.atomic():
        subject = Account.objects.filter(unique_user_id=uid, role="PARTICIPANT").first()
        if subject is None:
            raise not_found("There is no such participant.")
        entry = audit.record(
            AuditAction.ACCOMMODATION_WELFARE_DISCLOSED,
            actor=actor,
            correlation_id=correlation_id,
            participant=subject,
            target=("accommodation_welfare_disclosure", str(subject.pk)),
            metadata={"purpose": purpose, "disclosed_to": disclosed_to},
        )
        keep_note(entry, note)


def own_declaration(*, account: Account, ref: str) -> dict[str, Any] | None:
    row = (
        OccupantWelfare.objects.filter(occupant__application__ref=ref, occupant__account=account)
        .select_related("occupant")
        .first()
    )
    return _view(row) if row else None


def correct_own(
    *, account: Account, ref: str, raw: object, today: date | None = None, correlation_id: uuid.UUID
) -> dict[str, Any]:
    """An occupant corrects their own declaration until the stay ends (departure date). Audited, ids only."""
    errors: dict[str, str] = {}
    values = parse_declaration(raw, "welfare", errors, own_mobile=_own_digits(account))
    if errors or values is None:
        raise invalid_many(errors)

    def attempt() -> dict[str, Any]:
        with transaction.atomic():
            locks.lock_accounts([account.pk])  # G1
            row = (
                OccupantWelfare.objects.select_for_update(of=("self",), no_key=True)
                .filter(occupant__application__ref=ref, occupant__account=account)
                .select_related("occupant", "occupant__application")
                .first()
            )
            if row is None:
                raise not_found("There is no declaration of yours on this application.")
            application = row.occupant.application
            if (
                row.occupant.released_at is not None
                or (today or timezone.localdate()) > application.departure_date
            ):
                raise conflict("state", "This declaration can no longer be changed.")
            for key, value in values.items():
                setattr(row, key, value)
            row.entered_by = account
            row.save()
            OccupantWelfare.objects.filter(pk=row.pk).update(updated_at=Now())
            audit.record(
                AuditAction.ACCOMMODATION_WELFARE_CORRECTED,
                actor=account,
                correlation_id=correlation_id,
                participant=account,
                target=("accommodation_application", ref),
                metadata={"occupant": row.occupant.pk},
            )
            return _view(row)

    return retry_on_conflict(attempt)


def purge_due(*, today: date | None = None, limit: int = 200) -> int:
    """Delete the welfare rows of applications whose covered period ended `welfare_retention_days` ago or
    more. One transaction and one audit row (counts only) per application; returns the rows deleted. Nothing
    is purged while the retention period is unset (fail closed: keep, and BOOKING cannot open without it)."""
    row = Settings.objects.get(pk=1)
    if row.welfare_retention_days is None:
        return 0
    cutoff = (today or timezone.localdate()) - timedelta(days=row.welfare_retention_days)
    due = list(
        Application.objects.filter(covered_last_night__lt=cutoff, occupants__welfare__isnull=False)
        .distinct()
        .order_by("id")
        .values_list("pk", flat=True)[:limit]
    )
    total = 0
    for pk in due:
        with transaction.atomic():
            application = Application.objects.get(pk=pk)
            count, _ = OccupantWelfare.objects.filter(occupant__application_id=pk).delete()
            if count:
                audit.record(
                    AuditAction.ACCOMMODATION_WELFARE_PURGED,
                    actor=audit.SYSTEM,
                    correlation_id=audit.new_correlation_id(),
                    target=("accommodation_application", application.ref),
                    metadata={"rows": count, "retention_days": row.welfare_retention_days},
                )
                total += count
    purge_access_notes(retention_days=row.welfare_retention_days)
    return total + purge_hostel_requests(today=today, limit=limit, retention_days=row.welfare_retention_days)


def purge_access_notes(*, retention_days: int) -> int:
    """Delete the free-text access notes older than the welfare retention period (security review M-4)."""
    cutoff = timezone.now() - timedelta(days=retention_days)
    return WelfareAccessNote.objects.filter(created_at__lt=cutoff).delete()[0]


def purge_hostel_requests(*, today: date | None, limit: int, retention_days: int) -> int:
    """CADO-06: PR #4's hostel requests carry the same sensitive text, so the same retention applies. After
    the stay's end plus `retention_days` the text fields are blanked and one audit row (ids and the retention
    only) is written for each. The request, its dates and its decision stay. Returns the rows blanked."""
    from .models import HostelRequest

    cutoff = (today or timezone.localdate()) - timedelta(days=retention_days)
    # Security review M-3 (ED-36): the request's gender is blanked with the rest. `decision_note` is kept:
    # it is the staff reason the participant was shown, not welfare data. The travel city is personal data too
    # (security review I-1).
    fields = (
        "gender",
        "medical",
        "accessibility",
        "emergency_name",
        "emergency_relation",
        "emergency_phone",
        "travelling_from",
    )
    holding = ~(
        Q(gender="")
        & Q(medical="")
        & Q(accessibility="")
        & Q(emergency_name="")
        & Q(emergency_relation="")
        & Q(emergency_phone="")
        & Q(travelling_from="")
    )
    ids = list(
        HostelRequest.objects.filter(holding, check_out__lt=cutoff)
        .order_by("id")
        .values_list("pk", flat=True)[:limit]
    )
    blanked = 0
    for pk in ids:
        with transaction.atomic():
            request = HostelRequest.objects.select_related("account").filter(pk=pk).first()
            if request is None:
                continue
            HostelRequest.objects.filter(pk=pk).update(**dict.fromkeys(fields, ""))
            audit.record(
                AuditAction.ACCOMMODATION_WELFARE_PURGED,
                actor=audit.SYSTEM,
                correlation_id=audit.new_correlation_id(),
                participant=request.account,
                target=("hostel_request", str(pk)),
                metadata={"rows": 1, "retention_days": retention_days},
            )
            blanked += 1
    return blanked


__all__ = ["WELFARE_NOTICE_VERSION"]
