"""FR-PRD-14 at infrastructure scope: the registrations app fills 4.10's checker hook (a live
registration in an event counts as registered; a cancelled or void one does not)."""

from __future__ import annotations

import pytest

from apps.predictions import eligibility
from apps.registrations import selectors
from tests.registrations.helpers import checkout, make_event

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]


@pytest.mark.srs("FR-PRD-14", scope="infrastructure")
def test_a_live_registration_is_registered_and_a_void_one_is_not(shopper):
    account, client = shopper
    event = make_event()
    eligibility.register_checker(
        selectors.participant_is_registered
    )  # other suites clear the hook on teardown
    assert eligibility.is_registered(event.pk, account.pk) is False
    assert checkout(client, [event], 10000).status_code == 201
    assert eligibility.is_registered(event.pk, account.pk) is True  # PENDING_PAYMENT is a live registration
    # Deliberate change (4.6d1): the edge exists now, but a PENDING_PAYMENT row is cancelled by the cascade
    # only; the cancellation (with its three CHECKed columns) is planted with the triggers off.
    from tests.registrations.helpers import planted

    planted(
        [
            (
                "UPDATE registrations_registration SET state = 'CANCELLED', cancelled_at = now(), "
                "cancelled_by_id = participant_id, cancellation_reason = 'Test'",
                [],
            )
        ]
    )
    assert eligibility.is_registered(event.pk, account.pk) is False
