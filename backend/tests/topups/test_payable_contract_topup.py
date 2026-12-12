# ruff: noqa: S101, E501  (test assertions; long docstrings and fixed SQL text)
"""The payable contract suite C-1 to C-7 against the REAL `TopupPayable` (TU-2, TU-26; adoption section 2).

C-8 (exactly one outcome callback per payment across the races) lives in `tests_committed/test_topup_races.py`.
C-6 is overridden with its reason: a top-up has no `PayableNotReady` path, the handler is complete at
registration (4.6b-4.11a adoption L-2), so a capture in time is applied, never a 503.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from django.db import connection, transaction
from django.db.models.functions import Now

from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.ledger import engine
from apps.payments import registry
from apps.payments.payables import Purpose
from apps.topups import crediting, locking, payable
from apps.topups.models import TopUp, TopUpPayment
from tests.ledger.helpers import sqlstate
from tests.payments.helpers import payer as _unused_payer  # noqa: F401  (keeps the helper import path honest)
from tests.payments.payable_contract import PayableContract
from tests.payments.schema_helpers import insert_payment
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


class TopupWorld:
    target_table = "topups_topup"
    handler_module = Path(payable.__file__)

    def __init__(self, advance, monkeypatch) -> None:
        self.handler = registry.get("TOPUP")
        assert isinstance(self.handler, payable.TopupPayable)
        self._advance = advance
        self._payer = tw.participant()
        self._client = tw.signed_in(self._payer)
        tw.open_topups(10)

    def payer(self):
        return self._payer

    def target(self, *, amount_paise: int = 60000, deadline_in_seconds: float | None = None):
        if deadline_in_seconds is not None:
            # The window is clamped by the coin expiry (B-3), so a short deadline is a near expiry.
            tw.set_settings(coin_expiry_at=tw.in_minutes(deadline_in_seconds / 60))
        try:
            shown = tw.started(self._client, amount_paise)
        finally:
            if deadline_in_seconds is not None:
                tw.set_settings(coin_expiry_at=None)
        row = TopUp.objects.get(ref=shown["id"])
        return row.pk, row.ref

    def lapse(self, target_id: int) -> None:
        self._advance(24 * 3600)  # past the top-up's own window, on both clocks

    def mark_paid(self, target_id: int) -> None:
        """A real credit (adoption L-1): the ledger entry, the email and the record, as `on_success` writes."""
        from apps.notifications.service import queue_email
        from apps.notifications.templates import Template

        with transaction.atomic():
            lock = self.handler.acquire(
                target_id=target_id, purpose=Purpose.CONFIRM, actor_id=None, skip_locked=False
            )
            session = locking.session_for(lock)
            row = TopUp.objects.get(pk=target_id)
            entry = crediting.post_credit(session=session, topup=row, correlation_id=uuid.uuid4())
            email = queue_email(
                Template.TOPUP_CONFIRMED,
                account=session.accounts[row.payer_id],
                trigger="topup_credited",
                correlation_id=uuid.uuid4(),
            )
            TopUp.objects.filter(pk=target_id).update(
                state="CREDITED", credit_entry_id=entry.id, confirmation_email_id=email.pk, resolved_at=Now()
            )

    def state_of(self, target_id: int) -> str:
        row = TopUp.objects.get(pk=target_id)
        if row.state == "CREDITED":
            return "PAID"
        if row.state == "UNFULFILLED":
            return row.close_reason
        return "AWAITING"

    def callbacks(self, event: str | None = None) -> list:
        """The callbacks that ran and were not rolled back, from the audit rows each one writes."""
        names = {
            AuditAction.TOPUPS_CREDITED: "success",
            AuditAction.TOPUPS_CLOSED: "expired",
        }
        rows = AuditLog.objects.filter(action__in=list(names)).order_by("id")
        found = [(names[AuditAction(row.action)], row.metadata["payment"]) for row in rows]
        return [item for item in found if event is None or item[0] == event]

    def link_count(self, target_id: int) -> int:
        return TopUpPayment.objects.filter(topup_id=target_id).count()

    def foreign_ref(self) -> str:
        other = tw.participant()
        return tw.started(tw.signed_in(other), 10000)["id"]

    def assert_link_constraints(self) -> None:
        first, _ = self.target()
        second, _ = self.target()
        mine = insert_payment(self._payer.pk, target_type="TOPUP", flow="TOPUP", target_id=first)
        insert = "INSERT INTO topups_topuppayment (topup_id, payment_id, target_type) VALUES (%s, %s, %s)"
        assert sqlstate(insert, [second, mine, "TOPUP"]) == "23503"  # a cross-top-up link
        assert sqlstate(insert, [first, mine, "ACCOMMODATION_APPLICATION"]) in ("23503", "23514")
        assert sqlstate(insert, [first, mine, "TOPUP"]) is None
        assert sqlstate(insert, [first, mine, "TOPUP"]) == "23505"  # a second link to one payment


class TestTopupPayable(PayableContract):
    @pytest.fixture
    def world(self, advance, monkeypatch):
        return TopupWorld(advance, monkeypatch)

    def test_C3_the_runtime_role_cannot_update_or_delete_a_link(self, world, as_runtime_role):
        first, _ = world.target()
        pid = insert_payment(world.payer().pk, target_type="TOPUP", flow="TOPUP", target_id=first)
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO topups_topuppayment (topup_id, payment_id, target_type) VALUES (%s, %s, 'TOPUP')",
                [first, pid],
            )
        with as_runtime_role():
            assert sqlstate("UPDATE topups_topuppayment SET topup_id = topup_id") == "42501"
            assert sqlstate("DELETE FROM topups_topuppayment") == "42501"

    def test_C6_before_the_payable_is_ready_a_capture_in_time_answers_503_and_commits_nothing(self, world):
        """C-6 OVERRIDDEN, with its reason (adoption L-2): the base test is for a payable that is not ready
        yet (4.6a before 4.6b), whose capture in time answers 503. A top-up has no `PayableNotReady` path: it
        is complete at registration, so the same capture is applied and credited."""
        from tests.payments.helpers import deliver, refresh
        from tests.payments.payable_contract import started_ref

        client = tw.signed_in(world.payer())
        _, ref = world.target()
        payment = started_ref(client, world, ref)
        response = deliver(payment)
        assert response.status_code == 200
        assert refresh(payment).state == "SUCCESS"
        assert world.callbacks("success") == [("success", payment.ref)]

    def test_C6_the_handler_never_raises_not_ready(self):
        import inspect

        assert "PayableNotReady" not in inspect.getsource(payable)

    def test_the_handler_is_registered_for_the_topup_target_type_only_by_ready(self):
        assert registry.get("TOPUP") is not None
        assert "TOPUP" in registry.registered()

    def test_only_a_staff_actor_of_the_admin_role_may_apply_a_missed_capture(self, world):
        """TU-18: the Admin actor path goes through `Actor.staff`, so a participant account is refused."""
        target_id, _ = world.target()
        other = tw.participant()
        with pytest.raises(Exception) as refused, transaction.atomic():
            world.handler.acquire(
                target_id=target_id, purpose=Purpose.CONFIRM, actor_id=other.pk, skip_locked=False
            )
        assert refused.value is not None
        assert engine.Actor.system().kind == "SYSTEM"
