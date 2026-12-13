# ruff: noqa: E501
"""Acknowledgements (RC-3, RC-3a; B-7; T-6, T-16): only outstanding keys, one per key, immutable, and a wrong
note replaced only after a reopen by a `#n` row."""

from __future__ import annotations

import pytest
from django.db import connection

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.ledger.types import EntryType
from apps.reconciliation import acknowledgements
from apps.reconciliation.models import Acknowledgement
from tests.ledger.helpers import Actor, cid, credit, make_participant, make_staff, posting, sqlstate, src
from tests.reconciliation.helpers import BASE, REASON, admin, only_checks, passing, post, signed_in

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
URL = f"{BASE}/acknowledgements"


@pytest.fixture
def shortfall_ref():
    """One outstanding discrepancy: a clamped reversal's shortfall."""
    manager = Actor.staff(make_staff().pk, roles={Role.COIN_MANAGER})
    who = make_participant()
    original = credit(who, 100)
    with posting([who]) as session:
        session.debit(
            participant=who.pk,
            type=EntryType.CHALLENGE_ACCEPT_FEE,
            amount=70,
            source=src(),
            correlation_id=cid(),
        )
    with posting([who], manager) as session:
        entry = session.reverse(
            entry_id=original.id, correlation_id=cid(), reason="Refunded", type=EntryType.REVERSAL
        )
    return entry.ref


def body(key: str, **extra):
    return {"subject_key": key, "disposition": "ACCEPTED_LOSS", "reason": REASON, **extra}


@pytest.mark.srs("FR-ANL-20", "FR-ANL-19", scope="infrastructure")
def test_an_outstanding_key_is_acknowledged_once_with_an_audit_row(shortfall_ref):
    who = admin()
    client = signed_in(who)
    key = f"SHORTFALL:{shortfall_ref}"
    response = post(client, URL, body(key))
    assert response.status_code == 201, response.content
    shown = response.json()["acknowledgement"]
    assert shown["subject_key"] == key and shown["disposition"] == "ACCEPTED_LOSS" and shown["note"] == 1
    row = Acknowledgement.objects.get()
    assert (row.kind, row.actor_id, row.reason) == ("SHORTFALL", who.pk, REASON)
    audit = AuditLog.objects.get(action="reconciliation.acknowledged")
    assert audit.reason == REASON and audit.actor_id == who.pk
    assert audit.metadata == {
        "subject_key": key,
        "kind": "SHORTFALL",
        "disposition": "ACCEPTED_LOSS",
        "superseding": False,
    }
    again = post(client, URL, body(key, disposition="EXPLAINED"))
    assert again.status_code == 409 and again.json()["detail_code"] == "ALREADY_ACKNOWLEDGED"
    assert Acknowledgement.objects.count() == 1


@pytest.mark.parametrize(
    "key",
    [
        "SHORTFALL:TX-ZZZZZZZZ",  # no such entry
        "SHORTFALL:",
        "ORDER:TOTAL_MISMATCH:OR-ZZZZZZZZ",  # no such finding
        "ORDER:NOPE:OR-ZZZZZZZZ",
        "PAYMENT:GATEWAY_ONLY:PY-ZZZZZZZZ",  # in no current run
        "VENDOR:VN-ABCDEFGH:IT-ABCDEFGH",  # 4.14b2
        "OTHER:anything",
        "nonsense",
        "SHORTFALL:TX-ZZZZZZZZ#1",  # a suffix is n >= 2
        "SHORTFALL:TX-ZZZZZZZZ#02",
        "x" * 97,
    ],
)
def test_a_key_that_is_not_outstanding_or_not_a_key_is_refused_and_nothing_is_written(key):
    refused = post(signed_in(admin()), URL, body(key))
    assert refused.status_code == 400 and "subject_key" in refused.json()["errors"]
    assert (
        Acknowledgement.objects.count() == 0
        and not AuditLog.objects.filter(action="reconciliation.acknowledged").exists()
    )


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"reason": "too short"}, "reason"),
        ({"reason": "x" * 501}, "reason"),
        ({"reason": "bad\x00text here"}, "reason"),
        ({"reason": 12345}, "reason"),
        ({"disposition": "FORGIVEN"}, "disposition"),
        ({"disposition": None}, "disposition"),
        ({"extra": 1}, "extra"),
    ],
)
def test_the_reason_and_disposition_rules(shortfall_ref, changes, field):
    refused = post(signed_in(admin()), URL, body(f"SHORTFALL:{shortfall_ref}", **changes))
    assert refused.status_code == 400 and field in refused.json()["errors"]
    assert Acknowledgement.objects.count() == 0


def test_the_idempotency_key_is_required_and_replays_the_first_answer(shortfall_ref):
    client = signed_in(admin())
    key_value = f"SHORTFALL:{shortfall_ref}"
    assert post(client, URL, body(key_value), key=None).status_code == 400
    first = post(client, URL, body(key_value), key="ack-key-000001")
    replay = post(client, URL, body(key_value), key="ack-key-000001")
    assert first.status_code == replay.status_code == 201 and first.json() == replay.json()
    assert (
        Acknowledgement.objects.count() == 1
        and AuditLog.objects.filter(action="reconciliation.acknowledged").count() == 1
    )
    assert (
        post(client, URL, body(key_value, reason=REASON + " more"), key="ack-key-000001").status_code == 409
    )


@pytest.mark.srs("FR-ANL-20", scope="infrastructure")
def test_an_acknowledgement_is_immutable_for_every_role(shortfall_ref, as_runtime_role):
    assert post(signed_in(admin()), URL, body(f"SHORTFALL:{shortfall_ref}")).status_code == 201
    assert sqlstate("UPDATE reconciliation_acknowledgement SET reason = 'a changed reason here'") == "23001"
    assert sqlstate("DELETE FROM reconciliation_acknowledgement") == "23001"
    with as_runtime_role():
        assert (
            sqlstate("UPDATE reconciliation_acknowledgement SET reason = 'a changed reason here'") == "42501"
        )
        assert sqlstate("DELETE FROM reconciliation_acknowledgement") == "42501"
        assert sqlstate("TRUNCATE reconciliation_acknowledgement") == "42501"
    assert Acknowledgement.objects.get().reason == REASON


@pytest.mark.srs("FR-ANL-20", scope="infrastructure")
def test_the_database_checks_the_key_shape_the_reason_length_and_that_the_prefix_is_the_kind():
    who = admin()
    base = "INSERT INTO reconciliation_acknowledgement (subject_key, kind, disposition, reason, actor_id, correlation_id) VALUES (%s, %s, 'EXPLAINED', %s, %s, gen_random_uuid())"
    ok = "a reason long enough"
    assert sqlstate(base, ["SHORTFALL:TX-AAAAAAAA", "SHORTFALL", ok, who.pk]) is None
    assert (
        sqlstate(base, ["ORDER:TOTAL_MISMATCH:OR-AAAAAAAA", "SHORTFALL", ok, who.pk]) == "23514"
    )  # prefix is not the kind
    assert sqlstate(base, ["SHORTFALL:TX-BBBBBBBB#1", "SHORTFALL", ok, who.pk]) == "23514"
    assert sqlstate(base, ["SHORTFALL:TX-BBBBBBBB#2", "SHORTFALL", ok, who.pk]) is None
    assert sqlstate(base, ["SHORTFALL:TX-CCCCCCCC", "SHORTFALL", "short", who.pk]) == "23514"
    assert sqlstate(base, ["SHORTFALL:TX-AAAAAAAA", "SHORTFALL", ok, who.pk]) == "23505"  # one row per key


# --- T-16: superseding notes ----------------------------------------------------------------------------------


def close_and_reopen(client, monkeypatch, *, reopen: bool):
    only_checks(monkeypatch, passing())
    sha = post(client, f"{BASE}/closeout/preview").json()["report_sha256"]
    closed = post(
        client,
        f"{BASE}/closeout/close",
        {"reason": REASON, "confirm": "CLOSE RECONCILIATION", "report_sha256": sha},
    )
    assert closed.status_code == 201, closed.content
    if reopen:
        opened = post(
            client, f"{BASE}/closeout/reopen", {"reason": REASON, "confirm": "REOPEN RECONCILIATION"}
        )
        assert opened.status_code == 201, opened.content


@pytest.mark.srs("FR-ANL-20", scope="infrastructure")
def test_a_note_is_replaced_only_after_a_reopen_once_and_over_an_existing_note(shortfall_ref, monkeypatch):
    client = signed_in(admin())
    base = f"SHORTFALL:{shortfall_ref}"
    # while OPEN and nothing yet acknowledged, a `#2` has no previous row to replace
    refused = post(client, URL, body(f"{base}#2"))
    assert refused.status_code == 409 and refused.json()["detail_code"] == "NOT_SUPERSEDABLE"
    assert post(client, URL, body(base)).status_code == 201
    # while OPEN (not after a reopen) a replacement is also accepted by the rule: the close-out state is OPEN
    close_and_reopen(client, monkeypatch, reopen=False)  # now CLOSED
    refused = post(client, URL, body(f"{base}#2", disposition="EXPLAINED"))
    assert refused.status_code == 409 and refused.json()["detail_code"] == "NOT_SUPERSEDABLE"  # closed
    post(client, f"{BASE}/closeout/reopen", {"reason": REASON, "confirm": "REOPEN RECONCILIATION"})
    second = post(client, URL, body(f"{base}#2", disposition="EXPLAINED", reason="The corrected explanation"))
    assert second.status_code == 201 and second.json()["acknowledgement"]["note"] == 2
    again = post(client, URL, body(f"{base}#2", disposition="EXPLAINED"))
    assert (
        again.status_code == 409 and again.json()["detail_code"] == "NOT_SUPERSEDABLE"
    )  # that suffix exists
    skipped = post(client, URL, body(f"{base}#4"))
    assert skipped.status_code == 409 and skipped.json()["detail_code"] == "NOT_SUPERSEDABLE"  # #3 is missing
    third = post(client, URL, body(f"{base}#3", disposition="RESOLVED_OUTSIDE"))
    assert third.status_code == 201
    effective = acknowledgements.effective_map()
    assert (
        set(effective) == {base}
        and effective[base].subject_key == f"{base}#3"
        and effective[base].disposition == "RESOLVED_OUTSIDE"
    )
    assert acknowledgements.acknowledged_bases() == {base}
    assert list(Acknowledgement.objects.order_by("id").values_list("subject_key", flat=True)) == [
        base,
        f"{base}#2",
        f"{base}#3",
    ]
    assert Acknowledgement.objects.get(subject_key=base).reason == REASON  # the earlier row is unchanged
    superseding = AuditLog.objects.filter(action="reconciliation.acknowledged", metadata__superseding=True)
    assert superseding.count() == 2


def test_a_replacement_of_a_base_that_is_not_outstanding_is_a_400(monkeypatch):
    client = signed_in(admin())
    refused = post(client, URL, body("SHORTFALL:TX-ZZZZZZZZ#2"))
    assert refused.status_code == 400 and "subject_key" in refused.json()["errors"]
    _ = connection


def test_m2_the_key_column_holds_a_long_capture_key():
    key = "PAYMENT:LATE_CAPTURE:PY-AAAAAAAA:pay_" + "x" * 60
    assert len(key) > 96 and acknowledgements.parse_key(key).base == key
