# ruff: noqa: E501  (long docstrings and fixed SQL text)
"""TEST-ONLY builders for the 4.11a top-up tests (a plain module: the race suite loads no app conftest).

Test modules import it absolutely (`from tests.topups.world import ...`). HTTP tests need
`pytest.mark.urls("tests.security.probe_urls")` (the topups conftest adds it).
"""

from __future__ import annotations

import itertools
import json
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.test import Client
from django.utils import timezone

from apps.accounts.models import Account, Role
from apps.festival.models import PlatformSettings
from apps.payments.models import Payment
from apps.topups.models import TopUp
from tests.festival.fest_helpers import client_for, make_account

TERMS = "/api/topups/terms"
INITIATE = "/api/topups/initiate"
PAY = "/api/payments/initiate"
_keys = itertools.count(1)


def new_key() -> str:
    return f"key-{next(_keys):06d}-{uuid.uuid4().hex[:8]}"


def participant() -> Account:
    return make_account(Role.PARTICIPANT)


def signed_in(account: Account | None = None) -> Client:
    return client_for(account or participant())


def set_settings(**values) -> None:
    """Direct settings edit for tests that are not about the settings path: no version bump, no history."""
    PlatformSettings.objects.filter(pk=1).update(**values)


def open_topups(rate: int = 10, **values) -> None:
    set_settings(topup_coins_per_rupee=rate, **values)


def post(client: Client, url: str, body: dict | None = None, **headers):
    token = client.cookies[settings.CSRF_COOKIE_NAME].value
    return client.generic(
        "POST",
        url,
        json.dumps({} if body is None else body),
        "application/json",
        HTTP_X_CSRFTOKEN=token,
        **headers,
    )


def terms_of(client: Client) -> dict:
    response = client.get(TERMS)
    assert response.status_code == 200, response.content
    return response.json()["topups"]


def body_for(client: Client, amount_paise: int, **overrides) -> dict:
    """The initiation body a well-behaved client sends: everything exactly as the terms showed it."""
    shown = terms_of(client)
    rate = shown["rate"]["coins"] if shown["rate"] else 1
    body = {
        "amount_paise": amount_paise,
        "expected_coins": amount_paise // 100 * rate,
        "terms_version": shown["terms"]["version"],
        "terms_accepted": True,
        "coin_expiry_at": shown["coin_expiry_at"],
    }
    body.update(overrides)
    return body


def initiate(client: Client, amount_paise: int = 50000, *, key: str | None = None, **overrides):
    headers = {} if key == "" else {"HTTP_IDEMPOTENCY_KEY": key or new_key()}
    return post(client, INITIATE, body_for(client, amount_paise, **overrides), **headers)


def started(client: Client, amount_paise: int = 50000, **overrides) -> dict:
    """Initiate and return the top-up object of the 201."""
    response = initiate(client, amount_paise, **overrides)
    assert response.status_code == 201, response.content
    return response.json()["topup"]


def pay(client: Client, ref: str, *, key: str | None = None):
    """Start the payment of a top-up through 4.5's route (TU-9)."""
    return post(
        client,
        PAY,
        {"target_type": "TOPUP", "target_id": ref},
        HTTP_IDEMPOTENCY_KEY=key or new_key(),
    )


def paying(client: Client, ref: str) -> Payment:
    response = pay(client, ref)
    assert response.status_code == 201, response.content
    return Payment.objects.get(ref=response.json()["payment"]["id"])


def topup(ref: str) -> TopUp:
    return TopUp.objects.get(ref=ref)


def capture(payment: Payment, **kwargs):
    from tests.payments.helpers import deliver

    return deliver(payment, **kwargs)


def in_minutes(minutes: float):
    return timezone.now() + timedelta(minutes=minutes)


def refused(response, status: int = 400, code: str = "VALIDATION_FAILED") -> dict:
    assert response.status_code == status, response.content
    body = response.json()
    assert body["ok"] is False and body["code"] == code, body
    return body


def balance_of(account: Account) -> int:
    from tests.ledger.helpers import state_of

    return state_of(account)[0]


def credit_now(ref: str) -> None:
    """Credit a top-up the way `on_success` does, in one atomic block, without a payment (for tests that need
    a CREDITED record: the cap, the schema)."""
    from django.db.models.functions import Now

    from apps.ledger import engine
    from apps.notifications.service import queue_email
    from apps.notifications.templates import Template
    from apps.topups import crediting

    row = TopUp.objects.get(ref=ref)
    with transaction.atomic():
        session = engine.lock(participants=[row.payer_id], actor=engine.Actor.system())
        entry = crediting.post_credit(session=session, topup=row, correlation_id=uuid.uuid4())
        email = queue_email(
            Template.TOPUP_CONFIRMED,
            account=session.accounts[row.payer_id],
            trigger="topup_credited",
            correlation_id=uuid.uuid4(),
        )
        TopUp.objects.filter(pk=row.pk).update(
            state="CREDITED", credit_entry_id=entry.id, confirmation_email_id=email.pk, resolved_at=Now()
        )


def raw_topup(
    account: Account, *, note_coins: int | None = None, note_ref: str | None = None, **overrides
) -> tuple[str | None, str]:
    """INSERT one top-up row by SQL as the owner role, bypassing the service, and return (SQLSTATE or None, ref).

    A real `TOPUP_PENDING` note is posted first (the composite key needs an entry of the payer for exactly
    `coins`); any column can be overridden, so a schema test passes a bad one. `note_coins` posts a note of
    other coins, and `note_ref` one for another source, to prove the key."""
    from django.db import DatabaseError, connection

    from apps.ledger import engine
    from apps.topups import crediting, refs

    columns = {
        "ref": refs.new_ref(),
        "payer_id": account.pk,
        "amount_paise": 10000,
        "rate_coins_per_rupee": 10,
        "coins": 1000,
        "settings_version": 1,
        "terms_version": 1,
        "disclosed_expiry_at": None,
        "state": "AWAITING_PAYMENT",
        "close_reason": None,
        "expires_at": timezone.now() + timedelta(minutes=30),
        "credit_entry_id": None,
        "confirmation_email_id": None,
        "correlation_id": str(uuid.uuid4()),
        "created_at": timezone.now(),
        "resolved_at": None,
    }
    columns.update(overrides)
    with transaction.atomic():
        session = engine.lock(participants=[account.pk], actor=engine.Actor.system())
        note = crediting.post_pending(
            session=session,
            payer_id=account.pk,
            ref=note_ref or columns["ref"],
            coins=note_coins if note_coins is not None else 1000,
            correlation_id=uuid.uuid4(),
        )
    columns.setdefault("pending_entry_id", note.id)
    if "pending_entry_id" not in overrides:
        columns["pending_entry_id"] = note.id
    names = ", ".join(columns)
    marks = ", ".join(["%s"] * len(columns))
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(f"INSERT INTO topups_topup ({names}) VALUES ({marks})", list(columns.values()))  # noqa: S608
    except DatabaseError as exc:
        return getattr(exc.__cause__, "sqlstate", None), columns["ref"]
    return None, columns["ref"]


def credited_topup_with_email(account: Account, email) -> TopUp:
    """A CREDITED top-up whose confirmation email is `email` (an email builder of the notification tests): the
    row is inserted by SQL, then credited exactly as `on_success` would, with `email` as its email."""
    from django.db.models.functions import Now

    from apps.ledger import engine
    from apps.topups import crediting

    code, ref = raw_topup(account)
    assert code is None, code
    row = TopUp.objects.get(ref=ref)
    with transaction.atomic():
        session = engine.lock(participants=[account.pk], actor=engine.Actor.system())
        entry = crediting.post_credit(session=session, topup=row, correlation_id=uuid.uuid4())
        TopUp.objects.filter(pk=row.pk).update(
            state="CREDITED", credit_entry_id=entry.id, confirmation_email_id=email.pk, resolved_at=Now()
        )
    return TopUp.objects.get(pk=row.pk)
