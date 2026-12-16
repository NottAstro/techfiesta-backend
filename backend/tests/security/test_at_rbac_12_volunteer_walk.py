"""AT-RBAC-12 (SRS 2.2.5): a Volunteer who attempts any coin or configuration action is refused `FORBIDDEN`.

The walk reads the LIVE URL resolver (so a route added later is tried without anyone remembering to list it):
an ACTIVE Volunteer calls every name with every method its view handles, unknown references and ids where a
path needs one. Every name outside `VOLUNTEER_REACHABLE` must answer 403 `FORBIDDEN`, the catch-all 404, and
nothing may be written.

`VOLUNTEER_REACHABLE` is a pin, not a rule: the public views (the same set `test_route_registry.py` pins), and
the routes every signed-in role shares (sign-out, own profile and password, own action history). A later route
that a Volunteer legitimately reaches must extend this pin, under review (4.4b plan section 11, AJ-16)."""

from __future__ import annotations

import pytest
from django.urls import resolve

from apps.accounts.models import Account, Role
from apps.audit.models import AuditLog
from apps.festival.models import PlatformSettingsHistory
from apps.ledger.models import AdjustmentRequest, Balance, Hold, LedgerEntry, ReversalRequest
from tests.festival.fest_helpers import client_for, make_account
from tests.ledger.correction_helpers import call
from tests.security.routes import walk
from tests.security.test_route_registry import CATCH_ALL, PUBLIC_VIEWS

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
URLCONF = "tests.security.probe_urls"
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")

# Routes a signed-in Volunteer reaches on purpose: they act on the caller's own account only.
SHARED_BY_EVERY_SIGNED_IN_ROLE = frozenset(
    {"auth-profile", "auth-logout", "auth-password-change", "audit-mine"}
)
# Deliberate change (4.6e plan CI-3, CI-4; §2.4 "Scan QR for check-in": Volunteer S; ED-35, ED-C16): the three
# check-in desk routes a Volunteer reaches on its own assigned events. `manual` and attendance stay 403
# for a Volunteer (they are not listed here, so this walk still proves it); no coin or configuration route.
VOLUNTEER_CHECKIN_DESK = frozenset({"staff-checkin-events", "staff-checkin-lookup", "staff-checkin-scan"})
# Deliberate change (4.8a plan A.3, SQB-1): OPERATE_LAB admits a Volunteer at the role gate. Each of these
# answers
# 403 until the Volunteer holds a live PROCTOR that counts for the session (proved in tests/sidequest);
# opening
# and closing a session and the retrospective entry are not here: they stay 403 for every Volunteer.
LAB_DESK_ROUTES = frozenset(
    {
        "staff-sidequest-sessions",
        "staff-sidequest-board",
        "staff-sidequest-lookup",
        "staff-sidequest-checkin",
        "staff-sidequest-attempts",
        "staff-sidequest-attempt-finish",
        # 4.8b (UPLOAD_RESULTS admits a Volunteer at the role gate; plan B.3): 403 until a live PROCTOR counts
        # for the session. The file list, report, download, unmatched queue and bind stay 403 for a Volunteer.
        "staff-sidequest-results-import",
        # 4.8c (FLAG_ATTEMPT and VIEW_ATTEMPTS admit a Volunteer at the role gate; plan C.3): 403 until a
        # live PROCTOR counts for the session. Review, resolve, force-settle, reversals-due and evidence view
        # stay 403 for every Volunteer.
        "staff-sidequest-attempt",
        "staff-sidequest-attempt-flag",
        "staff-sidequest-attempt-notes",
        # 4.8e: Mystery verify is a lab-desk route; 403 without a live PROCTOR (tests/sidequest/mystery).
        "staff-sidequest-mystery-verify",
    }
)
VOLUNTEER_REACHABLE = PUBLIC_VIEWS | SHARED_BY_EVERY_SIGNED_IN_ROLE | VOLUNTEER_CHECKIN_DESK | LAB_DESK_ROUTES
COIN_AND_CONFIGURATION_NAMES = frozenset(
    {
        "admin-config",
        "admin-coins-adjust",
        "admin-coins-adjustments",
        "admin-coins-adjustment-approve",
        "admin-coins-adjustment-reject",
        "admin-coins-adjustment-cancel",
        "admin-coins-reversals",
        "admin-coins-reversal-approve",
        "admin-coins-reversal-reject",
        "admin-coins-reversal-cancel",
        "admin-coins-participant",
        "admin-coins-participant-history",
        "admin-coins-entry",
        "coins-balance",
        "coins-history",
    }
)
WRITTEN = (
    Account,
    AuditLog,
    PlatformSettingsHistory,
    LedgerEntry,
    Hold,
    Balance,
    AdjustmentRequest,
    ReversalRequest,
)


def _counts() -> list[int]:
    return [model.objects.count() for model in WRITTEN]


@pytest.mark.srs("AT-RBAC-12")
@pytest.mark.srs("FR-RBAC-3", "FR-RBAC-5", scope="infrastructure")
def test_a_volunteer_is_refused_on_every_route_the_resolver_has_outside_the_pinned_reachable_set():
    """Mutation (expected, not yet run): a staff route whose permission class admits every signed-in role
    answers 200 or 400 here instead of 403; a capability check made after the lookup (N-5) answers 404 for the
    walk's unknown references instead of 403."""
    client = client_for(make_account(Role.VOLUNTEER))
    before = _counts()
    walked: set[str] = set()
    answers: list[str] = []
    for route in walk(URLCONF):
        if route.url.startswith("/probe/"):  # the test URLconf's own sign-in probes
            continue
        name = resolve(route.url, urlconf=URLCONF).view_name
        if name in VOLUNTEER_REACHABLE:
            continue
        for method in METHODS:
            if not route.accepts(method):
                continue
            response = call(client, method, route.url, {})
            if name == CATCH_ALL:
                ok = response.status_code == 404
            else:
                ok = response.status_code == 403 and response.json().get("code") == "FORBIDDEN"
            if not ok:
                answers.append(f"{method} {route.url} ({name}) answered {response.status_code}")
        walked.add(name)
    assert answers == []
    assert (
        COIN_AND_CONFIGURATION_NAMES <= walked
    )  # the walk really reached every coin and configuration route
    assert CATCH_ALL in walked and _counts() == before  # nothing was written


@pytest.mark.srs("AT-RBAC-12", scope="infrastructure")
def test_the_reachable_pin_names_only_real_routes_and_no_coin_or_configuration_route():
    names = {resolve(route.url, urlconf=URLCONF).view_name for route in walk(URLCONF)}
    assert VOLUNTEER_REACHABLE <= names
    assert not VOLUNTEER_REACHABLE & COIN_AND_CONFIGURATION_NAMES
