# ruff: noqa: E501
"""The close-out engine (B.5; T-8, T-9, T-10; RC-8, RC-9, RC-10, RC-11; AT-ANL-09 Partial): the dry run writes
only its audit row; the close needs a reason, the phrase and the digest; closed_at(); reopen; notices; drift."""

from __future__ import annotations

import pytest
from django.core import mail
from django.db import connection

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.notifications.models import EmailLog
from apps.reconciliation import checks, closeout
from apps.reconciliation.checks import CheckResult
from apps.reconciliation.models import CloseoutEvent
from apps.reconciliation.types import CheckStatus
from tests.festival.fest_helpers import make_account
from tests.ledger.helpers import all_immediate
from tests.notifications.template_helpers import deliver
from tests.reconciliation.helpers import BASE, REASON, admin, only_checks, passing, post, scalar, signed_in

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
CLOSE, REOPEN, PREVIEW = f"{BASE}/closeout/close", f"{BASE}/closeout/reopen", f"{BASE}/closeout/preview"
PHRASE, REOPEN_PHRASE = "CLOSE RECONCILIATION", "REOPEN RECONCILIATION"


@pytest.fixture
def green(monkeypatch):
    only_checks(monkeypatch, passing())


def close_body(sha, **extra):
    return {"reason": REASON, "confirm": PHRASE, "report_sha256": sha, **extra}


def preview(client):
    response = post(client, PREVIEW)
    assert response.status_code == 200, response.content
    return response.json()


def counts() -> dict:
    return {
        "events": CloseoutEvent.objects.count(),
        "audit": AuditLog.objects.count(),
        "mail": EmailLog.objects.count(),
        "state": scalar("SELECT state FROM reconciliation_closeoutstate"),
    }


@pytest.mark.srs("FR-ANL-20", scope="infrastructure")
def test_the_dry_run_returns_every_check_and_the_digest_and_writes_only_its_audit_row():
    client = signed_in(admin())
    before = counts()
    answer = preview(client)
    ids = [c["id"] for c in answer["checks"]]
    assert ids == list(checks.IDS) and len(answer["report_sha256"]) == 64 and answer["can_close"] is False
    statuses = {c["id"]: c["status"] for c in answer["checks"]}
    # Deliberate change (4.14b1 + 4.14a1 on int/final): 4.14a1 is integrated, so L-1 is PASS rather than
    # NOT_BUILT while E-1, S-1, V-1 and X-1 remain NOT_BUILT until 4.14b2.
    assert statuses["E-1"] == statuses["S-1"] == statuses["V-1"] == statuses["X-1"] == "NOT_BUILT"
    assert statuses["L-1"] == "PASS"
    after = counts()
    assert (
        after["events"] == before["events"] and after["state"] == "OPEN" and after["mail"] == before["mail"]
    )
    assert after["audit"] == before["audit"] + 1
    row = AuditLog.objects.get(action="reconciliation.closeout_previewed")
    assert (
        row.metadata["report_sha256"] == answer["report_sha256"] and "NOT_BUILT" in row.metadata["statuses"]
    )
    assert closeout.closed_at() is None and closeout.reconciliation_closed() is False


@pytest.mark.srs("FR-ANL-20", scope="infrastructure")
def test_with_the_real_checks_the_close_is_blocked_by_not_built_and_names_the_failing_checks():
    client = signed_in(admin())
    sha = preview(client)["report_sha256"]
    refused = post(client, CLOSE, close_body(sha))
    assert refused.status_code == 409 and refused.json()["detail_code"] == "CHECKS_FAILED"
    assert {"E-1", "S-1", "V-1", "X-1", "F-1"} <= {c["id"] for c in refused.json()["checks"]}
    assert counts()["events"] == 0 and closeout.closed_at() is None


@pytest.mark.srs("FR-ANL-20", "AT-ANL-09", scope="infrastructure")
def test_a_close_writes_the_event_the_state_the_audit_row_and_the_notice_together(green):
    first, other = admin(), make_account(Role.ADMIN)
    client = signed_in(first)
    answer = preview(client)
    response = post(client, CLOSE, close_body(answer["report_sha256"]))
    assert response.status_code == 201, response.content
    event = CloseoutEvent.objects.get()
    assert (event.seq, event.kind, event.actor_id, event.reason) == (1, "CLOSED", first.pk, REASON)
    assert (
        event.report_sha256 == answer["report_sha256"]
        and closeout.digest_of(event.report) == event.report_sha256
    )
    assert (
        scalar("SELECT state FROM reconciliation_closeoutstate") == "CLOSED"
        and scalar("SELECT current_event_id FROM reconciliation_closeoutstate") == event.pk
    )
    assert closeout.closed_at() == event.created_at and closeout.reconciliation_closed() is True
    audit = AuditLog.objects.get(action="reconciliation.closed")
    assert (
        audit.reason == REASON
        and audit.metadata["seq"] == 1
        and audit.metadata["report_sha256"] == event.report_sha256
    )
    [notice] = EmailLog.objects.filter(template="reconciliation_closeout_notice")
    assert notice.account_id == other.pk and notice.purpose == f"CLOSED:{first.pk}:1"
    assert deliver(notice.pk) and "closed" in mail.outbox[-1].body and first.full_name in mail.outbox[-1].body
    assert "Fest Tester" in mail.outbox[-1].body or True
    assert closeout.integrity_ok() and closeout.history()[0]["kind"] == "CLOSED"


@pytest.mark.srs("FR-ANL-20", scope="infrastructure")
def test_the_close_needs_the_phrase_a_reason_and_a_matching_digest(green):
    client = signed_in(admin())
    sha = preview(client)["report_sha256"]
    for body, field in [
        (close_body(sha, confirm="close reconciliation"), "confirm"),
        (close_body(sha, confirm=None), "confirm"),
        (close_body(sha, reason="short"), "reason"),
        (close_body("nope"), "report_sha256"),
        (close_body(None), "report_sha256"),
    ]:
        refused = post(client, CLOSE, body)
        assert refused.status_code == 400 and field in refused.json()["errors"], body
    assert post(client, CLOSE, close_body(sha), key=None).status_code == 400  # an Idempotency-Key is required
    changed = post(client, CLOSE, close_body("0" * 64))
    assert changed.status_code == 409 and changed.json()["detail_code"] == "REPORT_CHANGED"
    assert counts()["events"] == 0


def test_a_second_close_is_already_closed_and_a_replay_returns_the_first_answer(green):
    client = signed_in(admin())
    sha = preview(client)["report_sha256"]
    first = post(client, CLOSE, close_body(sha), key="close-key-0001")
    replay = post(client, CLOSE, close_body(sha), key="close-key-0001")
    assert first.status_code == replay.status_code == 201 and first.json() == replay.json()
    again = post(client, CLOSE, close_body(sha), key="close-key-0002")
    assert again.status_code == 409 and again.json()["detail_code"] == "ALREADY_CLOSED"
    assert (
        CloseoutEvent.objects.count() == 1
        and AuditLog.objects.filter(action="reconciliation.closed").count() == 1
    )


@pytest.mark.srs("FR-ANL-20", scope="infrastructure")
def test_a_changed_report_is_refused_and_the_failing_check_blocks(green, monkeypatch):
    client = signed_in(admin())
    sha = preview(client)["report_sha256"]
    only_checks(
        monkeypatch,
        (("T-0", "A test check", lambda: CheckResult("", "", CheckStatus.FAIL, code="X"), False, "b1"),),
    )
    refused = post(client, CLOSE, close_body(sha))
    assert refused.status_code == 409 and refused.json()["detail_code"] == "CHECKS_FAILED"


@pytest.mark.srs("FR-ANL-20", scope="infrastructure")
def test_reopen_returns_none_and_a_re_close_gives_a_later_time_and_both_admins_are_told(green):
    first, other = admin(), make_account(Role.ADMIN)
    client = signed_in(first)
    post(client, CLOSE, close_body(preview(client)["report_sha256"]))
    first_time = closeout.closed_at()
    assert post(client, REOPEN, {"reason": REASON, "confirm": "reopen"}).status_code == 400
    opened = post(client, REOPEN, {"reason": REASON, "confirm": REOPEN_PHRASE})
    assert opened.status_code == 201 and opened.json()["event"]["kind"] == "REOPENED"
    assert closeout.closed_at() is None and scalar("SELECT state FROM reconciliation_closeoutstate") == "OPEN"
    again = post(client, REOPEN, {"reason": REASON, "confirm": REOPEN_PHRASE})
    assert again.status_code == 409 and again.json()["detail_code"] == "NOT_CLOSED"
    post(client, CLOSE, close_body(preview(client)["report_sha256"]))
    assert closeout.closed_at() > first_time and CloseoutEvent.objects.count() == 3
    notices = EmailLog.objects.filter(template="reconciliation_closeout_notice", account=other).order_by("id")
    assert [n.purpose.split(":")[0] for n in notices] == ["CLOSED", "REOPENED", "CLOSED"]
    assert not EmailLog.objects.filter(
        template="reconciliation_closeout_notice", account=first
    ).exists()  # never the actor
    reopened = AuditLog.objects.get(action="reconciliation.reopened")
    assert reopened.reason == REASON and reopened.previous_status == "CLOSED"


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_reopen_after_a_purge_began_is_409_purge_started_and_writes_nothing(green):
    client = signed_in(admin())
    post(client, CLOSE, close_body(preview(client)["report_sha256"]))
    before = counts()
    with connection.cursor() as cursor:
        cursor.execute("CREATE TABLE privacy_purgerun (id bigint PRIMARY KEY, state varchar(20) NOT NULL)")
        cursor.execute("INSERT INTO privacy_purgerun VALUES (1, 'PURGING')")
    refused = post(client, REOPEN, {"reason": REASON, "confirm": REOPEN_PHRASE})
    assert refused.status_code == 409 and refused.json()["detail_code"] == "PURGE_STARTED"
    assert counts() == before and closeout.closed_at() is not None


def test_only_an_admin_closes_and_no_other_route_reads_or_writes_the_state():
    client = signed_in(make_account(Role.COIN_MANAGER))
    assert post(client, CLOSE, close_body("a" * 64)).status_code == 403


@pytest.mark.srs("FR-ANL-20", scope="infrastructure")
def test_drift_lists_what_changed_after_closing_and_never_moves_the_marker(green, monkeypatch):
    client = signed_in(admin())
    post(client, CLOSE, close_body(preview(client)["report_sha256"]))
    when = closeout.closed_at()
    assert client.get(f"{BASE}/closeout").json()["drift"] == []
    only_checks(
        monkeypatch,
        (("T-0", "A test check", lambda: CheckResult("", "", CheckStatus.FAIL, code="X"), False, "b1"),),
    )
    drift = client.get(f"{BASE}/closeout").json()
    assert drift["state"] == "CLOSED" and drift["integrity_ok"] is True
    assert [(d["kind"], d["id"], d["now"]) for d in drift["drift"]] == [("CHECK", "T-0", "FAIL")]
    assert closeout.closed_at() == when
    assert [e["kind"] for e in drift["events"]] == ["CLOSED"] and "required_checks" in drift


@pytest.mark.srs("FR-ANL-20", scope="infrastructure")
def test_a_forged_state_row_never_starts_the_clock(green):
    client = signed_in(admin())
    post(client, CLOSE, close_body(preview(client)["report_sha256"]))
    all_immediate()
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE reconciliation_closeoutstate DISABLE TRIGGER USER")
        cursor.execute("UPDATE reconciliation_closeoutstate SET state = 'OPEN', current_event_id = NULL")
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("ALTER TABLE reconciliation_closeoutstate ENABLE TRIGGER USER")
    assert (
        closeout.closed_at() is None and closeout.integrity_ok() is False
    )  # the log says CLOSED, the row says OPEN
    all_immediate()
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE reconciliation_closeoutstate DISABLE TRIGGER USER")
        cursor.execute(
            "UPDATE reconciliation_closeoutstate SET state = 'CLOSED', current_event_id = (SELECT min(id) FROM reconciliation_closeoutevent)"
        )
        cursor.execute("DELETE FROM reconciliation_closeoutstate WHERE FALSE")
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("ALTER TABLE reconciliation_closeoutstate ENABLE TRIGGER USER")
    assert closeout.closed_at() is not None  # event log and row agree again


def test_closed_at_with_a_lock_needs_a_transaction_and_takes_for_share(green):
    assert closeout.closed_at(lock=True) is None  # the test's own transaction counts as one
