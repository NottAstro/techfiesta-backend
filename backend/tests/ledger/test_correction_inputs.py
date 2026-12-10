"""Every input of every staff coin route (4.4b plan 9; TD-14; 4.3 L-1; 4.2a M1): a NUL, a malformed value, a
wrong type or a stray field is refused before any query, with 400 or 404 and the field named, and never a 500
(psycopg refuses NUL in text). Nothing is written by a refused call."""

from __future__ import annotations

import pytest

from apps.ledger.models import AdjustmentRequest, LedgerEntry, ReversalRequest
from apps.ledger.types import EntryType
from tests.festival.fest_helpers import client_for
from tests.ledger.correction_helpers import (
    ADJUST,
    ADJUSTMENTS,
    REVERSALS,
    adjust,
    admin,
    call,
    manager,
    new_key,
)
from tests.ledger.helpers import credit, make_participant

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

NUL = chr(0)
ZWSP = chr(0x200B)


@pytest.fixture
def world():
    participant = make_participant()
    credit(participant, 500)
    return participant, credit(participant, 40, EntryType.WINNER_REWARD)


def _valid(participant) -> dict:
    return {
        "unique_user_id": participant.unique_user_id,
        "kind": "MANUAL_CREDIT",
        "amount": 5,
        "reason": "Goodwill",
    }


def _refused(response, status: int, field: str | None = None) -> None:
    assert response.status_code == status, response.content
    body = response.json()
    assert body["ok"] is False
    if field is not None:
        assert field in body["errors"], body


@pytest.mark.srs("FR-API-4", "FR-LDG-15", "AT-PAY-17", scope="infrastructure")
@pytest.mark.parametrize(
    ("override", "field"),
    [
        ({"amount": True}, "amount"),
        ({"amount": 1.5}, "amount"),
        ({"amount": 5.0}, "amount"),
        ({"amount": "5"}, "amount"),
        ({"amount": 0}, "amount"),
        ({"amount": -5}, "amount"),
        ({"amount": 10**9 + 1}, "amount"),
        ({"amount": None}, "amount"),
        ({"amount": [5]}, "amount"),
        ({"amount": {"a": 1}}, "amount"),
        ({"reason": None}, "reason"),
        ({"reason": 5}, "reason"),
        ({"reason": ["x"]}, "reason"),
        ({"reason": "a" + NUL + "b"}, "reason"),
        ({"reason": "a" + ZWSP + "b"}, "reason"),  # a zero-width space is refused; ZWNJ and ZWJ are not
        ({"unique_user_id": "a" + NUL}, "unique_user_id"),
        ({"unique_user_id": "TF26-ILLEGAL"}, "unique_user_id"),
        ({"unique_user_id": 5}, "unique_user_id"),
        ({"unique_user_id": None}, "unique_user_id"),
        ({"unique_user_id": "TF26-" + chr(0x017F) * 8}, "unique_user_id"),  # a long s upper-cases to S
        ({"kind": "NOPE"}, "kind"),
        ({"kind": ["MANUAL_CREDIT"]}, "kind"),
        ({"kind": {"x": 1}}, "kind"),
        ({"kind": None}, "kind"),
        ({"direction": "CREDIT"}, "direction"),
        ({"linked_transaction_id": "TX-AAAAAAAA"}, "linked_transaction_id"),
        ({"surprise": 1}, "surprise"),
    ],
)
def test_the_adjust_route_refuses_each_bad_input_with_400_and_the_field_named(world, override, field):
    """Mutation (expected, not yet run): `bool` accepted as an amount, or no NUL check on the reason, gives a
    201 or a 500 here."""
    participant, _ = world
    client = client_for(admin())
    response = call(client, "POST", ADJUST, {**_valid(participant), **override}, key=new_key())
    _refused(response, 400, field)
    assert AdjustmentRequest.objects.count() == 0 and LedgerEntry.objects.count() == 2


@pytest.mark.srs("FR-API-4", "FR-LDG-15", scope="infrastructure")
@pytest.mark.parametrize("raw", ["[1, 2]", '"text"', "5", "null", "{not json"])
def test_a_body_that_is_not_a_json_object_is_a_400(world, raw):
    participant, _ = world
    response = call(client_for(admin()), "POST", ADJUST, raw, key=new_key(), raw=True)
    _refused(response, 400)


@pytest.mark.srs("FR-API-4", "FR-LDG-15", scope="infrastructure")
def test_the_unique_user_id_is_case_insensitive_and_the_header_is_checked_for_nul_and_shape(world):
    participant, _ = world
    client = client_for(admin())
    lower = {**_valid(participant), "unique_user_id": participant.unique_user_id.lower()}
    assert call(client, "POST", ADJUST, lower, key=new_key()).status_code == 201
    for bad in ("short", "has space in it", "x" * 65, "a" * 7 + NUL):
        try:
            response = call(client, "POST", ADJUST, _valid(participant), key=bad)
        except ValueError:  # the HTTP client itself refuses a NUL in a header: nothing reaches the server
            continue
        _refused(response, 400, "idempotency_key")


@pytest.mark.srs("FR-API-4", "FR-LDG-17", scope="infrastructure")
@pytest.mark.parametrize(
    "override",
    [
        {"transaction_id": "TX-" + NUL * 8},
        {"transaction_id": "tx-aaaaaaaa"},
        {"transaction_id": "TX-ILLEGAL1"},
        {"transaction_id": 5},
        {"transaction_id": None},
        {"reason": None},
        {"reason": "a" + NUL},
        {"surprise": 1},
    ],
)
def test_the_reversal_route_refuses_each_bad_input_with_400(world, override):
    _, target = world
    body = {"transaction_id": target.ref, "reason": "Awarded twice", **override}
    _refused(call(client_for(admin()), "POST", REVERSALS, body, key=new_key()), 400)
    assert ReversalRequest.objects.count() == 0


@pytest.mark.srs("FR-API-4", "FR-LDG-17", scope="infrastructure")
def test_a_well_formed_reference_that_names_nothing_is_a_404(world):
    participant, _ = world
    client = client_for(admin())
    body = {"transaction_id": "TX-ZZZZZZZZ", "reason": "Awarded twice"}
    _refused(call(client, "POST", REVERSALS, body, key=new_key()), 404)
    unknown_participant = {**_valid(participant), "unique_user_id": "TF26-ZZZZZZZZ"}
    _refused(call(client, "POST", ADJUST, unknown_participant, key=new_key()), 404)


@pytest.mark.srs("FR-API-4", "FR-LDG-16", scope="infrastructure")
@pytest.mark.parametrize("table", ["adjustments", "reversals"])
@pytest.mark.parametrize("verb", ["approve", "reject", "cancel"])
@pytest.mark.parametrize(
    "ref",
    [
        "%00",
        "walk",
        "AJ-%00",
        "AJ-00000000X",
        "aj-00000000",
        "RV-ZZZZZZZZ",
        "AJ-ZZZZZZZZ",
        "AJ-" + "I" * 8,
        "x" * 300,
    ],
)
def test_a_malformed_or_unknown_reference_in_the_path_is_a_404_never_a_500(table, verb, ref):
    """Mutation (expected, not yet run): no pattern check on `<ref>` lets `%00` reach psycopg, a 500 (N-7)."""
    client = client_for(admin())
    body = (
        {} if verb == "approve" else {"reason": "x"}
    )  # each verb's own body, so only the reference is wrong
    response = call(client, "POST", f"/api/admin/coins/{table}/{ref}/{verb}", body)
    _refused(response, 404)


@pytest.mark.srs("FR-API-4", "FR-LDG-16", scope="infrastructure")
@pytest.mark.parametrize("verb", ["approve", "reject", "cancel"])
def test_a_decision_body_names_only_its_own_field(world, verb):
    participant, _ = world
    waiting = adjust(manager(), participant, amount=5).request
    admin_client = client_for(admin())
    stray = {"surprise": 1, "reason": "x", "note": "y"}
    response = call(admin_client, "POST", f"{ADJUSTMENTS}/{waiting.ref}/{verb}", stray)
    _refused(response, 400)
    assert set(response.json()["errors"]) >= {"surprise"}
    assert call(admin_client, "POST", f"{ADJUSTMENTS}/{waiting.ref}/{verb}", [1]).status_code == 400


@pytest.mark.srs("FR-API-4", "FR-API-7", scope="infrastructure")
@pytest.mark.parametrize("table", ["adjustments", "reversals"])
@pytest.mark.parametrize(
    ("query", "status"),
    [
        ("state=%00", 400),
        ("state=NOPE", 400),
        ("state=pending_approval", 400),
        ("kind=NOPE", 400),
        ("kind=%00", 400),
        ("page=%00", 404),
        ("page=0", 404),
        ("page=99999", 404),
        ("page=x", 404),
        ("page_size=%00", 200),
        ("page_size=0", 200),
        ("page_size=999999", 200),
        ("state=PENDING_APPROVAL&page_size=1", 200),
    ],
)
def test_the_list_filters_and_paging_refuse_bad_values_before_any_query(table, query, status):
    response = client_for(admin()).get(f"/api/admin/coins/{table}?{query}")
    if table == "reversals" and query.startswith("kind="):
        assert response.status_code == 200  # the reversal list has no kind filter: the parameter is ignored
        return
    assert response.status_code == status, (query, response.content)


@pytest.mark.srs("FR-API-4", "FR-LDG-14", scope="infrastructure")
@pytest.mark.parametrize(
    "tail",
    [
        "participants/%00",
        "participants/%00/history",
        "participants/walk",
        "participants/tf26-zzzzzzzz",
        "participants/TF26-ZZZZZZZZ/history",
        "participants/TF26-" + "I" * 8,
        "entries/%00",
        "entries/walk",
        "entries/tx-zzzzzzzz",
        "entries/TX-ZZZZZZZZ",
        "entries/" + "T" * 400,
    ],
)
def test_the_lookup_paths_refuse_malformed_and_unknown_values_with_404(tail):
    _refused(client_for(admin()).get(f"/api/admin/coins/{tail}"), 404)
