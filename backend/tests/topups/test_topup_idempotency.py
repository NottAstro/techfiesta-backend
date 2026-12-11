"""Initiation idempotency (plan section 7; TB-17; FR-API-6; TU-15): a replay returns the stored 201 with
`replayed: true` and refunds the limiter; another body is a 409; a pre-check bypassed by a hook converges."""

from __future__ import annotations

import pytest

from apps.audit.models import AuditLog
from apps.idempotency.models import IdempotencyRecord
from apps.ledger.models import LedgerEntry
from apps.topups import initiation
from apps.topups.models import TopUp
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("FR-API-6", "FR-TOP-7", scope="infrastructure")
def test_a_replay_is_identical_with_replayed_true_and_writes_nothing():
    tw.open_topups(10)
    client = tw.signed_in()
    key = tw.new_key()
    first = tw.initiate(client, 10000, key=key)
    again = tw.initiate(client, 10000, key=key)
    assert (first.status_code, again.status_code) == (201, 201)
    one, two = first.json(), again.json()
    assert one["replayed"] is False and two["replayed"] is True and one["topup"] == two["topup"]
    assert TopUp.objects.count() == 1 and LedgerEntry.objects.count() == 1
    assert AuditLog.objects.filter(action="topups.initiated").count() == 1
    assert IdempotencyRecord.objects.filter(scope="topups-initiate").count() == 1


@pytest.mark.srs("FR-API-6", scope="infrastructure")
def test_the_same_key_with_another_body_is_a_409_naming_the_key():
    tw.open_topups(10)
    client = tw.signed_in()
    key = tw.new_key()
    assert tw.initiate(client, 10000, key=key).status_code == 201
    body = tw.refused(tw.initiate(client, 20000, key=key), 409)
    assert "idempotency_key" in body["errors"]
    assert TopUp.objects.count() == 1


@pytest.mark.srs("FR-API-6", "NFR-SEC-8", scope="infrastructure")
def test_a_replay_gives_the_limiter_unit_back_and_the_limit_is_enforced_and_fails_closed(monkeypatch):
    """TU-15. Mutation (expected, not yet run): not refunding on a replay makes honest retries count."""
    tw.open_topups(10, topup_initiations_per_participant=2)
    client = tw.signed_in()
    key = tw.new_key()
    assert tw.initiate(client, 10000, key=key).status_code == 201
    for _ in range(5):  # replays: each reserves a unit and gives it back
        assert tw.initiate(client, 10000, key=key).json()["replayed"] is True
    assert tw.initiate(client, 20000).status_code == 201  # the second distinct one
    third = tw.initiate(client, 30000)
    assert third.status_code == 429 and third.json()["code"] == "RATE_LIMITED"
    assert TopUp.objects.count() == 2


@pytest.mark.srs("NFR-SEC-8", "FR-API-6", scope="infrastructure")
def test_the_limiter_fails_closed_when_the_store_is_down(monkeypatch):
    from apps.accounts import throttles

    tw.open_topups(10)
    client = tw.signed_in()

    def down(*args, **kwargs):
        raise throttles.RateLimitStoreUnavailable

    monkeypatch.setattr(throttles, "_increment_counter", down)
    response = tw.initiate(client, 10000)
    assert response.status_code == 503 and response.json()["code"] == "SERVER_ERROR"
    assert not TopUp.objects.exists()


@pytest.mark.srs("FR-API-6", "FR-TOP-7", scope="infrastructure")
def test_with_the_pre_check_bypassed_the_constraint_path_converges_on_the_winner(monkeypatch):
    tw.open_topups(10)
    client = tw.signed_in()
    key = tw.new_key()
    assert tw.initiate(client, 10000, key=key).status_code == 201
    calls = {"n": 0}
    real = initiation._lookup_record

    def blind_once(**kwargs):
        calls["n"] += 1
        return None if calls["n"] == 1 else real(**kwargs)

    monkeypatch.setattr(initiation, "_lookup_record", blind_once)
    again = tw.initiate(client, 10000, key=key)
    assert again.status_code == 201 and again.json()["replayed"] is True
    assert TopUp.objects.count() == 1 and LedgerEntry.objects.count() == 1  # the loser rolled back whole
    assert calls["n"] == 2


@pytest.mark.srs("FR-API-6", scope="infrastructure")
@pytest.mark.parametrize(
    "key", ["", "short", "x" * 65, "has space 12345", "bad/chars-123", "nul\x00key-1234"]
)
def test_a_missing_or_malformed_key_is_a_400(key):
    tw.open_topups(10)
    client = tw.signed_in()
    response = tw.initiate(client, 10000, key=key)
    assert tw.refused(response)["errors"].get("idempotency_key")
    assert not TopUp.objects.exists()
