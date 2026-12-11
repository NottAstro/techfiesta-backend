"""The top-up audit records (TU-23; FR-AUD-1, SD-88): references, states and counts only."""

from __future__ import annotations

import json
import logging

import pytest

from apps.accounts.models import Account
from apps.audit.models import AuditLog
from tests.payments.helpers import deliver
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

PLANTED = {
    "full_name": "Zenobia Quillfeather",
    "mobile": "9876543210",
    "sap_id": "70012345678",
    "campus_other": "Quillfeather Institute of Plants",
}


def _plant(account: Account) -> None:
    for field, value in PLANTED.items():
        if hasattr(account, field):
            setattr(account, field, value)
    account.save()


def _everything(rows) -> str:
    return json.dumps(
        [
            [str(getattr(row, f.name)) for f in AuditLog._meta.get_fields() if hasattr(row, f.name)]
            for row in rows
        ],
        default=str,
    )


@pytest.mark.srs("FR-AUD-1", scope="infrastructure")
def test_the_three_actions_carry_exactly_the_planned_metadata(caplog):
    tw.open_topups(10)
    account = tw.participant()
    _plant(account)
    client = tw.signed_in(account)
    with caplog.at_level(logging.DEBUG):
        shown = tw.started(client, 50000)
        payment = tw.paying(client, shown["id"])
        assert deliver(payment).status_code == 200
        second = tw.started(client, 10000)
        late = tw.paying(client, second["id"])
        tw.set_settings(topup_coins_per_rupee=10, coin_expiry_at=None)
        from apps.topups import expiry
        from tests.topups.conftest import advance as _unused  # noqa: F401

    initiated = AuditLog.objects.get(action="topups.initiated", target_id=shown["id"])
    assert set(initiated.metadata) == {
        "topup",
        "amount_paise",
        "coins",
        "rate_coins_per_rupee",
        "settings_version",
        "terms_version",
        "disclosed_expiry_at",
        "expires_at",
        "pending_transaction_id",
    }
    assert (initiated.new_status, initiated.actor_id, initiated.participant_id) == (
        "AWAITING_PAYMENT",
        account.pk,
        account.pk,
    )
    credited = AuditLog.objects.get(action="topups.credited", target_id=shown["id"])
    assert set(credited.metadata) == {
        "topup",
        "payment",
        "transaction_id",
        "amount_paise",
        "coins",
        "rate_coins_per_rupee",
    }
    assert credited.actor_role == "SYSTEM" and credited.new_status == "CREDITED"
    assert credited.metadata["payment"] == payment.ref and credited.metadata["coins"] == 5000
    assert expiry is not None and late is not None
    for row in AuditLog.objects.filter(action__startswith="topups."):
        text = _everything([row])
        assert not any(value in text for value in PLANTED.values()), row.action
    assert not any(value in caplog.text for value in PLANTED.values())


@pytest.mark.srs("FR-AUD-1")
def test_a_closed_top_up_is_audited_with_its_reason_and_payment(advance):
    from apps.topups import expiry

    tw.open_topups(10)
    client = tw.signed_in()
    shown = tw.started(client, 10000)
    payment = tw.paying(client, shown["id"])
    advance(24 * 3600)
    assert expiry.expire_due().done == 1
    closed = AuditLog.objects.get(action="topups.closed", target_id=shown["id"])
    assert set(closed.metadata) == {"topup", "close_reason", "payment"}
    assert closed.metadata == {"topup": shown["id"], "close_reason": "EXPIRED", "payment": payment.ref}
    assert (closed.previous_status, closed.new_status, closed.actor_role) == (
        "AWAITING_PAYMENT",
        "UNFULFILLED",
        "SYSTEM",
    )
