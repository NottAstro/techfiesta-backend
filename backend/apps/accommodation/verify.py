"""`accommodation_verify`: recompute what the database cannot prove alone (plan section 7; AC-23).

The database proves a historic row's charge formula, the date window, one active application per person, one
gender per group and no overbooking. This checks the rest, from the stored rows, and reports application
references and
counts only (never a personal value):

1. occupant rows equal `occupant_count`, with one applicant at position 1 equal to `applicant_id`;
2. `released_at` is empty exactly while the application holds its places;
3. a held application's people have a profile gender equal to the group's, where they have one (ED-32);
4. the held places of each gender never exceed that gender's limit;
5. payments against states (S-11): PAID, CONFIRMED, COMPLETED and REJECTED have exactly one APPLIED SUCCESS
   payment of the applicant for the total; SUBMITTED and EXPIRED have none (an EXPIRED one may carry a
   NOT_APPLIED success, which reconciliation lists, adoption M-2); an application with no amount (4.13d)
   has no payment at all;
6. every CONFIRMED application has one confirmation email per occupant, every REJECTED one a rejection email;
7. a held application has a welfare row per occupant until its retention period has passed (ED-33);
8. job health: no unpaid hold more than 10 minutes past its end;
9. the cash record (4.13e): a record names a person of its own application and never a university participant;
   the cash the warden holds for a person (collected and not cancelled, less refunds not cancelled) is never
   below zero; a record that corrects another corrects a cancelled one of the same person.
"""

from __future__ import annotations

from datetime import timedelta

from django.db.models import Count, Sum
from django.utils import timezone

from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.notifications.models import EmailLog

from . import clock, selectors
from .models import (
    Application,
    CashEntry,
    GenderOption,
    Occupant,
    OccupantWelfare,
    ParticipantGender,
    Settings,
)
from .types import HOLDING_STATES

PAID_STATES = ("PAID", "CONFIRMED", "COMPLETED", "REJECTED")


def problems() -> list[str]:
    found: list[str] = []
    settings = Settings.objects.get(pk=1)
    today = timezone.localdate()
    now = clock.instant()
    held_states = [s.value for s in HOLDING_STATES]
    for application in Application.objects.select_related("applicant").order_by("id"):
        ref = application.ref
        occupants = list(Occupant.objects.filter(application=application).order_by("position"))
        if len(occupants) != application.occupant_count:
            found.append(f"{ref}: {len(occupants)} occupants, expected {application.occupant_count}")
        applicants = [o for o in occupants if o.is_applicant]
        if (
            len(applicants) != 1
            or applicants[0].account_id != application.applicant_id
            or applicants[0].position != 1
        ):
            found.append(f"{ref}: the applicant row is wrong")
        holding = application.state in held_states
        if any((o.released_at is None) != holding for o in occupants):
            found.append(f"{ref}: released_at disagrees with the state {application.state}")
        if holding:
            profile = dict(
                ParticipantGender.objects.filter(
                    account_id__in=[o.account_id for o in occupants]
                ).values_list("account_id", "gender_id")
            )
            if any(code != application.gender_id for code in profile.values()):
                found.append(f"{ref}: a profile gender differs from the group's")
            # 4.15b PG-26: a purged account's declaration is gone by design (only after ED-33's period, G-7).
            kept = Occupant.objects.filter(
                application=application, account__personal_data_purged_at__isnull=True
            )
            expected_rows = kept.count()
            have = OccupantWelfare.objects.filter(occupant__in=kept).count()
            retained = (
                settings.welfare_retention_days is None
                or application.covered_last_night + timedelta(days=settings.welfare_retention_days) >= today
            )
            # The retention setting can change after a purge ran; the purge's audit row is the evidence.
            purged = (
                have == 0
                and AuditLog.objects.filter(
                    action=AuditAction.ACCOMMODATION_WELFARE_PURGED.value,
                    target_type="accommodation_application",
                    target_id=ref,
                ).exists()
            )
            if retained and have != expected_rows and not purged:
                found.append(f"{ref}: {have} welfare rows for {expected_rows} occupants")
        payments = selectors.payments_of(application)
        applied = [p for p in payments if p.state == "SUCCESS" and p.applied_outcome == "APPLIED"]
        if application.total_paise is None:
            if payments:
                found.append(f"{ref}: a payment on an application that takes none")
        elif application.state in PAID_STATES:
            if len(applied) != 1:
                found.append(f"{ref}: {len(applied)} applied success payments in state {application.state}")
            elif (
                applied[0].payer_id != application.applicant_id
                or applied[0].amount_paise != application.total_paise
            ):
                found.append(f"{ref}: the payment's payer or amount differs from the application")
        elif applied:
            found.append(f"{ref}: an applied success payment in state {application.state}")
        if (
            application.state == "SUBMITTED"
            and len([p for p in payments if p.state in ("INITIATED", "PENDING")]) > 1
        ):
            found.append(f"{ref}: more than one open payment")
        if application.state in ("CONFIRMED", "COMPLETED"):
            sent = EmailLog.objects.filter(template="accommodation_confirmed", purpose=ref).count()
            if sent != application.occupant_count:
                found.append(f"{ref}: {sent} confirmation emails for {application.occupant_count} occupants")
        if (
            application.state == "REJECTED"
            and not EmailLog.objects.filter(template="accommodation_rejected", purpose=ref).exists()
        ):
            found.append(f"{ref}: no rejection email")
        if (
            application.state == "SUBMITTED"
            and application.hold_expires_at is not None
            and application.hold_expires_at < now - timedelta(minutes=10)
        ):
            found.append(f"{ref}: the hold lapsed more than 10 minutes ago and was not swept")
    for option in GenderOption.objects.order_by("code"):
        held = (
            Application.objects.filter(state__in=held_states, gender_id=option.code).aggregate(
                total=Sum("occupant_count")
            )["total"]
            or 0
        )
        if held > (option.capacity or 0):
            found.append(f"gender option {option.code}: held places {held} exceed the capacity")
    found.extend(_cash_problems())
    return found


def _cash_problems() -> list[str]:
    from . import cash

    found: list[str] = []
    held: dict[tuple[int, int], int] = {}
    entries = list(
        CashEntry.objects.select_related("application", "account", "corrects")
        .prefetch_related("events")
        .order_by("id")
    )
    occupants = set(Occupant.objects.values_list("application_id", "account_id"))
    for entry in entries:
        where = f"{entry.application.ref}: cash record {entry.ref}"
        if (entry.application_id, entry.account_id) not in occupants:
            found.append(f"{where} names a person who is not on the application")
        if entry.account.participant_type == cash.NMIMS:
            found.append(f"{where} is for a university participant")
        status = cash.status_of(entry)
        key = (entry.application_id, entry.account_id)
        if status == cash.COLLECTED and entry.kind == cash.COLLECTION:
            held[key] = held.get(key, 0) + entry.amount_paise
        elif status == cash.RECORDED and entry.kind == cash.REFUND:
            held[key] = held.get(key, 0) - entry.amount_paise
        if entry.corrects_id and (
            cash.status_of(entry.corrects) != cash.CANCELLED
            or entry.corrects.account_id != entry.account_id
            or entry.corrects.application_id != entry.application_id
        ):
            found.append(f"{where} corrects a record that is not a cancelled one of the same person")
    for (application_id, _account), total in held.items():
        if total < 0:
            ref = next(e.application.ref for e in entries if e.application_id == application_id)
            found.append(f"{ref}: the cash held for a person is below zero")
    return found


def counts() -> dict[str, int]:
    return dict(Application.objects.values_list("state").annotate(n=Count("id")))
