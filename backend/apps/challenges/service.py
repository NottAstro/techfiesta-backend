"""Challenge pool writes (slice 4.9a; SRS §8.2 to §8.4, §15.4a; FR-CHL-1 to 7f).

One transaction per operation. Lock order: G1 the acting account `FOR SHARE`, then G12 the pool row
`FOR NO KEY UPDATE`; every change to a pool or one of its definitions is made under that row lock and
raises `ChallengePool.version`. A caller sends the version it last read, so Admin cannot approve terms it has
not seen. A change to an APPROVED or ACTIVE pool returns it to PENDING_APPROVAL in the same transaction
(FR-CHL-7b, extended to every participant-facing term: plan CL-04)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from django.db import IntegrityError, transaction

from apps.accounts.integrity import constraint_name
from apps.accounts.models import Account, Role
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError
from apps.events import eligibility as event_eligibility
from apps.events import locks as event_locks
from apps.events.models import FeeType, RegisterableEvent
from apps.events.scope import lock_actor
from apps.festival.models import FestivalDay
from apps.festival.registry import ValueProblems
from apps.sidequest import clock
from apps.sidequest import validation as v
from apps.sidequest.errors import conflict, invalid, invalid_many, not_found

from . import refs
from .models import (
    APPROVED_STATES,
    ChallengeDefinition,
    ChallengePool,
    ChallengePoolVersion,
    PoolState,
    VerificationMethod,
)

AUTHOR_ROLES = frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.COIN_MANAGER})
APPROVE_ROLES = frozenset({Role.ADMIN})
ACTIVATE_ROLES = frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER})

MAX_DEFINITIONS = 50
MAX_OFFSET_MINUTES = 31 * 24 * 60
MAX_COINS = 1_000_000
_UNCHANGED = object()  # no new day was sent; `None` was sent and is refused

POOL_FIELDS = frozenset({"name", "festival_day"})
DEFINITION_REQUIRED = (
    "name",
    "description",
    "failure_conditions",
    "acceptance_offset_minutes",
    "completion_offset_minutes",
    "verification_method",
    "reward_coins",
)
DEFINITION_FIELDS = frozenset(DEFINITION_REQUIRED) | {
    "eligibility_rules",
    "required_event_id",
    "requires_registration",
    "requires_payment",
    "requires_evidence",
    "is_free",
    "acceptance_fee",
    "active",
}


def _stale():
    return conflict(
        "version", "This pool changed since you loaded it. Reload and try again.", reason="STALE_VERSION"
    )


def _state_conflict(message: str):
    return conflict("state", message, reason="STATE_CHANGED")


@contextmanager
def _locked_pool(
    actor: Account, roles: frozenset[str], pool_ref: str, *, day: Any = _UNCHANGED
) -> Iterator[tuple[Account, Any]]:
    if not refs.POOL_PATTERN.fullmatch(pool_ref):
        raise not_found("There is no such challenge pool.")
    with transaction.atomic():
        me = lock_actor(actor.pk, roles=roles)
        if day is not _UNCHANGED:
            _day(day)  # G5, before the pool row
        pool = ChallengePool.objects.select_for_update(of=("self",), no_key=True).filter(ref=pool_ref).first()
        if pool is None:
            raise not_found("There is no such challenge pool.")
        yield me, pool


def _record(action: AuditAction, me: Account, pool: ChallengePool, *, cid, source, **extra) -> None:
    audit.record(
        action,
        actor=me,
        correlation_id=cid,
        source_address=source,
        target=("challenge_pool", pool.ref),
        reason=extra.pop("reason", ""),
        previous_status=extra.pop("previous", ""),
        new_status=pool.state,
        metadata={"pool_ref": pool.ref, "version": pool.version, **extra},
    )


def _day(raw: Any) -> int:
    number = v.whole("festival_day", raw, low=1, high=1000)
    # `FOR KEY SHARE` (G5), so the day cannot be removed between this check and the commit.
    if not event_locks.lock_days_key_share([number]):
        raise invalid("festival_day", "There is no such festival day.")
    return number


def _nothing_changes():
    """An edit of nothing must not take an approved pool out of use."""
    return invalid("body", "The request changes nothing.")


def _edited(pool: ChallengePool, me: Account) -> str:
    """Raise the version and, if Admin had approved the pool, return it to PENDING_APPROVAL. Returns the
    state before."""
    previous = pool.state
    if previous == PoolState.RETIRED:
        raise _state_conflict("A retired pool cannot be changed.")
    pool.version += 1
    if previous in APPROVED_STATES:
        pool.state = PoolState.PENDING_APPROVAL
        pool.submitted_by = me
        pool.submitted_at = clock.instant()
        pool.approved_by = pool.approved_at = None
        pool.activated_by = pool.activated_at = None
    return previous


# --- Pools --------------------------------------------------------------------------------------------------


def create_pool(*, actor: Account, data: dict, correlation_id: uuid.UUID, source_address=None):
    name = v.text("name", data.get("name"), high=120)
    with transaction.atomic():
        me = lock_actor(actor.pk, roles=AUTHOR_ROLES)
        day = _day(data.get("festival_day"))
        pool = _insert_with_ref(
            ChallengePool,
            "CP",
            "challenges_challengepool_ref_key",
            name=name,
            festival_day=day,
            created_by=me,
        )
        _record(
            AuditAction.CHALLENGE_POOL_CREATED,
            me,
            pool,
            cid=correlation_id,
            source=source_address,
            festival_day=day,
        )
        return pool


def _insert_with_ref(model, prefix: str, constraint: str, **values):
    for _ in range(3):
        try:
            with transaction.atomic():
                return model.objects.create(ref=refs.draw(prefix), **values)
        except IntegrityError as exc:
            if constraint_name(exc) != constraint:
                raise
    raise RuntimeError("A challenge reference could not be drawn.")


def update_pool(
    *, actor: Account, pool_ref: str, changes: dict, version: int, correlation_id, source_address=None
):
    if not changes:
        raise invalid("body", "The request changes nothing.")
    with _locked_pool(actor, AUTHOR_ROLES, pool_ref, day=changes.get("festival_day", _UNCHANGED)) as (
        me,
        pool,
    ):
        if pool.version != version:
            raise _stale()
        before = {name: getattr(pool, name) for name in changes}
        after = dict(before)
        if "name" in changes:
            after["name"] = v.text("name", changes["name"], high=120)
        if "festival_day" in changes:
            after["festival_day"] = changes["festival_day"]
        if after == before:
            raise _nothing_changes()
        previous = _edited(pool, me)
        for name, value in after.items():
            setattr(pool, name, value)
        pool.save()
        _record(
            AuditAction.CHALLENGE_POOL_EDITED,
            me,
            pool,
            cid=correlation_id,
            source=source_address,
            previous=previous,
            before=before,
            after=after,
        )
        return pool


# --- Definitions --------------------------------------------------------------------------------------------


def terms_of(definition: ChallengeDefinition) -> dict[str, Any]:
    """Every term of a definition: the audit's before and after, and the approved snapshot (FR-CHL-4)."""
    return {
        "ref": definition.ref,
        "version": definition.version,
        "name": definition.name,
        "description": definition.description,
        "failure_conditions": definition.failure_conditions,
        "eligibility_rules": definition.eligibility_rules,
        "acceptance_offset_minutes": definition.acceptance_offset_minutes,
        "completion_offset_minutes": definition.completion_offset_minutes,
        "required_event_id": definition.required_event_id,
        "requires_registration": definition.requires_registration,
        "requires_payment": definition.requires_payment,
        "requires_evidence": definition.requires_evidence,
        "verification_method": definition.verification_method,
        "is_free": definition.is_free,
        "acceptance_fee": definition.acceptance_fee,
        "reward_coins": definition.reward_coins,
        "active": definition.active,
    }


def _fee(is_free: Any, fee: Any) -> tuple[bool | None, int | None]:
    """FR-CHL-7d to 7f: whole coins; free means exactly 0; paid means more than 0. Undecided is allowed in a
    draft and blocks approval."""
    if is_free is not None:
        is_free = v.boolean("is_free", is_free)
    if fee is not None:
        fee = v.whole("acceptance_fee", fee, low=0, high=MAX_COINS)
    if is_free is True:
        if fee not in (None, 0):
            raise invalid("acceptance_fee", "A free challenge has a fee of 0.")
        return True, 0
    if is_free is False and fee == 0:
        raise invalid("acceptance_fee", "A challenge that is not free needs a fee of at least 1 coin.")
    return is_free, fee


def _eligibility(raw: Any, current: dict | None) -> dict:
    try:
        parsed = event_eligibility.parse({} if raw is None else raw, "eligibility_rules")
        before = None if current is None else event_eligibility.parse(current)
    except ValueProblems as problem:
        raise invalid_many(problem.errors) from None
    try:
        event_eligibility.validate_config(parsed, event_id=None, current=before)
    except ApiError as refused:  # the event checker names its paths `eligibility.*`
        raise invalid_many(
            {
                path.replace("eligibility", "eligibility_rules", 1): message
                for path, message in refused.errors.items()
            }
        ) from None
    return parsed.as_json()


def _apply(definition: ChallengeDefinition, changes: dict) -> None:
    """Parse `changes` onto `definition` and check the rules that tie fields together."""
    texts = {"name": 120, "description": 4000, "failure_conditions": 2000}
    for name, high in texts.items():
        if name in changes:
            setattr(definition, name, v.text(name, changes[name], high=high))
    for name in ("acceptance_offset_minutes", "completion_offset_minutes"):
        if name in changes:
            setattr(definition, name, v.whole(name, changes[name], low=1, high=MAX_OFFSET_MINUTES))
    for name in ("requires_registration", "requires_payment", "requires_evidence", "active"):
        if name in changes:
            setattr(definition, name, v.boolean(name, changes[name]))
    if "verification_method" in changes:
        definition.verification_method = v.choice(
            "verification_method", changes["verification_method"], tuple(VerificationMethod.values)
        )
    if "reward_coins" in changes:
        definition.reward_coins = v.whole("reward_coins", changes["reward_coins"], low=1, high=MAX_COINS)
    if "is_free" in changes or "acceptance_fee" in changes:
        is_free = changes.get("is_free", definition.is_free)
        # Making a challenge free, or no longer free, discards the old fee unless a new one is sent.
        fee = changes.get("acceptance_fee", None if "is_free" in changes else definition.acceptance_fee)
        definition.is_free, definition.acceptance_fee = _fee(is_free, fee)
    if "eligibility_rules" in changes or definition.eligibility_rules is None:
        definition.eligibility_rules = _eligibility(
            changes.get("eligibility_rules"), definition.eligibility_rules
        )
    if "required_event_id" in changes:
        raw = changes["required_event_id"]
        event_id = v.whole_or_null("required_event_id", raw, low=1, high=2**63 - 1)
        if event_id is not None:
            problem = _event_problem(event_id, needs_payment=False)
            if problem:
                raise invalid("required_event_id", problem)
        definition.required_event_id = event_id
    _check_consistency(definition)


def _event_problem(event_id: int, *, needs_payment: bool) -> str | None:
    event = RegisterableEvent.objects.filter(pk=event_id).first()
    if event is None:
        return "There is no such event."
    if event.archived_at is not None or event.cancelled_at is not None:
        return "This event is archived or cancelled."
    if needs_payment and event.fee_type != FeeType.PAID:
        return "A payment requirement needs a paid event."
    return None


def _check_consistency(definition: ChallengeDefinition) -> None:
    errors: dict[str, str] = {}
    if definition.completion_offset_minutes < definition.acceptance_offset_minutes:
        errors["completion_offset_minutes"] = "Cannot be earlier than the acceptance deadline."
    if definition.requires_payment and not definition.requires_registration:
        errors["requires_registration"] = "A payment requirement needs a registration requirement."
    if definition.requires_registration and definition.required_event_id is None:
        errors["required_event_id"] = "A registration requirement needs an event."
    evidence_method = definition.verification_method == VerificationMethod.EVIDENCE_REVIEWED
    if definition.requires_evidence != evidence_method:
        errors["requires_evidence"] = "Evidence is required exactly when completion is evidence-reviewed."
    if (
        definition.verification_method == VerificationMethod.AUTOMATIC
        and not definition.requires_registration
    ):
        errors["verification_method"] = "Automatic completion needs a registration or payment requirement."
    if definition.requires_payment and "required_event_id" not in errors:
        problem = _event_problem(definition.required_event_id, needs_payment=True)
        if problem:
            errors["required_event_id"] = problem
    if errors:
        raise invalid_many(errors)


def add_definition(
    *, actor: Account, pool_ref: str, data: dict, version: int, correlation_id, source_address=None
):
    missing = {name: "This field is required." for name in DEFINITION_REQUIRED if data.get(name) is None}
    if missing:
        raise invalid_many(missing)
    with _locked_pool(actor, AUTHOR_ROLES, pool_ref) as (me, pool):
        if pool.version != version:
            raise _stale()
        if pool.definitions.count() >= MAX_DEFINITIONS:
            raise invalid("body", f"A pool holds at most {MAX_DEFINITIONS} challenges.")
        definition = ChallengeDefinition(pool=pool, created_by=me, eligibility_rules=None)
        _apply(definition, data)
        previous = _edited(pool, me)
        pool.save()  # first, so the definition is written to a pool that is no longer approved
        definition = _insert_with_ref(
            ChallengeDefinition,
            "CD",
            "challenges_challengedefinition_ref_key",
            **{
                f.attname: getattr(definition, f.attname)
                for f in ChallengeDefinition._meta.concrete_fields
                if f.attname not in ("id", "ref", "created_at")
            },
        )
        _record(
            AuditAction.CHALLENGE_POOL_EDITED,
            me,
            pool,
            cid=correlation_id,
            source=source_address,
            previous=previous,
            before=None,
            after=terms_of(definition),
        )
        return pool, definition


def update_definition(
    *,
    actor: Account,
    pool_ref: str,
    definition_ref: str,
    changes: dict,
    version: int,
    correlation_id,
    source_address=None,
):
    if not changes:
        raise invalid("body", "The request changes nothing.")
    with _locked_pool(actor, AUTHOR_ROLES, pool_ref) as (me, pool):
        definition = None
        if refs.DEFINITION_PATTERN.fullmatch(definition_ref):
            definition = pool.definitions.filter(ref=definition_ref).first()
        if definition is None:
            raise not_found("There is no such challenge in this pool.")
        if pool.version != version:
            raise _stale()
        before = terms_of(definition)
        _apply(definition, changes)
        if terms_of(definition) == before:
            raise _nothing_changes()
        previous = _edited(pool, me)
        pool.save()
        definition.version += 1
        definition.save()
        _record(
            AuditAction.CHALLENGE_POOL_EDITED,
            me,
            pool,
            cid=correlation_id,
            source=source_address,
            previous=previous,
            before=before,
            after=terms_of(definition),
        )
        return pool, definition


def apply_fee(
    *, actor: Account, pool_ref: str, data: dict, version: int, correlation_id, source_address=None
):
    """FR-CHL-7 "per challenge pool": write one fee to every active challenge of the pool (plan CL-05)."""
    if data.get("is_free") is None:
        raise invalid("is_free", "Say whether the challenges are free.")
    is_free, fee = _fee(data.get("is_free"), data.get("acceptance_fee"))
    if fee is None:
        raise invalid("acceptance_fee", "Send the fee in whole coins.")
    with _locked_pool(actor, AUTHOR_ROLES, pool_ref) as (me, pool):
        if pool.version != version:
            raise _stale()
        definitions = list(pool.definitions.filter(active=True))
        if not definitions:
            raise invalid("body", "The pool has no challenges.")
        if all((d.is_free, d.acceptance_fee) == (is_free, fee) for d in definitions):
            raise _nothing_changes()
        previous = _edited(pool, me)
        pool.save()
        # A list, not keys made from references: the audit refuses a key that looks like a credential.
        before = [
            {"ref": d.ref, "is_free": d.is_free, "acceptance_fee": d.acceptance_fee} for d in definitions
        ]
        for definition in definitions:
            definition.is_free, definition.acceptance_fee = is_free, fee
            definition.version += 1
            definition.save(update_fields=["is_free", "acceptance_fee", "version"])
        _record(
            AuditAction.CHALLENGE_POOL_EDITED,
            me,
            pool,
            cid=correlation_id,
            source=source_address,
            previous=previous,
            before={"fees": before},
            after={"fees": {"is_free": is_free, "acceptance_fee": fee, "count": len(definitions)}},
        )
        return pool


# --- Approval chain -----------------------------------------------------------------------------------------


def problems_of(pool: ChallengePool, definitions: list[ChallengeDefinition]) -> dict[str, str]:
    """What stops this pool from being approved, each named by challenge (FR-CHL-7f, AT-CHL-05b)."""
    problems: dict[str, str] = {}
    if not FestivalDay.objects.filter(day_number=pool.festival_day).exists():
        problems["festival_day"] = "There is no such festival day."
    if not definitions:
        problems["definitions"] = "The pool has no challenges."
    for definition in definitions:
        key = f"definitions.{definition.ref}"
        fee = definition.acceptance_fee
        valid_fee = fee is not None and (
            (definition.is_free is True and fee == 0) or (definition.is_free is False and fee > 0)
        )
        if not valid_fee:
            problems[key] = f"“{definition.name}” needs to be marked free, or given a fee of at least 1 coin."
            continue
        if definition.required_event_id is not None:
            problem = _event_problem(definition.required_event_id, needs_payment=definition.requires_payment)
            if problem:
                problems[key] = f"“{definition.name}”: {problem}"
    return problems


def _require_approvable(pool: ChallengePool) -> list[ChallengeDefinition]:
    definitions = list(pool.definitions.filter(active=True))
    problems = problems_of(pool, definitions)
    if problems:
        raise invalid_many(problems)
    return definitions


def submit(*, actor: Account, pool_ref: str, version: int, correlation_id, source_address=None):
    with _locked_pool(actor, AUTHOR_ROLES, pool_ref) as (me, pool):
        if pool.version != version:
            raise _stale()
        if pool.state != PoolState.DRAFT:
            raise _state_conflict("Only a draft pool can be submitted.")
        if not pool.definitions.filter(active=True).exists():
            raise invalid("definitions", "The pool has no challenges.")
        pool.state = PoolState.PENDING_APPROVAL
        pool.submitted_by = me
        pool.submitted_at = clock.instant()
        pool.rejection_reason = ""
        pool.save()
        _record(
            AuditAction.CHALLENGE_POOL_SUBMITTED,
            me,
            pool,
            cid=correlation_id,
            source=source_address,
            previous=PoolState.DRAFT,
        )
        return pool


def approve(*, actor: Account, pool_ref: str, version: int, correlation_id, source_address=None):
    """The pool, its rewards and its fees, as one package (FR-CHL-7a, AT-CHL-23)."""
    with _locked_pool(actor, APPROVE_ROLES, pool_ref) as (me, pool):
        if pool.version != version:
            raise _stale()
        if pool.state != PoolState.PENDING_APPROVAL:
            raise _state_conflict("Only a pool that is waiting for approval can be approved.")
        definitions = _require_approvable(pool)
        pool.state = PoolState.APPROVED
        pool.approved_by = me
        pool.approved_at = clock.instant()
        pool.save()
        snapshot = {
            "pool": {"ref": pool.ref, "name": pool.name, "festival_day": pool.festival_day},
            "definitions": [terms_of(d) for d in definitions],
        }
        ChallengePoolVersion.objects.create(
            pool=pool, version=pool.version, snapshot=snapshot, approved_by=me, approved_at=pool.approved_at
        )
        _record(
            AuditAction.CHALLENGE_POOL_APPROVED,
            me,
            pool,
            cid=correlation_id,
            source=source_address,
            previous=PoolState.PENDING_APPROVAL,
            challenges=len(definitions),
        )
        return pool


def reject(*, actor: Account, pool_ref: str, version: int, reason: Any, correlation_id, source_address=None):
    text = v.reason_text(reason)
    with _locked_pool(actor, APPROVE_ROLES, pool_ref) as (me, pool):
        if pool.version != version:
            raise _stale()
        if pool.state != PoolState.PENDING_APPROVAL:
            raise _state_conflict("Only a pool that is waiting for approval can be rejected.")
        pool.state = PoolState.DRAFT
        pool.rejection_reason = text
        pool.save()
        _record(
            AuditAction.CHALLENGE_POOL_REJECTED,
            me,
            pool,
            cid=correlation_id,
            source=source_address,
            previous=PoolState.PENDING_APPROVAL,
            reason=text,
        )
        return pool


def activate(*, actor: Account, pool_ref: str, version: int, correlation_id, source_address=None):
    """A SideQuest Manager activates only a pool Admin has approved (§2.4)."""
    with _locked_pool(actor, ACTIVATE_ROLES, pool_ref) as (me, pool):
        if pool.version != version:
            raise _stale()
        if pool.state != PoolState.APPROVED:
            raise _state_conflict("Only an approved pool can be activated.")
        _require_approvable(pool)  # an event may have been cancelled since approval
        pool.state = PoolState.ACTIVE
        pool.activated_by = me
        pool.activated_at = clock.instant()
        try:
            with transaction.atomic():
                pool.save()
        except IntegrityError as exc:
            if constraint_name(exc) != "challenges_pool_one_active_per_day":
                raise
            raise conflict(
                "festival_day",
                "Another pool is already active for this day. Retire it first.",
                reason="ALREADY_ACTIVE",
            ) from None
        _record(
            AuditAction.CHALLENGE_POOL_ACTIVATED,
            me,
            pool,
            cid=correlation_id,
            source=source_address,
            previous=PoolState.APPROVED,
        )
        return pool


def retire(*, actor: Account, pool_ref: str, version: int, correlation_id, source_address=None):
    with _locked_pool(actor, ACTIVATE_ROLES, pool_ref) as (me, pool):
        if pool.version != version:
            raise _stale()
        if pool.state == PoolState.RETIRED:
            raise _state_conflict("This pool is already retired.")
        previous = pool.state
        pool.state = PoolState.RETIRED
        pool.retired_by = me
        pool.retired_at = clock.instant()
        pool.save()
        _record(
            AuditAction.CHALLENGE_POOL_RETIRED,
            me,
            pool,
            cid=correlation_id,
            source=source_address,
            previous=previous,
        )
        return pool
