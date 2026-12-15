# ruff: noqa: S101, E501  (test assertions)
"""`results_verify` (plan 4.6f RF-18; T-13): a clean book passes and each planted defect is found."""

from __future__ import annotations

import io

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.accounts.models import Role
from apps.results import verify
from tests.registrations.helpers import planted
from tests.results.helpers import (
    client_for,
    confirmed_in,
    finalise,
    live_event,
    make_account,
    plant,
    submit,
    unfinalise,
)

pytestmark = pytest.mark.django_db


def _world(reward: int = 30):
    event = live_event(winner_coin_reward=reward)
    people = [confirmed_in(event) for _ in range(2)]
    client = client_for(make_account(Role.ADMIN))
    assert submit(client, event, [r for _, r in people]).status_code == 201
    return event, people, client


def test_a_clean_book_passes_and_the_command_says_so():
    event, _people, client = _world()
    assert finalise(client, event).status_code == 200
    assert verify.problems() == []
    out = io.StringIO()
    call_command("results_verify", stdout=out)
    assert "finalisations checked: 1" in out.getvalue() and "results_verify: OK" in out.getvalue()


def test_an_event_in_results_pending_has_a_current_revision_and_a_finalised_one_a_live_finalisation():
    event, _people, client = _world()
    assert verify.problems() == []
    plant("UPDATE results_eventresult SET superseded_at = statement_timestamp()")
    assert verify.problems() == [f"event {event.ref}: RESULTS_PENDING with no current result revision"]
    plant("UPDATE results_eventresult SET superseded_at = NULL")
    planted([("UPDATE events_registerableevent SET state = 'ADMIN_FINALIZED' WHERE id = %s", [event.pk])])
    assert verify.problems() == [f"event {event.ref}: ADMIN_FINALIZED with no live finalisation"]


def test_a_defective_award_a_wrong_share_and_a_missing_reversal_are_found():
    event, _people, client = _world()
    assert finalise(client, event).status_code == 200
    plant("UPDATE results_finalisationaward SET share = 29")
    found = verify.problems()
    assert any("its entry is WINNER_REWARD 30, the award says WINNER_REWARD 29" in p for p in found)
    assert any("a solo share 29 differs from the reward 30" in p for p in found)
    plant("UPDATE results_finalisationaward SET share = 30")
    plant(
        "UPDATE results_eventfinalisation SET reversed_at = statement_timestamp(), reversed_by_id = finalised_by_id, reversal_reason = 'x', reversal_correlation_id = correlation_id"
    )
    found = verify.problems()
    assert any("its reversal is missing, premature or not a linked REVERSAL" in p for p in found)
    assert any("live, but" not in p for p in found)


def test_the_command_exits_non_zero_on_a_problem_and_lists_notices_without_failing():
    event, people, client = _world()
    assert finalise(client, event).status_code == 200
    plant("UPDATE results_finalisationaward SET share = 29")
    with pytest.raises(CommandError, match="results problem"):
        call_command("results_verify", stdout=io.StringIO())
    plant("UPDATE results_finalisationaward SET share = 30")
    planted(
        [
            (
                "UPDATE registrations_registration SET state = 'CANCELLED', "
                "cancelled_at = statement_timestamp(), cancelled_by_id = participant_id, "
                "cancellation_reason = 'Test' WHERE id = %s",
                [people[1][1].pk],
            )
        ]
    )
    assert verify.problems() == []
    assert verify.notices() and "CANCELLED" in verify.notices()[0]
    out = io.StringIO()
    call_command("results_verify", stdout=out)
    assert "notice:" in out.getvalue() and "results_verify: OK" in out.getvalue()
    assert unfinalise(client, event).status_code == 200
    assert verify.problems() == []


@pytest.mark.usefixtures("settled", "team_on")
def test_team_verify_catches_bad_team_shares():
    from datetime import timedelta

    from django.utils import timezone

    from apps.events.models import RegisterableEvent
    from tests.registrations.test_team_confirmation import build, pay

    _l, _i, event, client, o_ref, t_ref = build(2, reward=0, lock_in=timedelta(days=2))
    pay(client, o_ref)
    RegisterableEvent.objects.filter(pk=event.pk).update(
        winner_coin_reward=10, state="LIVE", roster_lock_at=timezone.now() - timedelta(minutes=5)
    )
    admin = client_for(make_account(Role.ADMIN))
    post_res = admin.post(
        f"/api/admin/events/{event.pk}/results",
        {"expected_revision": 0, "placements": [{"position": 1, "team": t_ref}], "reason": "r"},
        content_type="application/json",
        HTTP_X_CSRFTOKEN=admin.cookies["csrftoken"].value,
    )
    assert post_res.status_code == 201, post_res.content
    assert finalise(admin, event, reward=10).status_code == 200
    assert verify.problems() == []
    plant(
        "UPDATE results_finalisationaward SET share = 5 "
        "WHERE id = (SELECT id FROM results_finalisationaward ORDER BY registration_id DESC LIMIT 1)"
    )
    found = verify.problems()
    assert any("team shares" in p for p in found)
