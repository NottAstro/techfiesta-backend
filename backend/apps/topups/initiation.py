"""Top-up initiation (TU-3 to TU-8, TU-11, TU-14, TU-15, TU-21; plan section 5.3; FR-TOP-1 to 8, 22, 23).

One transaction (`engine.run`, one `atomic()`): `ledger.lock()` (G1 the payer, G3 the balance) first, then the
re-read of the payer, the idempotency record, one settings stamp, the availability and body checks, the
per-participant maximum (judged under G3, so two initiations cannot both pass), the `TOPUP_PENDING` note, the
record, the idempotency completion and the audit row. Nothing is written when anything refuses.

The rate limiter is reserved BEFORE the transaction, so no Redis call happens under a lock, and refunded only
for an idempotent replay. Keyword-only, never `**` (TD-49 (a)).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db import IntegrityError, transaction

from apps.accounts.models import AccountState, SecurityState
from apps.accounts.throttles import TOPUP_INITIATIONS, AttemptLimiter
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.festival import sales_gate
from apps.festival.registry import COIN_EXPIRY_PATTERN
from apps.idempotency import records
from apps.ledger import engine
from apps.ledger.engine import Actor, constraint_of
from apps.ledger.errors import IdempotencyMismatch
from apps.payments.payables import TargetType  # noqa: F401  (documented dependency: the payable's type)

from . import availability, crediting, refs, selectors, terms
from .constants import (
    MAX_AMOUNT_PAISE,
    MAX_COINS,
    MAX_ISO_LENGTH,
    MAX_RATE,
    MAX_REF_ATTEMPTS,
    MIN_RATE,
    PAISE_PER_RUPEE,
    TERMS_VERSION,
    ClosedBy,
    State,
)
from .errors import TopupInvariant, conflict, invalid, not_active, spending_closed
from .models import TopUp
from .serializers import topup_payload

logger = logging.getLogger(__name__)

SCOPE = "topups-initiate"
BODY_KEYS = frozenset({"amount_paise", "expected_coins", "terms_version", "terms_accepted", "coin_expiry_at"})
_REDRAW_ON = frozenset(
    {"topups_ref_key", "topups_pending_entry_key", "ledger_entry_idempotency_key", "ledger_entry_ref_key"}
)


@dataclass(frozen=True)
class Request:
    """The validated body (plan section 11)."""

    amount_paise: int
    expected_coins: int
    terms_version: int
    shown_expiry: datetime | None

    def fingerprint(self) -> str:
        return records.request_hash(
            {
                "amount_paise": self.amount_paise,
                "expected_coins": self.expected_coins,
                "terms_version": self.terms_version,
                "coin_expiry_at": None if self.shown_expiry is None else self.shown_expiry.isoformat(),
            }
        )


@dataclass(frozen=True)
class Outcome:
    body: dict  # {"topup": {...}}
    replayed: bool
    status: int = 201


class _Restart(Exception):
    """The idempotency claim lost a race the pre-check missed: roll back and read the winner."""


class _Collision(Exception):
    """A reference or key already used (TU-21): draw again."""


def _int(value: object, field: str, *, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise invalid(field, "Must be a whole number.")
    if not low <= value <= high:
        raise invalid(field, f"Must be from {low} to {high}.")
    return value


def parse_request(data: object) -> Request:
    """Validate the body without touching the database (plan section 11; NUL, float, bool and oversize inputs
    are all 400). Values are never echoed back."""
    if not isinstance(data, dict):
        raise invalid("body", "Send a JSON object.")
    unknown = sorted(str(key) for key in data if key not in BODY_KEYS)
    if unknown:
        from apps.core.errors import ApiError, ErrorCode

        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            "The request is invalid.",
            status=400,
            errors={name[:64]: "Not a field of this request." for name in unknown},
        )
    missing = sorted(BODY_KEYS - set(data))
    if missing:
        from apps.core.errors import ApiError, ErrorCode

        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            "The request is invalid.",
            status=400,
            errors={name: "This field is required." for name in missing},
        )
    if data["terms_accepted"] is not True:  # AT-TOP-13: exactly JSON true
        raise invalid("terms_accepted", "You must accept the terms to buy coins.")
    amount = _int(data["amount_paise"], "amount_paise", low=PAISE_PER_RUPEE, high=MAX_AMOUNT_PAISE)
    if amount % PAISE_PER_RUPEE:
        raise invalid("amount_paise", "Top-ups are in whole rupees.")
    expected = _int(data["expected_coins"], "expected_coins", low=1, high=MAX_COINS)
    version = _int(data["terms_version"], "terms_version", low=1, high=32767)
    return Request(amount, expected, version, _parse_expiry(data["coin_expiry_at"]))


def _parse_expiry(raw: object) -> datetime | None:
    if raw is None:
        return None
    message = "Must be the coin expiry as shown (ISO 8601 with an offset), or null."
    if not isinstance(raw, str) or len(raw) > MAX_ISO_LENGTH or not COIN_EXPIRY_PATTERN.match(raw):
        raise invalid("coin_expiry_at", message)
    try:
        value = datetime.fromisoformat(raw)
    except ValueError:
        raise invalid("coin_expiry_at", message) from None
    if value.tzinfo is None or value.utcoffset() is None:
        raise invalid("coin_expiry_at", message)
    return value


def initiate(*, payer_id: int, request: Request, idempotency_key: str, correlation_id: uuid.UUID) -> Outcome:
    """Start a top-up (or replay one): 201 with the top-up and the terms acknowledged."""
    if not records.valid_key(idempotency_key):
        raise invalid("idempotency_key", "An Idempotency-Key of 8 to 64 letters, digits, - or _ is required.")
    reservation = AttemptLimiter(TOPUP_INITIATIONS).reserve(payer_id)  # 429; 503 when the store is down
    try:
        outcome = _run(payer_id, request, idempotency_key, correlation_id)
    except Exception:
        # A refusal or a failure is a counted attempt (the limit bounds hammering); only a replay refunds.
        reservation.settle()
        raise
    if outcome.replayed:
        reservation.refund()
    else:
        reservation.settle()
    return outcome


def _run(payer_id: int, request: Request, key: str, correlation_id: uuid.UUID) -> Outcome:
    for _ in range(2):
        try:
            return engine.run(lambda: _initiate(payer_id, request, key, correlation_id))
        except _Restart:
            continue
    raise conflict("idempotency_key", "A request with this Idempotency-Key is still being processed.")


def _lookup_record(*, account_id: int, key: str):
    """The idempotency pre-check; a test hook replaces it to prove the constraint path converges."""
    return records.lookup(account_id=account_id, scope=SCOPE, key=key)


def _initiate(payer_id: int, request: Request, key: str, correlation_id: uuid.UUID) -> Outcome:
    with transaction.atomic():
        session = engine.lock(participants=[payer_id], actor=Actor.system())  # G1 the payer, G3 the balance
        payer = session.accounts[payer_id]  # re-read under G1
        if payer.state != AccountState.ACTIVE or payer.security_state != SecurityState.NONE:
            raise not_active()  # FR-TOP-5
        existing = _lookup_record(account_id=payer_id, key=key)
        if existing is not None:
            return _replay(existing, request)
        sales_gate.hold_for_sale()  # FR-TOP-6c: before the stamp, so a committed close is always seen
        stamp = selectors.settings_stamp()
        instant = session.instant
        shown = availability.check(
            rate=stamp.rate,
            coin_expiry_at=stamp.coin_expiry_at,
            closed_by_admin=stamp.closed_by_admin,
            # FR-TOP-6b: no festival-wide lock, so the guard is approximate under concurrency.
            stock_guard=selectors.stock_guard(stamp.stock_guard_margin_coins),
            instant=instant,
        )
        if not shown.open:
            if shown.closed_reason is ClosedBy.SPENDING_CLOSED:
                raise spending_closed()  # B-3
            if shown.closed_reason in (ClosedBy.CLOSED_BY_ADMIN, ClosedBy.STOCK_GUARD):
                raise conflict("topups", "Top-ups are closed.")  # FR-TOP-6b, 6c: the reason is not told
            raise conflict("topups", "Top-ups are not open yet.")  # AT-TOP-01
        rate = stamp.rate
        assert rate is not None and MIN_RATE <= rate <= MAX_RATE  # noqa: S101  (availability checked it)
        _check_body(request, stamp, rate)
        _check_allowance(payer_id, request.amount_paise, stamp)
        coins = request.amount_paise // PAISE_PER_RUPEE * rate
        topup = _insert(session, payer_id, request, stamp, rate, coins, instant, correlation_id)
        body = {"topup": topup_payload(topup)}
        try:
            record = records.claim(
                account_id=payer_id,
                scope=SCOPE,
                key=key,
                request_hash=request.fingerprint(),
                resource_ref=topup.ref,
            )
        except records.KeyConflict as lost:
            raise _Restart from lost
        records.complete(record, status_code=201, response=body)
        audit.record(
            AuditAction.TOPUPS_INITIATED,
            actor=payer,
            correlation_id=correlation_id,
            participant=payer,
            target=("topup", topup.ref),
            new_status=State.AWAITING_PAYMENT.value,
            metadata={
                "topup": topup.ref,
                "amount_paise": topup.amount_paise,
                "coins": topup.coins,
                "rate_coins_per_rupee": topup.rate_coins_per_rupee,
                "settings_version": topup.settings_version_id,
                "terms_version": topup.terms_version,
                "disclosed_expiry_at": _iso(topup.disclosed_expiry_at),
                "expires_at": topup.expires_at.isoformat(),
                "pending_transaction_id": selectors.entry_ref(topup.pending_entry_id),
            },
        )
        return Outcome(body, replayed=False)


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else moment.isoformat()


def _replay(existing, request: Request) -> Outcome:
    if existing.request_hash != request.fingerprint():
        raise conflict("idempotency_key", "This Idempotency-Key was used with a different request.")
    if existing.state != records.COMPLETED or not isinstance(existing.response, dict):
        raise conflict("idempotency_key", "A request with this Idempotency-Key is still being processed.")
    return Outcome(existing.response, replayed=True, status=existing.status_code or 201)


def _check_body(request: Request, stamp: selectors.SettingsStamp, rate: int) -> None:
    """The body against the stamp (plan 5.3 step 6)."""
    if stamp.min_amount_paise is not None and request.amount_paise < stamp.min_amount_paise:
        minimum = stamp.min_amount_paise // PAISE_PER_RUPEE
        raise invalid("amount_paise", f"The smallest top-up is {minimum} rupees.")
    coins = request.amount_paise // PAISE_PER_RUPEE * rate
    if coins > MAX_COINS:
        raise invalid("amount_paise", "That amount would buy more coins than one top-up may hold.")
    if request.expected_coins != coins:
        raise conflict("expected_coins", "The rate changed; show the amount again.")
    if request.terms_version != TERMS_VERSION:
        raise conflict("terms_version", "The terms changed; show them again.")
    if request.shown_expiry != stamp.coin_expiry_at:
        raise conflict("coin_expiry_at", "The terms changed; show them again.")


def _check_allowance(payer_id: int, amount_paise: int, stamp: selectors.SettingsStamp) -> None:
    """TU-6, AT-TOP-14: credited plus awaiting (by state, no clock; adoption M-3) plus this one, judged under
    G3. The remaining allowance is named."""
    if stamp.max_total_paise is None:
        return
    committed = selectors.committed_paise(payer_id=payer_id)
    if committed + amount_paise > stamp.max_total_paise:
        left = max(0, stamp.max_total_paise - committed) // PAISE_PER_RUPEE
        raise conflict("amount_paise", f"This would pass your top-up limit. You can add {left} more rupees.")


def _insert(session, payer_id, request, stamp, rate, coins, instant, correlation_id) -> TopUp:
    window = instant + timedelta(minutes=stamp.payment_timeout_minutes)
    expires_at = window if stamp.coin_expiry_at is None else min(window, stamp.coin_expiry_at)
    for _attempt in range(MAX_REF_ATTEMPTS):
        ref = refs.new_ref()
        try:
            with transaction.atomic():  # the savepoint: a refused insert takes the note back with it
                note = crediting.post_pending(
                    session=session, payer_id=payer_id, ref=ref, coins=coins, correlation_id=correlation_id
                )
                if note.replayed:  # TU-21: never adopt an older note
                    raise _Collision
                return TopUp.objects.create(
                    ref=ref,
                    payer_id=payer_id,
                    amount_paise=request.amount_paise,
                    rate_coins_per_rupee=rate,
                    coins=coins,
                    settings_version_id=stamp.version,
                    terms_version=TERMS_VERSION,
                    disclosed_expiry_at=stamp.coin_expiry_at,
                    state=State.AWAITING_PAYMENT.value,
                    expires_at=expires_at,
                    pending_entry_id=note.id,
                    correlation_id=correlation_id,
                    created_at=instant,
                )
        except (_Collision, IdempotencyMismatch):
            continue
        except IntegrityError as exc:
            if constraint_of(exc) in _REDRAW_ON:
                continue
            raise
    raise TopupInvariant("Could not draw an unused top-up reference.")


__all__ = ["Outcome", "Request", "initiate", "parse_request", "terms"]
