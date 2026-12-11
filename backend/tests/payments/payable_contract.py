# ruff: noqa: S101, S608  (test assertions; fixed SQL text)
"""The payable contract suite C-1 to C-8 (adoption section 2; plan PY-24, K-1).

IMPORTABLE: every payable (the stub today, 4.6a's `REGISTRATION_ORDER` handler at its CP-3, 4.11a, 4.13)
subclasses
`PayableContract` and supplies the `world` fixture:

    class TestMyHandler(PayableContract):
        @pytest.fixture
        def world(self, ...): return MyWorld(...)

A world is any object with the attributes and methods of `World` below. The suite drives the REAL payments
core
(initiation, webhook, jobs, `close_open`) against the handler and asserts the seam's rules, so a payable that
locks a payment before `acquire()`, calls back from `close_open`, or confirms in `on_expired` fails here.

C-8 (exactly one outcome callback per payment across races) needs real concurrent connections and lives in the
race suites (`tests_committed/test_payment_races.py`, 4.6a's race 6).
"""

from __future__ import annotations

import ast
import inspect
import re
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

import pytest
from django.db import connection

from apps.payments import api, clock, jobs, payables, registry
from apps.payments.models import Payment, PaymentHistory
from apps.payments.payables import PayableMisuse, Purpose
from tests.payments.helpers import (
    capture_event,
    deliver,
    initiate,
    post,
    refresh,
    signed_in,
    started,
    webhook,
)

ALLOWED_PAYMENT_IMPORTS = {"apps.payments.api", "apps.payments.payables"}
LOCK = re.compile(r"\bFOR (NO KEY UPDATE|KEY SHARE|UPDATE|SHARE)\b( SKIP LOCKED)?", re.IGNORECASE)
FROM = re.compile(r'\bFROM\s+"?(\w+)"?', re.IGNORECASE)


class World(Protocol):
    handler: payables.Payable
    target_table: str  # the table `acquire()` locks the target row in
    handler_module: Path  # the source file of the handler (for the import guard)

    def payer(self): ...
    def target(
        self, *, amount_paise: int = 60000, deadline_in_seconds: float | None = None
    ) -> tuple[int, str]:
        """A target awaiting payment for `payer()`: (primary key, public ref)."""

    def lapse(self, target_id: int) -> None:
        """Make the target's own deadline pass (or it fail), so `quote` refuses RESERVATION_EXPIRED."""

    def mark_paid(self, target_id: int) -> None: ...
    def state_of(self, target_id: int) -> str: ...
    def callbacks(self, event: str | None = None) -> list: ...
    def link_count(self, target_id: int) -> int: ...
    def assert_link_constraints(self) -> None:
        """C-3: 23503 for a cross-order or cross-type link, 23505 for a second link to one payment, 42501 for
        an UPDATE or DELETE by the runtime role."""

    def foreign_ref(self) -> str:
        """A ref this handler must answer 404 for (another payer's, or another kind's)."""


class CapturedSql:
    """Every statement the core runs inside a block, for the lock-order proof (C-2)."""

    def __init__(self) -> None:
        self.statements: list[str] = []

    def __call__(self, execute, sql, params, many, context):
        self.statements.append(str(sql))
        return execute(sql, params, many, context)

    def locks(self, target_table: str) -> list[tuple[str, str, bool]]:
        found = []
        for statement in self.statements:
            match = LOCK.search(statement)
            if match is None:
                continue
            table = FROM.search(statement)
            kind = (
                "account"
                if table and table.group(1) == "accounts_account"
                else (
                    "payment"
                    if table and table.group(1) == "payments_payment"
                    else ("target" if table and table.group(1) == target_table else "other")
                )
            )
            found.append((kind, match.group(1).upper(), bool(match.group(2))))
        return found


def captured(fn: Callable[[], object]):
    sink = CapturedSql()
    with connection.execute_wrapper(sink):
        result = fn()
    return sink, result


def assert_lock_order(sink: CapturedSql, world, *, skip_locked: bool, first_is_account: bool = True) -> None:
    locks = sink.locks(world.target_table)
    kinds = [kind for kind, _, _ in locks]
    assert locks, "the block took no lock at all"
    if first_is_account:
        assert kinds[0] == "account", f"G1 must come first: {kinds}"
    assert "target" in kinds, f"the target was never locked: {kinds}"
    if "payment" in kinds:
        assert kinds.index("target") < kinds.index("payment"), (
            f"a payment was locked before the target: {kinds}"
        )
    for kind, mode, skipped in locks:
        if kind in ("target", "payment"):
            assert mode == "NO KEY UPDATE", f"a {kind} lock must be FOR NO KEY UPDATE, not FOR {mode}"
        if skip_locked and kind in ("account", "target", "payment"):
            assert skipped, f"a {kind} lock must be SKIP LOCKED here"


class PayableContract:
    """C-1 to C-7. Subclass and supply `world`."""

    # ---- C-1 ------------------------------------------------------------------------------------------
    def test_C1_every_seam_method_is_keyword_only_with_the_adopted_names(self, world):
        expected = {
            "resolve": ["ref", "payer_id"],
            "acquire": ["target_id", "purpose", "actor_id", "skip_locked"],
            "quote": ["lock"],
            "on_initiated": ["lock", "payment"],
            "on_success": ["lock", "payment"],
            "on_failure": ["lock", "payment"],
            "on_expired": ["lock", "payment"],
            "public_ref": ["target_id"],
        }
        for name, parameters in expected.items():
            signature = inspect.signature(getattr(world.handler, name))
            assert [p.name for p in signature.parameters.values()] == parameters, name
            assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in signature.parameters.values()), name
        close = inspect.signature(api.close_open)
        assert [p.name for p in close.parameters.values()] == [
            "lock",
            "to_state",
            "reason",
            "actor_id",
            "correlation_id",
            "skip_locked",
        ]
        assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in close.parameters.values())
        for name in ("open_payment", "succeeded_payment", "payments_for_target"):
            parameters = inspect.signature(getattr(api, name)).parameters
            assert list(parameters) == ["target_type", "target_id"]
            assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in parameters.values())

    def test_C1_the_handler_imports_only_the_two_payments_modules(self, world):
        tree = ast.parse(Path(world.handler_module).read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("apps.payments"):
                if node.module == "apps.payments":  # `from apps.payments import payables`
                    imported |= {f"apps.payments.{alias.name}" for alias in node.names}
                else:
                    imported.add(node.module)
            elif isinstance(node, ast.Import):
                imported |= {a.name for a in node.names if a.name.startswith("apps.payments")}
        assert imported <= ALLOWED_PAYMENT_IMPORTS, f"imports a payments module outside the seam: {imported}"

    def test_C1_the_view_carries_a_correlation_id_and_target_type_is_re_exported(self, world):
        import dataclasses

        from apps.payments import types

        assert payables.TargetType is types.TargetType
        assert "correlation_id" in {f.name for f in dataclasses.fields(payables.PaymentView)}

    def test_C1_every_callback_gets_the_correlation_id_of_the_transaction_that_made_the_change(
        self, world, advance, monkeypatch
    ):
        """One capture is one FR-AUD-2 correlation group: the view a callback receives names the id the core
        wrote on its own audit rows (Tx1, Tx-P and the jobs alike)."""
        from apps.audit.models import AuditLog

        seen: dict[str, object] = {}
        for method in ("on_initiated", "on_success", "on_expired"):
            original = getattr(world.handler, method)

            def spy(*, lock, payment, _o=original, _m=method):
                seen[_m] = payment.correlation_id
                return _o(lock=lock, payment=payment)

            monkeypatch.setattr(world.handler, method, spy)
        client = signed_in(world.payer())
        _, ref = world.target()
        payment = started_ref(client, world, ref)
        initiated = AuditLog.objects.get(action="payments.initiated", target_id=payment.ref)
        assert seen["on_initiated"] == initiated.correlation_id
        assert deliver(payment).status_code == 200
        changed = AuditLog.objects.get(
            action="payments.state_changed", target_id=payment.ref, new_status="SUCCESS"
        )
        assert seen["on_success"] == changed.correlation_id != initiated.correlation_id
        _, other = world.target()
        lapsing = started_ref(client, world, other)
        advance(24 * 3600)
        assert jobs.expire_due().done == 1
        expired = AuditLog.objects.get(
            action="payments.state_changed", target_id=lapsing.ref, new_status="EXPIRED"
        )
        assert seen["on_expired"] == expired.correlation_id

    def test_C1_a_second_handler_for_one_type_is_refused(self, world):
        from django.core.exceptions import ImproperlyConfigured

        with pytest.raises(ImproperlyConfigured):
            api.register(world.handler)

    # ---- C-2 ------------------------------------------------------------------------------------------
    def test_C2_initiation_locks_g1_first_and_the_target_before_any_payment(self, world):
        target_id, ref = world.target()
        client = signed_in(world.payer())
        sink, response = captured(lambda: initiate_ref(client, world, ref))
        assert response.status_code == 201, response.content
        assert_lock_order(sink, world, skip_locked=False)

    def test_C2_the_webhook_confirm_and_fail_paths_lock_in_order(self, world):
        client = signed_in(world.payer())
        _, ref = world.target()
        payment = started_ref(client, world, ref)
        sink, response = captured(lambda: deliver(payment))
        assert response.status_code == 200
        assert_lock_order(sink, world, skip_locked=False)
        _, other = world.target()
        failing = started_ref(client, world, other)
        sink, response = captured(
            lambda: webhook(capture_event(failing, event="order.failed", payment_id=None))
        )
        assert response.status_code == 200
        assert_lock_order(sink, world, skip_locked=False)

    def test_C2_the_expiry_job_skips_locked_everywhere(self, world, advance):
        client = signed_in(world.payer())
        _, ref = world.target()
        started_ref(client, world, ref)
        advance(24 * 3600)
        sink, report = captured(lambda: jobs.expire_due())
        assert report.done == 1
        assert_lock_order(sink, world, skip_locked=True)

    def test_C2_close_open_runs_under_the_callers_own_lock_and_locks_only_payments_after_it(self, world):
        client = signed_in(world.payer())
        target_id, ref = world.target()
        started_ref(client, world, ref)
        from django.db import transaction

        def close():
            with transaction.atomic():
                lock = world.handler.acquire(
                    target_id=target_id, purpose=Purpose.CLOSE, actor_id=None, skip_locked=True
                )
                import uuid

                return api.close_open(
                    lock=lock,
                    to_state="EXPIRED",
                    reason="TARGET_EXPIRED",
                    actor_id=None,
                    correlation_id=uuid.uuid4(),
                    skip_locked=True,
                )

        sink, closed = captured(close)
        assert len(closed.closed) == 1
        assert_lock_order(sink, world, skip_locked=True)

    # ---- C-3 ------------------------------------------------------------------------------------------
    def test_C3_the_link_table_proves_both_directions_and_is_append_only(self, world):
        world.assert_link_constraints()

    # ---- C-4 ------------------------------------------------------------------------------------------
    def test_C4_an_expired_or_lapsed_target_gives_409_and_writes_nothing(self, world):
        target_id, ref = world.target()
        world.lapse(target_id)
        before = (Payment.objects.count(), PaymentHistory.objects.count(), world.link_count(target_id))
        response = initiate_ref(signed_in(world.payer()), world, ref)
        assert response.status_code == 409 and response.json()["code"] == "RESERVATION_EXPIRED", (
            response.content
        )
        assert (
            Payment.objects.count(),
            PaymentHistory.objects.count(),
            world.link_count(target_id),
        ) == before

    def test_C4_a_paid_target_or_an_existing_success_gives_409_already_paid_never_a_database_error(
        self, world
    ):
        client = signed_in(world.payer())
        target_id, ref = world.target()
        payment = started_ref(client, world, ref)
        assert deliver(payment).status_code == 200
        assert refresh(payment).state == "SUCCESS"
        again = initiate_ref(client, world, ref)
        assert again.status_code == 409 and again.json()["code"] == "ORDER_ALREADY_PAID", again.content
        # a target the handler itself reports paid
        other_id, other = world.target()
        world.mark_paid(other_id)
        paid = initiate_ref(client, world, other)
        assert paid.status_code == 409 and paid.json()["code"] == "ORDER_ALREADY_PAID", paid.content

    def test_C4_a_foreign_or_other_kinds_ref_gives_404(self, world):
        response = initiate_ref(signed_in(world.payer()), world, world.foreign_ref())
        assert response.status_code == 404, response.content

    def test_C4_at_the_defaults_the_deadline_is_the_targets_own(self, world):
        client = signed_in(world.payer())
        _, ref = world.target(deadline_in_seconds=600)
        payment = started_ref(client, world, ref)
        assert payment.deadline_source == "TARGET"
        assert payment.expires_at < clock.now() + __import__("datetime").timedelta(minutes=30)

    # ---- C-5 ------------------------------------------------------------------------------------------
    @pytest.mark.parametrize("job_first", [True, False])
    def test_C5_a_late_capture_reaches_one_end_state_whichever_ran_first(self, world, advance, job_first):
        client = signed_in(world.payer())
        target_id, ref = world.target(deadline_in_seconds=600)
        payment = started_ref(client, world, ref)
        advance(3600)
        if job_first:
            assert jobs.expire_due().done == 1
        response = deliver(payment)
        assert response.status_code == 200
        payment = refresh(payment)
        assert payment.state == "EXPIRED"
        assert world.state_of(target_id) == "EXPIRED"
        assert [r.outcome for r in payment.receipts.all()] == ["LATE_CAPTURE"]
        assert world.callbacks("success") == []  # on_success never ran
        assert len(world.callbacks("expired")) == 1  # on_expired ran exactly once

    # ---- C-6 (a payable that is not ready: supply `world_not_ready`) ------------------------------------
    def test_C6_before_the_payable_is_ready_a_capture_in_time_answers_503_and_commits_nothing(
        self, request, advance
    ):
        world = request.getfixturevalue("world_not_ready")
        client = signed_in(world.payer())
        _, ref = world.target()
        payment = started_ref(client, world, ref)
        response = deliver(payment)
        assert response.status_code == 503 and response["Retry-After"]
        payment = refresh(payment)
        assert payment.state == "PENDING"
        assert [r.outcome for r in payment.receipts.all()] == ["RECEIVED"]  # stays for the gateway's retry
        assert world.callbacks() == []

    # ---- C-7 ------------------------------------------------------------------------------------------
    def test_C7_close_open_calls_no_handler_and_reports_a_success_it_finds(self, world):
        import uuid

        from django.db import transaction

        client = signed_in(world.payer())
        target_id, ref = world.target()
        started_ref(client, world, ref)
        with transaction.atomic():
            lock = world.handler.acquire(
                target_id=target_id, purpose=Purpose.CLOSE, actor_id=None, skip_locked=False
            )
            closed = api.close_open(
                lock=lock,
                to_state="CANCELLED",
                reason="TARGET_CLOSED",
                actor_id=None,
                correlation_id=uuid.uuid4(),
                skip_locked=False,
            )
        assert [p.state for p in closed.closed] == ["CANCELLED"] and closed.succeeded is None
        assert world.callbacks() == []  # no callback came back

    def test_C7_a_stale_or_wrong_lock_is_misuse(self, world):
        import uuid

        from django.db import transaction

        target_id, _ = world.target()
        with transaction.atomic():
            lock = world.handler.acquire(
                target_id=target_id, purpose=Purpose.CLOSE, actor_id=None, skip_locked=False
            )
        with pytest.raises(PayableMisuse), transaction.atomic():
            api.close_open(
                lock=lock,
                to_state="EXPIRED",
                reason="TARGET_EXPIRED",
                actor_id=None,
                correlation_id=uuid.uuid4(),
                skip_locked=False,
            )  # the block that took the lock has ended
        with transaction.atomic():
            wrong = world.handler.acquire(
                target_id=target_id, purpose=Purpose.INITIATE, actor_id=None, skip_locked=False
            )
            with pytest.raises(PayableMisuse):
                api.close_open(
                    lock=wrong,
                    to_state="EXPIRED",
                    reason="TARGET_EXPIRED",
                    actor_id=None,
                    correlation_id=uuid.uuid4(),
                    skip_locked=False,
                )  # taken for INITIATE, not CLOSE
            with pytest.raises(PayableMisuse):
                api.close_open(
                    lock=payables.TargetLock(
                        target_type=wrong.target_type,
                        target_id=wrong.target_id,
                        payer_id=wrong.payer_id,
                        purpose=Purpose.CLOSE,
                        path=wrong.path,
                    ),
                    to_state="EXPIRED",
                    reason="TARGET_EXPIRED",
                    actor_id=None,
                    correlation_id=uuid.uuid4(),
                    skip_locked=False,
                )  # a lock built by hand, never issued by target_locked()
        assert registry.get(world.handler.target_type) is world.handler


def initiate_ref(client, world, ref: str, **kwargs):
    from tests.payments.helpers import new_key

    return post(
        client,
        "/api/payments/initiate",
        {"target_type": world.handler.target_type, "target_id": ref},
        HTTP_IDEMPOTENCY_KEY=kwargs.get("key") or new_key(),
    )


def started_ref(client, world, ref: str) -> Payment:
    response = initiate_ref(client, world, ref)
    assert response.status_code == 201, response.content
    return Payment.objects.get(ref=response.json()["payment"]["id"])


# keep the unused helpers importable for payable test modules
__all__ = ["PayableContract", "World", "captured", "initiate", "started", "initiate_ref", "started_ref"]
