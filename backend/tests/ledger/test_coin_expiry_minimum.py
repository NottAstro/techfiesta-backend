"""ED-C25 (owner decision of 17 December): an expiry cohort must contain at least 10 participants, judged by
the server at the dry run and at the apply. Membership is the participant accounts that match the cohort's
attributes, whether or not they hold coins."""

from __future__ import annotations

import pytest

from apps.core.errors import ApiError
from apps.ledger import expiry
from apps.ledger.models import ExpiryRun
from tests.festival.fest_helpers import client_for
from tests.ledger.correction_helpers import admin, call, new_key
from tests.ledger.expiry_helpers import apply, campus, cohort, external, members, with_campus
from tests.ledger.helpers import credit, make_participant, make_staff

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

MESSAGE = "A cohort expiry needs at least 10 participants in the cohort."


def _urls(row) -> tuple[str, str]:
    base = f"/api/admin/coins/expiry/cohorts/{row.ref}"
    return f"{base}/dry-run", f"{base}/apply"


def _apply_body(count: int, total: int) -> dict:
    return {"reason": "Coins end for this group", "confirm_count": count, "confirm_total": total}


@pytest.mark.srs("FR-TOP-20", scope="infrastructure")
def test_a_cohort_of_nine_is_refused_at_the_dry_run_and_at_the_apply_and_nothing_is_written():
    people = [make_participant() for _ in range(9)]
    for who in people:
        credit(who, 10)
    boss = admin()
    row = cohort(boss, participant_type="NMIMS", pad=0)
    client = client_for(boss)
    dry_url, apply_url = _urls(row)
    for response in (
        call(client, "GET", dry_url),
        call(client, "POST", apply_url, _apply_body(9, 90), key=new_key()),
    ):
        assert response.status_code == 409, response.content
        assert response.json()["errors"] == {"cohort": MESSAGE}
    assert not ExpiryRun.objects.exists()


@pytest.mark.srs("FR-TOP-20", scope="infrastructure")
def test_ten_members_are_enough_even_when_only_one_of_them_holds_coins():
    holder = make_participant()
    credit(holder, 40)
    members(9)
    row = cohort(participant_type="NMIMS", pad=0)
    assert expiry.preview(row) == expiry.Preview(count=1, total=40)
    assert apply(admin(), row).run.preview_count == 1


@pytest.mark.srs("FR-TOP-20", scope="infrastructure")
def test_only_participants_matching_every_attribute_count():
    mumbai, pune = campus("Mumbai"), campus("Pune")
    for _ in range(9):
        with_campus(make_participant(), mumbai)
    with_campus(make_participant(), pune)
    external()
    make_staff()
    row = cohort(participant_type="NMIMS", campus_id=mumbai.pk, pad=0)
    with pytest.raises(ApiError) as refusal:
        expiry.preview(row)
    assert refusal.value.status == 409
    tenth = with_campus(make_participant(), mumbai)
    credit(tenth, 5)
    assert expiry.preview(row).count == 1


@pytest.mark.srs("FR-TOP-20", "FR-API-6", scope="infrastructure")
def test_a_replay_of_an_applied_expiry_still_answers_after_the_cohort_shrinks():
    holder = make_participant()
    credit(holder, 40)
    others = members(9)
    boss = admin()
    row = cohort(boss, participant_type="NMIMS", pad=0)
    key = new_key()
    client = client_for(boss)
    _, apply_url = _urls(row)
    first = call(client, "POST", apply_url, _apply_body(1, 40), key=key)
    assert first.status_code == 202, first.content
    type(others[0]).objects.filter(pk=others[0].pk).update(participant_type="EXTERNAL")
    again = call(client, "POST", apply_url, _apply_body(1, 40), key=key)
    assert again.status_code == 200 and again.json()["run"]["id"] == first.json()["run"]["id"]
