"""Submitting an application (plan section 5.3; FR-ACM-2 to 8, 11, 12b, 12d; FR-DATA-14, FR-DATA-15).

One transaction, in the lock order of `locks.py`: G1 every account named (ascending pk, `FOR KEY SHARE`), G11a
the settings row (the capacity mutex and the decision snapshot), then the inserts. Every check that depends on
other people's rows runs UNDER G11a, because every writer of occupants and recorded genders takes it first.

The checks are separate functions (`_check_people`, `_check_capacity`) so a test can bypass one and prove that
the database layer behind it (the partial unique index, the capacity trigger, the composite gender key) still
refuses with the same answer.

ED-32: the group has one gender, declared by the applicant (or the applicant's own recorded one). A person's
recorded profile gender must equal it where one exists; a gender declared for someone else is never written to
their profile. The refusal never names the person (FR-ACM-9).

4.13d (owner, 17 December 2026): no payment and no amount. An application is complete at submission: it waits
as SUBMITTED for staff when `review_required` is on, and is CONFIRMED in the same transaction otherwise.

Idempotency-Key replay arrives with the payment seam (4.13a2, `apps.idempotency` is 4.5's): until then a
repeated submission answers `ALREADY_ACCOMMODATED`, because the first one holds the applicant.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, time, timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import Account, AccountState, Role, SecurityState
from apps.accounts.throttles import ACCOMMODATION_SUBMISSIONS, AttemptLimiter
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict
from apps.core.errors import ApiError, ErrorCode
from apps.idempotency import records
from apps.notifications.service import queue_email
from apps.notifications.templates import Template

from . import clock, configuration, genders, locks, preference, refs, welfare
from .configuration import _constraint
from .errors import InvariantBreach, coded, conflict, invalid
from .models import Application, GenderOption, Occupant, ParticipantGender, Settings
from .payable import confirm_locked
from .texts import NOTICE_VERSION
from .types import MAX_OTHERS, ApplicationState, GenderSource, IdentityKind

# Refusals recorded as `accommodation.submission_refused` after the rollback (the code only, plan 5.3 step
# 10).
_AUDITED = frozenset(
    {
        ErrorCode.VALIDATION_FAILED,
        ErrorCode.ELIGIBILITY_FAILED,
        ErrorCode.ALREADY_ACCOMMODATED,
        ErrorCode.GENDER_MIX_NOT_ALLOWED,
        ErrorCode.MEMBER_NOT_FOUND,
        ErrorCode.MEMBER_NOT_ACTIVE,
        ErrorCode.ACCOUNT_NOT_ACTIVE,
    }
)


IDEMPOTENCY_SCOPE = "accommodation-submit"


@dataclass(frozen=True)
class Submitted:
    ref: str
    application_id: int
    replayed: bool = False


@dataclass(frozen=True)
class Person:
    account: Account
    kind: str  # IdentityKind
    position: int


CANNOT_ADD = (
    "This person cannot be added to your group. Ask them to check their account and accommodation status."
)


def cannot_add(index: int, internal: ErrorCode) -> ApiError:
    """The ONE refusal for any problem with a person named in `others` (owner audit, ED-35): unknown, not
    active, not eligible, already on an application, or a gender that does not match. The answer never says
    which, so naming someone reveals nothing about them; `internal` (the real reason) reaches only the audit.
    `index` is the person's 0-based place in `others`."""
    refusal = ApiError(
        ErrorCode.VALIDATION_FAILED, CANNOT_ADD, status=409, errors={f"others[{index}]": CANNOT_ADD}
    )
    refusal.internal = internal  # type: ignore[attr-defined]
    return refusal


def _resolve(others: list[tuple[str, str]]) -> list[tuple[Account, str]]:
    """Plain resolution of each named person to an account (FR-ACM-4), participants only. Nothing locked."""
    found: list[tuple[Account, str]] = []
    for index, (kind, value) in enumerate(others, start=1):
        column = "sap_id" if kind == IdentityKind.SAP else "unique_user_id"
        account = Account.objects.filter(role=Role.PARTICIPANT, **{column: value}).first()
        if account is None or account.personal_data_purged_at is not None:  # 4.15b D-11
            raise cannot_add(index - 1, ErrorCode.MEMBER_NOT_FOUND)
        found.append((account, kind))
    return found


def _check_open(row: Settings, now) -> None:
    reason = configuration.closed_reason(row, now=now, options=configuration.active_options())
    if reason == "FULL":
        return  # reported as the capacity refusal of `_check_capacity` (AT-ACM-18)
    if reason is not None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            "Accommodation applications are not open.",
            status=409,
            errors={"accommodation": "Accommodation applications are not open.", "closed_reason": reason},
        )


def check_own_gender(applicant: Account, declared: str | None) -> None:
    """The applicant's OWN recorded gender must equal the group gender they declare (FR-ACM-7), and this runs
    BEFORE anyone named is looked at (security review H-1). Otherwise a mismatching declaration would turn the
    specific gender refusal versus the generic `cannot_add` into an oracle for a named person's gender: with
    this order, a mismatching declaration is refused the same way whoever is named."""
    if declared is None:
        return
    own = genders.recorded_gender(applicant.pk)
    if own is not None and own != declared:
        raise coded(
            ErrorCode.GENDER_MIX_NOT_ALLOWED, "gender", "An accommodation group must be single-gender."
        )


def _group_gender(applicant: Account, declared: str | None) -> str:
    if declared is not None:
        if not GenderOption.objects.filter(pk=declared, active=True).exists():
            raise invalid("gender", "Choose one of the offered gender options.")
        return declared
    own = genders.recorded_gender(applicant.pk)
    if own is None or not GenderOption.objects.filter(pk=own, active=True).exists():
        raise invalid("gender", "Choose a gender option for this group.")
    return own


def _check_eligibility(row: Settings, people: list[Person]) -> None:
    for person in people:
        if not configuration.is_eligible(person.account, row):
            if person.position > 1:
                raise cannot_add(person.position - 2, ErrorCode.ELIGIBILITY_FAILED)
            raise coded(
                ErrorCode.ELIGIBILITY_FAILED, "applicant", "You are not eligible to apply for accommodation."
            )


def _check_dates(
    row: Settings, arrival: date, departure: date, arrival_time: time, departure_time: time
) -> None:
    first, last = row.first_night, row.last_night
    if arrival < first or arrival > last:
        raise invalid("arrival_date", "Arrival must fall within the covered nights.")
    if departure < arrival:
        raise invalid("departure_date", "Departure must be after arrival.")
    if departure == arrival and departure_time <= arrival_time:
        raise invalid("departure_time", "On the same day, departure must be later than arrival.")
    if departure > last + timedelta(days=1):
        raise invalid("departure_date", "Departure must fall within the covered nights.")


def _check_people(people: list[Person], group_gender: str) -> None:
    """FR-ACM-5 and FR-ACM-7, under G11a. The partial unique index and the composite key are the database
    layer behind this check."""
    taken = set(
        Occupant.objects.filter(
            account_id__in=[p.account.pk for p in people], released_at__isnull=True
        ).values_list("account_id", flat=True)
    )
    for person in people:
        if person.account.pk in taken:
            if person.position > 1:
                raise cannot_add(person.position - 2, ErrorCode.ALREADY_ACCOMMODATED)
            raise coded(
                ErrorCode.ALREADY_ACCOMMODATED,
                "applicant",
                "You are already on an accommodation application.",
            )
    recorded = dict(
        ParticipantGender.objects.filter(account_id__in=[p.account.pk for p in people]).values_list(
            "account_id", "gender_id"
        )
    )
    for person in people[1:]:  # another person's mismatch is never named (FR-ACM-9, owner audit)
        if recorded.get(person.account.pk, group_gender) != group_gender:
            raise cannot_add(person.position - 2, ErrorCode.GENDER_MIX_NOT_ALLOWED)
    if recorded.get(people[0].account.pk, group_gender) != group_gender:  # the applicant's own: specific
        raise coded(
            ErrorCode.GENDER_MIX_NOT_ALLOWED,
            "gender",
            "An accommodation group must be single-gender.",
        )


def _check_capacity(gender: str, count: int) -> None:
    limit = GenderOption.objects.values_list("capacity", flat=True).get(pk=gender)
    if limit is None or configuration.held_places(gender) + count > limit:
        raise conflict("capacity", "There are not enough places left for this application.")


def _insert(**fields) -> Application:
    for _ in range(3):
        ref = refs.new_ref()
        try:
            with transaction.atomic():
                return Application.objects.create(ref=ref, **fields)
        except IntegrityError as exc:
            name = _constraint(exc)
            if name == "accommodation_app_ref_key":
                continue
            if name == "accommodation_capacity":
                raise conflict("capacity", "There are not enough places left for this application.") from exc
            raise
    raise InvariantBreach("Three application references collided.")


def _insert_occupants(application: Application, people: list[Person], group_gender: str) -> list[Occupant]:
    made: list[Occupant] = []
    for person in people:
        try:
            with transaction.atomic():
                occupant = Occupant.objects.create(
                    application=application,
                    account=person.account,
                    position=person.position,
                    is_applicant=person.position == 1,
                    gender_code=group_gender,
                    identity_kind=person.kind,
                )
            made.append(occupant)
        except IntegrityError as exc:
            if _constraint(exc) == "accommodation_occupant_one_active":
                if person.position > 1:
                    raise cannot_add(person.position - 2, ErrorCode.ALREADY_ACCOMMODATED) from exc
                raise coded(
                    ErrorCode.ALREADY_ACCOMMODATED, "applicant", "You are already on an application."
                ) from exc
            raise
    return made


def submit(
    *,
    applicant: Account,
    others: list[tuple[str, str]],
    gender: str | None,
    arrival: date,
    departure: date,
    arrival_time: time,
    departure_time: time,
    notice_version: int,
    welfare_raw: object,
    welfare_attested: bool,
    key: str,
    body_hash: str,
    correlation_id: uuid.UUID,
) -> Submitted:
    if len(others) > MAX_OTHERS:
        raise invalid("others", f"At most {MAX_OTHERS} other people.")
    if notice_version != NOTICE_VERSION:
        raise conflict("notice_version", "The notice changed. Reload the form and accept it again.")
    if welfare_attested is not True:
        raise invalid("welfare_attested", "Confirm that each person named agreed to share these details.")
    # R6: the limiter is consumed BEFORE the transaction (no Redis call under a lock). A refused or failed
    # submission stays counted: the limit bounds probing for who is named where.
    reservation = AttemptLimiter(ACCOMMODATION_SUBMISSIONS).reserve(applicant.pk)
    check_own_gender(applicant, gender)  # H-1: before anyone named is resolved or checked
    # M-1: every declaration is checked before anyone named is resolved
    declarations = welfare.parse_all(welfare_raw, count=1 + len(others), applicant=applicant)
    resolved = _resolve(others)
    if len({a.pk for a, _ in resolved}) != len(resolved) or any(a.pk == applicant.pk for a, _ in resolved):
        raise invalid("others", "Each person may be named once, and you are already included.")

    def attempt() -> Submitted:
        with transaction.atomic():
            ids = [applicant.pk, *(a.pk for a, _ in resolved)]
            locks.lock_accounts(ids)  # G1
            locks.lock_settings()  # G11a: the capacity mutex and the decision snapshot
            fresh = Account.objects.in_bulk(ids)
            me = fresh[applicant.pk]
            if me.state != AccountState.ACTIVE or me.security_state != SecurityState.NONE:
                raise ApiError(ErrorCode.ACCOUNT_NOT_ACTIVE, "Your account may not apply.", status=403)
            people = [Person(me, IdentityKind.SELF, 1)]
            for index, (account, kind) in enumerate(resolved, start=2):
                other = fresh[account.pk]
                if other.state != AccountState.ACTIVE:
                    raise cannot_add(index - 2, ErrorCode.MEMBER_NOT_ACTIVE)
                people.append(Person(other, kind, index))
            # FR-API-6, 4.12a H-2: the key is looked up UNDER G11a, so two requests with one key serialise.
            earlier = records.lookup(account_id=me.pk, scope=IDEMPOTENCY_SCOPE, key=key)
            if earlier is not None:
                if earlier.request_hash != body_hash:
                    raise conflict("idempotency_key", "This key was used with a different request.")
                found = Application.objects.get(ref=earlier.resource_ref)
                return Submitted(ref=found.ref, application_id=found.pk, replayed=True)
            row = Settings.objects.get(pk=1)
            now = clock.instant()
            _check_open(row, now)
            check_own_gender(me, gender)  # again under the locks: the profile may have changed meanwhile
            group_gender = _group_gender(me, gender)
            _check_eligibility(row, people)
            _check_dates(row, arrival, departure, arrival_time, departure_time)
            _check_people(people, group_gender)
            _check_capacity(group_gender, len(people))
            application = _insert(
                applicant=me,
                state=ApplicationState.SUBMITTED,
                occupant_count=len(people),
                gender_id=group_gender,
                arrival_date=arrival,
                departure_date=departure,
                arrival_time=arrival_time,
                departure_time=departure_time,
                nights=(departure - arrival).days,
                covered_first_night=row.first_night,
                covered_last_night=row.last_night,
                settings_version=row.version,
                consent_notice_version=notice_version,
                consented_at=timezone.now(),
                correlation_id=correlation_id,
            )
            occupants = _insert_occupants(application, people, group_gender)
            welfare.create_rows(occupants, declarations, applicant=me, notice_version=notice_version)
            new_profile_gender = not ParticipantGender.objects.filter(pk=me.pk).exists()
            if new_profile_gender:
                genders.record_own(account=me, code=group_gender)  # ED-32: the applicant's own only
            try:
                record = records.claim(
                    account_id=me.pk,
                    scope=IDEMPOTENCY_SCOPE,
                    key=key,
                    request_hash=body_hash,
                    resource_ref=application.ref,
                )
            except records.KeyConflict as exc:
                raise conflict("idempotency_key", "This key is already being used.") from exc
            records.complete(record, status_code=201, response={"ref": application.ref})
            preference.write(account=me, answer="YES")
            audit.record(
                AuditAction.ACCOMMODATION_SUBMITTED,
                actor=me,
                correlation_id=correlation_id,
                participant=me,
                target=("accommodation_application", application.ref),
                metadata={
                    "occupant_count": len(people),
                    "review": row.review_required,
                    "settings_version": row.version,
                    "notice_version": notice_version,
                },
            )
            if new_profile_gender:
                audit.record(
                    AuditAction.ACCOMMODATION_GENDER_RECORDED,
                    actor=me,
                    correlation_id=correlation_id,
                    participant=me,
                    target=("accommodation_application", application.ref),
                    metadata={"source": GenderSource.SELF.value},
                )
            # Whoever is named learns of it, and of what was entered for them, whether or not review is on.
            for person in people[1:]:
                queue_email(
                    Template.ACCOMMODATION_ADDED,
                    account=person.account,
                    trigger="accommodation_added",
                    correlation_id=correlation_id,
                    purpose=application.ref,
                )
            if row.review_required:
                queue_email(
                    Template.ACCOMMODATION_PAID,  # "application received" since 4.13d
                    account=me,
                    trigger="accommodation_received",
                    correlation_id=correlation_id,
                    purpose=application.ref,
                )
            else:
                confirm_locked(application, actor=None, correlation_id=correlation_id, payment_ref=None)
            return Submitted(ref=application.ref, application_id=application.pk)

    try:
        result = retry_on_conflict(attempt)
        if result.replayed:
            reservation.refund()  # a replay is not a new attempt (4.12a L-2)
        return result
    except ApiError as refusal:
        if refusal.code in _AUDITED:
            with transaction.atomic():
                audit.record(
                    AuditAction.ACCOMMODATION_SUBMISSION_REFUSED,
                    actor=applicant,
                    correlation_id=correlation_id,
                    participant=applicant,
                    # the internal code is the real reason; the response never says which (ED-35)
                    metadata={"refusal": getattr(refusal, "internal", refusal.code).value},
                )
        raise
