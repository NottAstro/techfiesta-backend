# ruff: noqa: E501  (long docstrings and fixed SQL text)
"""`topups_verify` (TU-20; plan section 7; 4.11a1a ships checks 1, 2, 4 and 8): each finds a planted row."""

from __future__ import annotations

import io
import uuid

import pytest
from django.core.management import CommandError, call_command
from django.db import transaction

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
