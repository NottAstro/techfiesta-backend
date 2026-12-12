"""Every input is checked before any query (plan section 11; TD-14, TD-42, TD-49 (c)): never a 500."""

from __future__ import annotations

import pytest

from apps.ledger.models import LedgerEntry
from apps.topups.models import TopUp
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def _quiet() -> bool:
    return not TopUp.objects.exists() and not LedgerEntry.objects.exists()


@pytest.mark.srs("FR-API-26", "FR-TOP-14")
@pytest.mark.parametrize(
    "amount", [0, -100, 99, 10050, 10**9 + 100, 1.0, 100.5, True, "10000", None, [], {}, "1e4", "\x00"]
)
def test_the_amount_must_be_a_whole_number_of_rupees_in_range(amount):
    tw.open_topups(10)
    client = tw.signed_in()
    body = tw.body_for(client, 10000)
    body["amount_paise"] = amount
    response = tw.post(client, tw.INITIATE, body, HTTP_IDEMPOTENCY_KEY=tw.new_key())
    assert tw.refused(response)["errors"].get("amount_paise")
    assert _quiet()


@pytest.mark.srs("FR-API-26")
@pytest.mark.parametrize("coins", [0, -1, 10**9 + 1, 1.5, True, "1000", None, "\x00"])
def test_expected_coins_must_be_a_positive_whole_number(coins):
    tw.open_topups(10)
    client = tw.signed_in()
    response = tw.initiate(client, 10000, expected_coins=coins)
    assert tw.refused(response)["errors"].get("expected_coins")
    assert _quiet()


@pytest.mark.srs("FR-API-26")
@pytest.mark.parametrize("version", [0, -1, 40000, 1.0, True, "1", None])
def test_the_terms_version_must_be_a_positive_whole_number(version):
    tw.open_topups(10)
    client = tw.signed_in()
    assert tw.refused(tw.initiate(client, 10000, terms_version=version))["errors"].get("terms_version")
    assert _quiet()


@pytest.mark.srs("FR-API-26")
@pytest.mark.parametrize(
    "value",
    [
        "nope",
        "2027-02-01",
        "2027-02-01T00:00:00",
        "x" * 41,
        "2027-02-01T00:00:00+05:30\x00",
        12345,
        True,
        [],
        {},
    ],
)
def test_the_coin_expiry_must_be_null_or_an_iso_instant_with_an_offset_of_bounded_length(value):
    tw.open_topups(10)
    client = tw.signed_in()
    assert tw.refused(tw.initiate(client, 10000, coin_expiry_at=value))["errors"].get("coin_expiry_at")
    assert _quiet()


@pytest.mark.srs("FR-API-26", "FR-TOP-14")
@pytest.mark.parametrize(
    "extra", [{"coins": 5}, {"balance": 1}, {"payer": 1}, {"status": "PAID"}, {"\x00": 1}, {"x" * 200: 1}]
)
def test_an_unknown_key_is_refused_and_never_echoed(extra):
    tw.open_topups(10)
    client = tw.signed_in()
    body = {**tw.body_for(client, 10000), **extra}
    response = tw.post(client, tw.INITIATE, body, HTTP_IDEMPOTENCY_KEY=tw.new_key())
    refusal = tw.refused(response)
    assert all(len(name) <= 64 for name in refusal["errors"])
    assert _quiet()


@pytest.mark.srs("FR-API-26")
@pytest.mark.parametrize("body", [None, [], "text", 7, [1, 2], {}])
def test_the_body_must_be_a_json_object_with_the_five_keys(body):
    tw.open_topups(10)
    client = tw.signed_in()
    response = tw.post(client, tw.INITIATE, body, HTTP_IDEMPOTENCY_KEY=tw.new_key())
    assert tw.refused(response)["errors"]
    assert _quiet()


@pytest.mark.srs("FR-API-26")
@pytest.mark.parametrize(
    "ref",
    [
        "TU-ABCD2345",
        "tu-abcd2345",
        "TU-%00",
        "TU-ABCD234",
        "RG-ABCD2345",
        "TU-ABCD23456",
        "../etc",
        "TU-IIIIIIII",
    ],
)
def test_a_malformed_or_unknown_ref_is_a_404_even_with_an_encoded_nul(ref):
    tw.open_topups(10)
    client = tw.signed_in()
    assert client.get(f"/api/topups/{ref}").status_code == 404
    assert client.get("/api/topups/TU-%00%00%00%00%00%00%00%00").status_code == 404


@pytest.mark.srs("FR-API-26", "AT-RBAC-02")
def test_another_participants_top_up_is_a_404_and_staff_and_anonymous_are_refused():
    from apps.accounts.models import Role
    from tests.festival.fest_helpers import client_for, make_account

    tw.open_topups(10)
    owner = tw.signed_in()
    shown = tw.started(owner, 10000)
    other = tw.signed_in()
    assert other.get(f"/api/topups/{shown['id']}").status_code == 404
    assert owner.get(f"/api/topups/{shown['id']}").status_code == 200
    for role in (Role.ADMIN, Role.COIN_MANAGER, Role.VOLUNTEER, Role.VENDOR):
        staff = client_for(make_account(role))
        assert staff.get("/api/topups/terms").status_code == 403
        assert staff.get(f"/api/topups/{shown['id']}").status_code == 403
        assert tw.post(staff, tw.INITIATE, {}, HTTP_IDEMPOTENCY_KEY=tw.new_key()).status_code == 403
    anonymous = client_for(None)
    assert anonymous.get("/api/topups/terms").status_code == 401
    assert anonymous.get(f"/api/topups/{shown['id']}").status_code == 401
