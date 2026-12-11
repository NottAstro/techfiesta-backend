# ruff: noqa: E501, S608  (long fixed SQL text and statements)
"""What the database proves about top-ups (plan sections 3 and 4; FR-TOP-11, TU-3, TU-5, TU-6; TD-41 (a))."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.db import connection, transaction
from django.utils import timezone

from apps.ledger import engine
from apps.notifications.models import EmailLog
from apps.payments.types import TargetType
from apps.topups import crediting
from tests.ledger.helpers import all_immediate, sqlstate
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def _mail() -> int:
    return EmailLog.objects.create(
        recipient="x@example.com", template="topup_confirmed", trigger="test", correlation_id=uuid.uuid4()
    ).pk


def _row(**overrides):
    account = overrides.pop("account", None) or tw.participant()
    return tw.raw_topup(account, **overrides)


@pytest.mark.srs("FR-TOP-11", "infrastructure", scope="infrastructure")
def test_a_well_formed_row_is_accepted():
    code, _ = _row()
    assert code is None


@pytest.mark.srs("FR-TOP-11", "infrastructure", scope="infrastructure")
@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"ref": "TX-ABCDEFGH"}, "23514"),  # topups_ref_format
        ({"ref": "TU-abcdefgh"}, "23514"),
        ({"amount_paise": 10050}, "23514"),  # not whole rupees
        ({"amount_paise": 0, "coins": 0}, "23514"),
        ({"rate_coins_per_rupee": 0, "coins": 0}, "23514"),
        ({"rate_coins_per_rupee": 20}, "23514"),  # coins != (amount / 100) * rate
        ({"coins": 999}, "23514"),
        ({"terms_version": 0}, "23514"),
        ({"expires_at": timezone.now() - timedelta(hours=1), "created_at": timezone.now()}, "23514"),
        ({"state": "AWAITING_PAYMENT", "close_reason": "EXPIRED"}, "23514"),  # topups_state_shape
        ({"state": "AWAITING_PAYMENT", "resolved_at": timezone.now()}, "23514"),
        ({"state": "UNFULFILLED", "resolved_at": timezone.now()}, "23514"),  # no reason
        ({"state": "UNFULFILLED", "close_reason": "EXPIRED"}, "23514"),  # no resolved_at
        ({"state": "UNFULFILLED", "close_reason": "BOGUS", "resolved_at": timezone.now()}, "23514"),
        ({"state": "CREDITED", "resolved_at": timezone.now()}, "23514"),  # no credit, no email
        ({"state": "PENDING"}, "23514"),  # an unknown state matches no branch
    ],
)
def test_every_check_refuses_its_bad_row(overrides, expected):
    code, _ = _row(**overrides)
    assert code == expected


@pytest.mark.srs("FR-TOP-11", "infrastructure", scope="infrastructure")
def test_the_pending_entry_is_the_payers_for_exactly_the_coins():
    account = tw.participant()
    assert _row(account=account, note_coins=999)[0] == "23503"  # topups_pending_entry_fk: amount differs
    other = tw.participant()
    with transaction.atomic():  # a note of another payer that no top-up references yet
        session = engine.lock(participants=[other.pk], actor=engine.Actor.system())
        stray = crediting.post_pending(
            session=session, payer_id=other.pk, ref="TU-STRAY000", coins=1000, correlation_id=uuid.uuid4()
        )
    assert _row(account=account, pending_entry_id=stray.id)[0] == "23503"  # not the payer's entry


@pytest.mark.srs("FR-TOP-9", "infrastructure", scope="infrastructure")
def test_a_credited_row_needs_the_credit_entry_and_the_email_and_each_is_used_once():
    tw.open_topups(10)
    client = tw.signed_in()
    first, second = tw.started(client, 10000), tw.started(client, 10000)
    tw.credit_now(first["id"])
    row = tw.topup(first["id"])
    other = tw.topup(second["id"])
    resolve = (
        "UPDATE topups_topup SET state = 'CREDITED', credit_entry_id = %s, confirmation_email_id = %s, "
        "resolved_at = statement_timestamp() WHERE id = %s"
    )
    assert sqlstate(resolve, [row.credit_entry_id, _mail(), other.pk]) == "23505"  # topups_credit_entry_key
    assert sqlstate(resolve, [row.pending_entry_id, row.confirmation_email_id, other.pk]) in (
        "23505",
        "23503",
    )


@pytest.mark.srs("FR-TOP-11", "infrastructure", scope="infrastructure")
def test_the_guard_trigger_freezes_the_money_columns_and_moves_the_state_once():
    tw.open_topups(10)
    shown = tw.started(tw.signed_in(), 10000)
    ref = shown["id"]
    for column, value in (
        ("coins", 1),
        ("amount_paise", 20000),
        ("rate_coins_per_rupee", 20),
        ("expires_at", timezone.now() + timedelta(days=1)),
        ("ref", "TU-ZZZZZZZZ"),
        ("terms_version", 2),
        ("created_at", timezone.now()),
    ):
        assert sqlstate(f"UPDATE topups_topup SET {column} = %s WHERE ref = %s", [value, ref]) == "23001", (
            column
        )
    assert sqlstate("DELETE FROM topups_topup WHERE ref = %s", [ref]) == "23001"
    all_immediate()  # TRUNCATE refuses while a deferred foreign-key check is pending
    assert sqlstate("TRUNCATE topups_topup, topups_topuppayment") == "23001"
    close = (
        "UPDATE topups_topup SET state = 'UNFULFILLED', close_reason = 'EXPIRED', "
        "resolved_at = statement_timestamp() WHERE ref = %s"
    )
    assert sqlstate(close, [ref]) is None
    assert sqlstate(close, [ref]) == "23001"  # once only
    assert (
        sqlstate(
            "UPDATE topups_topup SET state = 'AWAITING_PAYMENT', close_reason = NULL, resolved_at = NULL WHERE ref = %s",
            [ref],
        )
        == "23001"
    )


@pytest.mark.srs("FR-PAY-3", "infrastructure", scope="infrastructure")
def test_the_link_is_append_only_for_every_role_and_its_type_is_the_payments_constant():
    """Adoption M-1: the migration's CHECK carries the literal; this compares it with the constant."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'topups_topuppayment_type'"
        )
        definition = cursor.fetchone()[0]
    assert f"'{TargetType.TOPUP.value}'" in definition
    assert sqlstate("UPDATE topups_topuppayment SET target_type = target_type") in (None, "23001")
    assert sqlstate("DELETE FROM topups_topuppayment") in (None, "23001")
    all_immediate()
    assert sqlstate("TRUNCATE topups_topuppayment") == "23001"
