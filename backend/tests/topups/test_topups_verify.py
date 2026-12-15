# ruff: noqa: E501  (long docstrings and fixed SQL text)
"""`topups_verify` (TU-20; plan section 7; 4.11a1a: checks 1, 2, 4 and 8; 4.11a1b: 3 and 5 to 7): each finds a planted row."""

from __future__ import annotations

import io
import uuid
from datetime import timedelta

import pytest
from django.core.management import CommandError, call_command
from django.db import connection, transaction
from django.utils import timezone

from apps.ledger import engine
from apps.ledger.sources import Source
from apps.ledger.types import EntryType
from apps.topups import verify
from tests.ledger.helpers import all_immediate
from tests.payments.helpers import deliver
from tests.payments.schema_helpers import insert_payment
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def _credited():
    tw.open_topups(10)
    account = tw.participant()
    client = tw.signed_in(account)
    shown = tw.started(client, 10000)
    payment = tw.paying(client, shown["id"])
    assert deliver(payment).status_code == 200
    return account, client, shown, payment


@pytest.mark.srs("FR-TOP-9", "infrastructure", scope="infrastructure")
def test_a_clean_database_and_a_real_credit_verify_clean_and_the_command_exits_zero():
    _credited()
    assert verify.problems() == []
    out = io.StringIO()
    call_command("topups_verify", stdout=out)
    assert "topups_verify: OK" in out.getvalue() and "top-ups checked: 1" in out.getvalue()


@pytest.mark.srs("FR-TOP-9", "infrastructure", scope="infrastructure")
def test_check_1_a_top_up_whose_pending_note_belongs_to_another_source_is_found():
    account = tw.participant()
    code, ref = tw.raw_topup(account, note_ref="TU-NOTEREF1")
    assert code is None
    found = verify.problems()
    assert any(ref in line and "pending-note" in line for line in found), found


@pytest.mark.srs("FR-TOP-9", "infrastructure", scope="infrastructure")
def test_check_2_a_credited_top_up_whose_payment_is_not_applied_is_found():
    _, _, shown, payment = _credited()
    from django.db import connection

    all_immediate()  # an ALTER TABLE refuses while a deferred foreign-key check is pending
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE payments_payment DISABLE TRIGGER USER")
        cursor.execute(
            "UPDATE payments_payment SET applied_outcome = 'NOT_APPLIED', applied_reason = 'PLANTED' WHERE id = %s",
            [payment.pk],
        )
        cursor.execute("ALTER TABLE payments_payment ENABLE TRIGGER USER")
    found = verify.problems()
    assert any(shown["id"] in line and "CREDITED" in line for line in found)
    with pytest.raises(CommandError):
        call_command("topups_verify", stdout=io.StringIO())


@pytest.mark.srs("FR-TOP-9", "infrastructure", scope="infrastructure")
def test_check_4_a_credit_entry_with_no_credited_top_up_is_found():
    tw.open_topups(10)
    account = tw.participant()
    with transaction.atomic():
        session = engine.lock(participants=[account.pk], actor=engine.Actor.system())
        entry = session.credit(
            participant=account.pk,
            type=EntryType.TOPUP_CREDIT,
            amount=77,
            source=Source("topup", "TU-ORPHAN00"),
            correlation_id=uuid.uuid4(),
        )
    assert verify.problems() == [f"ledger entry {entry.ref}: a top-up credit entry with no CREDITED top-up"]


@pytest.mark.srs("FR-TOP-9", "infrastructure", scope="infrastructure")
def test_check_8_a_topup_payment_without_a_link_and_a_link_with_another_amount_are_found():
    tw.open_topups(10)
    account = tw.participant()
    client = tw.signed_in(account)
    shown = tw.started(client, 10000)
    row = tw.topup(shown["id"])
    unlinked = insert_payment(account.pk, target_type="TOPUP", flow="TOPUP", target_id=row.pk, amount=10000)
    from apps.payments.models import Payment

    ref = Payment.objects.get(pk=unlinked).ref
    assert verify.problems() == [f"payment {ref}: a TOPUP payment with no link row"]
    from django.db import connection

    all_immediate()
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO topups_topuppayment (topup_id, payment_id, target_type) VALUES (%s, %s, 'TOPUP')",
            [row.pk, unlinked],
        )
        cursor.execute("ALTER TABLE payments_payment DISABLE TRIGGER USER")
        cursor.execute("UPDATE payments_payment SET amount_paise = 20000 WHERE id = %s", [unlinked])
        cursor.execute("ALTER TABLE payments_payment ENABLE TRIGGER USER")
    assert verify.problems() == [f"payment {ref}: its payer or amount differs from top-up {shown['id']}"]


def _plant_payment(payment, **columns) -> None:
    """UPDATE a payment's columns with its guard triggers off (the planted-row device of check 2)."""
    names = ", ".join(f"{name} = %s" for name in columns)
    all_immediate()  # an ALTER TABLE refuses while a deferred foreign-key check is pending
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE payments_payment DISABLE TRIGGER USER")
        cursor.execute(f"UPDATE payments_payment SET {names} WHERE id = %s", [*columns.values(), payment.pk])  # noqa: S608
        cursor.execute("ALTER TABLE payments_payment ENABLE TRIGGER USER")


def _spending_closed():
    """A real SUCCESS payment that is NOT_APPLIED: the coin expiry moved earlier before the capture (ED-C10)."""
    tw.open_topups(10)
    account = tw.participant()
    client = tw.signed_in(account)
    shown = tw.started(client, 10000)
    payment = tw.paying(client, shown["id"])
    tw.set_settings(coin_expiry_at=timezone.now() - timedelta(seconds=1))
    assert deliver(payment).status_code == 200
    return shown, payment


@pytest.mark.srs("FR-TOP-9", "infrastructure", scope="infrastructure")
def test_check_3_a_real_spending_closed_capture_and_a_job_closed_top_up_verify_clean():
    shown, payment = _spending_closed()
    payment.refresh_from_db()
    assert (payment.state, payment.applied_outcome, payment.applied_reason) == (
        "SUCCESS",
        "NOT_APPLIED",
        "COIN_SPENDING_CLOSED",
    )
    # H-1: a top-up the job closed as SPENDING_CLOSED never had a SUCCESS payment; that is not a problem.
    other = tw.participant()
    code, ref = tw.raw_topup(
        other, state="UNFULFILLED", close_reason="SPENDING_CLOSED", resolved_at=timezone.now()
    )
    assert code is None, code
    assert verify.problems() == [], shown


@pytest.mark.srs("FR-TOP-9", "infrastructure", scope="infrastructure")
def test_check_3_a_not_applied_success_payment_with_another_reason_is_found():
    shown, payment = _spending_closed()
    _plant_payment(payment, applied_reason="SOME_OTHER_REASON")
    found = verify.problems()
    assert any(payment.ref in line and shown["id"] in line and "SPENDING_CLOSED" in line for line in found), (
        found
    )


@pytest.mark.srs("FR-TOP-9", "infrastructure", scope="infrastructure")
def test_check_3_a_spending_closed_top_up_whose_payment_was_applied_is_found():
    shown, payment = _spending_closed()
    _plant_payment(payment, applied_outcome="APPLIED", applied_reason="")
    found = verify.problems()
    assert any(payment.ref in line and shown["id"] in line for line in found), found


@pytest.mark.srs("FR-TOP-9", "infrastructure", scope="infrastructure")
def test_check_5_a_credited_top_up_whose_email_is_another_template_or_another_account_is_found():
    account, _, shown, _ = _credited()
    row = tw.topup(shown["id"])
    stranger = tw.participant()
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE notifications_emaillog SET account_id = %s WHERE id = %s",
            [stranger.pk, row.confirmation_email_id],
        )
    found = verify.problems()
    assert any(shown["id"] in line and "topup_confirmed email" in line for line in found), found
    with connection.cursor() as cursor:  # restored: the check passes again, then the template is wrong
        cursor.execute(
            "UPDATE notifications_emaillog SET account_id = %s WHERE id = %s",
            [account.pk, row.confirmation_email_id],
        )
    assert verify.problems() == []
    all_immediate()
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE notifications_emaillog DISABLE TRIGGER USER")
        cursor.execute(
            "UPDATE notifications_emaillog SET template = 'otp' WHERE id = %s", [row.confirmation_email_id]
        )
        cursor.execute("ALTER TABLE notifications_emaillog ENABLE TRIGGER USER")
    assert any(shown["id"] in line for line in verify.problems())


@pytest.mark.srs("FR-TOP-9", "infrastructure", scope="infrastructure")
def test_check_6_an_awaiting_top_up_long_past_its_expiry_is_a_warning_not_a_failure():
    stale_account, fresh_account = tw.participant(), tw.participant()
    now = timezone.now()
    code, stale = tw.raw_topup(
        stale_account, created_at=now - timedelta(minutes=60), expires_at=now - timedelta(minutes=11)
    )
    assert code is None, code
    code, fresh = tw.raw_topup(
        fresh_account, created_at=now - timedelta(minutes=60), expires_at=now - timedelta(minutes=5)
    )
    assert code is None, code
    lines = verify.warnings()
    assert len(lines) == 1 and stale in lines[0] and fresh not in lines[0] and lines[0].startswith("warning:")
    assert verify.problems() == []
    out = io.StringIO()
    call_command("topups_verify", stdout=out)  # exits 0 (no CommandError) and prints the warning
    assert stale in out.getvalue() and "topups_verify: OK" in out.getvalue()


@pytest.mark.srs("FR-TOP-9", "infrastructure", scope="infrastructure")
def test_check_7_a_recorded_topup_not_awaiting_outcome_is_found_and_only_by_check_7():
    shown, payment = _spending_closed()
    _plant_payment(
        payment, applied_reason="TOPUP_NOT_AWAITING"
    )  # NOT_APPLIED stays; check 3 defers to check 7
    found = verify.problems()
    assert len(found) == 1, found
    assert any(
        payment.ref in line and shown["id"] in line and "TOPUP_NOT_AWAITING" in line for line in found
    ), found


@pytest.mark.srs("FR-TOP-15", "FR-TOP-9", "infrastructure", scope="infrastructure")
def test_check_9_orphan_or_bad_evidence_topup_reversal_is_found():
    from apps.ledger import corrections
    from apps.ledger.models import LedgerEntry, ReversalRequest
    from tests.festival.fest_helpers import make_account
    from tests.ledger.helpers import Actor, cid, credit

    account, _, shown, payment = _credited()
    admin_acc = make_account("ADMIN")
    topup_row = tw.topup(shown["id"])
    credit_entry = LedgerEntry.objects.get(pk=topup_row.credit_entry_id)

    outcome = corrections.request_reversal(
        actor_id=admin_acc.pk,
        transaction_id=credit_entry.ref,
        reason="Chargeback evidence verify test",
        request_key=tw.new_key(),
        correlation_id=uuid.uuid4(),
        gateway_reason="CHARGEBACK",
        evidence_payment=payment.ref,
    )
    assert outcome.status == 201 and verify.problems() == []

    # Plant a bad evidence_ref on the APPLIED ReversalRequest (using owner trigger bypass)
    other_account = tw.participant()
    other_payment = tw.paying(
        tw.signed_in(other_account), tw.started(tw.signed_in(other_account), 10000)["id"]
    )
    all_immediate()
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE ledger_reversalrequest DISABLE TRIGGER USER")
        cursor.execute(
            "UPDATE ledger_reversalrequest SET evidence_ref = %s WHERE id = %s",
            [other_payment.ref, outcome.request.pk],
        )
        cursor.execute("ALTER TABLE ledger_reversalrequest ENABLE TRIGGER USER")
    found = verify.problems()
    assert any("lacks an APPLIED request with a linked SUCCESS payment" in line for line in found), found

    # Restore valid evidence_ref and plant an orphan TOPUP_REVERSAL against a TOPUP_CREDIT with no CREDITED top-up
    all_immediate()
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE ledger_reversalrequest DISABLE TRIGGER USER")
        cursor.execute(
            "UPDATE ledger_reversalrequest SET evidence_ref = %s WHERE id = %s",
            [payment.ref, outcome.request.pk],
        )
        cursor.execute("ALTER TABLE ledger_reversalrequest ENABLE TRIGGER USER")
    assert verify.problems() == []

    orphan_credit = credit(account, 100, EntryType.TOPUP_CREDIT)
    with transaction.atomic():
        session = engine.lock(participants=[account.pk], actor=Actor.system())
        orphan = session.reverse(
            entry_id=orphan_credit.id,
            correlation_id=cid(),
            reason="Orphan reversal",
            type=EntryType.TOPUP_REVERSAL,
        )
    assert ReversalRequest.objects.filter(applied_entry_id=orphan.id).count() == 0
    found = verify.problems()
    assert any(orphan.ref in line and "without a CREDITED top-up" in line for line in found), found
