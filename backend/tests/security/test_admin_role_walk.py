# ruff: noqa: S101  (test assertions)
"""A behavioural role walk of every Admin route (independent audit, HIGH; ED-C16, ED-C17; SD-122, SD-123).

For every route under `/api/admin/` that the resolver returns, and every method its view handles, each of the
seven roles signs in and sends the request (CSRF enforced, an empty JSON body). A role outside the route's
expected set must get **403 FORBIDDEN**: the permission class refuses before anything is read or written. A
role inside the set must not be refused that way (the view answers 200, 400 or 404 on this empty request).

The expected sets are pinned in `EXPECTED` below, one entry per (URL name, method): Admin only for most
routes, plus the scoped staff families the capability table names (`capabilities.py`: the coin ledger,
vendors and inventory for the Coin Manager; the event routes for the
Event Coordinator). A route added later has no entry
and fails `test_every_admin_route_has_an_expected_role_set` until its access class is decided and written
here. The sets agree with `capabilities.py` after ED-C16 (account routes Admin only) and ED-C17 (permission
routes Admin only).
"""

from __future__ import annotations

import pytest
from django.urls import resolve

from apps.accounts.models import Role
from tests.accounts.auth_api import Api, account
from tests.security.routes import walk

pytestmark = pytest.mark.django_db
URLCONF = "config.urls"
DRF_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")

ADMIN_ONLY = frozenset({Role.ADMIN})
EC_ONLY = frozenset({Role.EVENT_COORDINATOR})
# 4.14d: the roles SRS section 2.4 marks `S` for the analytics dashboard.
STAFF_SCOPED = frozenset({Role.COIN_MANAGER, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR, Role.VENDOR})
ADMIN_COIN = frozenset({Role.ADMIN, Role.COIN_MANAGER})  # the coin ledger, vendor reads and inventory
ADMIN_EC = frozenset({Role.ADMIN, Role.EVENT_COORDINATOR})  # the event reads, schedule and staff routes
# Slice 4.8a (CONFIGURE_SIDEQUEST): an Event Coordinator is admitted by the role gate but refused 403 on every
# method until it holds a live `SIDEQUEST_MANAGE` grant (the walk's Coordinator holds none), so it is barred
# here and the grant is proven in tests/sidequest.
ADMIN_SQM = frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER})
ADMIN_SQM_COIN = frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.COIN_MANAGER})

# URL name -> method -> the roles the route permission admits.
EXPECTED: dict[str, dict[str, frozenset[str]]] = {
    "admin-config": {"GET": ADMIN_ONLY, "PATCH": ADMIN_ONLY},
    # 4.15b: the personal-data export and purge
    "admin-privacy-purge-preview": {"POST": ADMIN_ONLY},
    "admin-privacy-attestations": {"GET": ADMIN_ONLY, "POST": ADMIN_ONLY},
    "admin-privacy-purge-runs": {"GET": ADMIN_ONLY, "POST": ADMIN_ONLY},
    "admin-privacy-purge-run": {"GET": ADMIN_ONLY},
    "admin-privacy-purge-run-export": {"POST": ADMIN_ONLY},
    "admin-privacy-purge-run-cancel": {"POST": ADMIN_ONLY},
    "admin-privacy-purge-run-start": {"POST": ADMIN_ONLY},
    "admin-privacy-purge-run-halt": {"POST": ADMIN_ONLY},
    "admin-privacy-purge-run-resume": {"POST": ADMIN_ONLY},
    "admin-privacy-purge-run-close": {"POST": ADMIN_ONLY},
    "admin-campuses": {"GET": ADMIN_ONLY, "POST": ADMIN_ONLY},
    "admin-campus": {"PATCH": ADMIN_ONLY},
    "admin-event-categories": {"GET": ADMIN_ONLY, "POST": ADMIN_ONLY},
    "admin-event-category": {"PATCH": ADMIN_ONLY},
    "admin-coins-adjust": {"POST": ADMIN_COIN},
    "admin-coins-adjustments": {"GET": ADMIN_COIN},
    "admin-coins-adjustment-approve": {"POST": ADMIN_ONLY},
    "admin-coins-adjustment-reject": {"POST": ADMIN_ONLY},
    "admin-coins-adjustment-cancel": {"POST": ADMIN_COIN},
    "admin-coins-reversals": {"GET": ADMIN_COIN, "POST": ADMIN_COIN},
    "admin-coins-reversal-approve": {"POST": ADMIN_ONLY},
    "admin-coins-reversal-reject": {"POST": ADMIN_ONLY},
    "admin-coins-reversal-cancel": {"POST": ADMIN_COIN},
    "admin-coins-participant": {"GET": ADMIN_COIN},
    "admin-coins-participant-history": {"GET": ADMIN_COIN},
    "admin-coins-entry": {"GET": ADMIN_COIN},
    # 4.11a2 (FR-TOP-15, §2.2.2): Coin Manager and Admin view top-up exceptions (VIEW_COIN_LEDGER).
    "admin-topups": {"GET": ADMIN_COIN},
    "admin-topups-availability": {"GET": ADMIN_ONLY},
    "admin-topup": {"GET": ADMIN_COIN},
    # 4.11b (FR-TOP-20, FR-TOP-20a; ED-C6, ED-35): the coin expiry routes are Admin only; a Coin
    # Manager is refused.
    "admin-coin-expiry-cohorts": {"GET": ADMIN_ONLY, "POST": ADMIN_ONLY},
    "admin-coin-expiry-dry-run": {"GET": ADMIN_ONLY},
    "admin-coin-expiry-apply": {"POST": ADMIN_ONLY},
    "admin-coin-expiry-runs": {"GET": ADMIN_ONLY},
    "admin-coin-expiry-run": {"GET": ADMIN_ONLY},
    "admin-vendors": {"GET": ADMIN_COIN, "POST": ADMIN_ONLY},
    "admin-vendor": {"GET": ADMIN_COIN, "PATCH": ADMIN_ONLY},
    "admin-vendor-state": {"POST": ADMIN_ONLY},
    "admin-vendor-qr-rotate": {"POST": ADMIN_ONLY},
    "admin-vendor-operators": {"GET": ADMIN_ONLY, "POST": ADMIN_ONLY},  # 4.12b2 O-2
    "admin-vendor-operator-end": {"POST": ADMIN_ONLY},
    "admin-inventory-items": {"GET": ADMIN_COIN, "POST": ADMIN_COIN},
    "admin-inventory-item": {"GET": ADMIN_COIN, "PATCH": ADMIN_COIN},
    "admin-inventory-item-vendors": {"PUT": ADMIN_ONLY},
    "admin-inventory-item-adjustments": {"GET": ADMIN_COIN, "POST": ADMIN_COIN},
    "admin-inventory-stock": {"GET": ADMIN_COIN},
    "admin-redemption-settlement": {"GET": ADMIN_COIN},  # 4.12b1
    "admin-redemption-reconciliation": {"GET": ADMIN_COIN},
    "admin-redemption-export-settlement": {"GET": ADMIN_ONLY},
    "admin-redemption-export-inventory": {"GET": ADMIN_ONLY},
    "admin-exhibits": {"GET": ADMIN_ONLY, "POST": ADMIN_ONLY},
    "admin-exhibit": {"GET": ADMIN_ONLY, "PATCH": ADMIN_ONLY},
    "admin-exhibit-archive": {"POST": ADMIN_ONLY},
    "admin-exhibit-restore": {"POST": ADMIN_ONLY},
    "admin-events": {"GET": ADMIN_EC, "POST": ADMIN_ONLY},
    "admin-event": {"GET": ADMIN_EC, "PATCH": ADMIN_ONLY},
    "admin-event-schedule": {"PUT": ADMIN_EC},
    "admin-event-transition": {"POST": ADMIN_ONLY},
    "admin-event-archive": {"POST": ADMIN_ONLY},
    "admin-event-restore": {"POST": ADMIN_ONLY},
    "admin-event-blockers": {"GET": ADMIN_EC},
    "admin-event-staff": {"GET": ADMIN_EC, "POST": ADMIN_EC},
    "admin-event-staff-remove": {"POST": ADMIN_EC},
    # Slice 4.6d1 (ED-10, ED-35, ED-C16; plan RL-3): cancelling an event is Admin only (MANAGE_EVENTS).
    "admin-event-cancel": {"POST": ADMIN_ONLY},
    "admin-event-cancellation": {"GET": ADMIN_ONLY},
    # Slice 4.6d1 (RL-9, RL-16; ED-35, ED-C16): cancelling a registration is Admin only.
    "admin-registration-cancel": {"POST": ADMIN_ONLY},
    # Slice 4.6d2 (RL-12..RL-14; ED-09, ED-35, ED-C16): team interventions and cancel are Admin only.
    "admin-team-cancel": {"POST": ADMIN_ONLY},
    "admin-team-member-remove": {"POST": ADMIN_ONLY},
    "admin-team-leader": {"POST": ADMIN_ONLY},
    # 4.6a2 (plan 22; ED-35, ED-C16): staff registration reads are VIEW_EVENTS (Admin; a Coordinator scoped to
    # its assigned events in the service). No other role.
    "admin-event-registrations": {"GET": ADMIN_EC},
    "admin-registration": {"GET": ADMIN_EC},
    # 4.6c2 (plan §21; ED-08, FR-TEAM-45, 51, 52): staff team reads/at-risk are VIEW_TEAM_ROSTERS (Admin
    # and Coordinator scoped in service); review flags are Admin only.
    "admin-event-teams": {"GET": ADMIN_EC},
    "admin-event-teams-at-risk": {"GET": ADMIN_EC},
    "admin-team": {"GET": ADMIN_EC},
    "admin-registration-review-flags": {"GET": ADMIN_ONLY},
    "admin-registration-review-flag-resolve": {"POST": ADMIN_ONLY},
    # Deliberate addition (4.6e plan section 6; VIEW_ATTENDANCE): Admin, and a Coordinator on own events.
    "admin-event-attendance": {"GET": ADMIN_EC},
    # Deliberate addition (4.6f plan section 6; RF-15): results read and submit are Admin and the
    # Coordinator on
    # own events; finalise, unfinalise, settle and unsettle are Admin only (§2.2.4 "cannot finalise winners").
    "admin-event-results": {"GET": ADMIN_EC, "POST": ADMIN_EC},
    "admin-event-result-candidates": {"GET": ADMIN_EC},
    "admin-event-finalize": {"POST": ADMIN_ONLY},
    "admin-event-unfinalize": {"POST": ADMIN_ONLY},
    "admin-event-settle": {"POST": ADMIN_ONLY},
    "admin-event-unsettle": {"POST": ADMIN_ONLY},
    "admin-predictions-markets": {"GET": ADMIN_ONLY, "POST": ADMIN_ONLY},
    "admin-predictions-market": {"GET": ADMIN_ONLY, "PATCH": ADMIN_ONLY},
    "admin-predictions-market-open": {"POST": ADMIN_ONLY},
    "admin-predictions-market-close": {"POST": ADMIN_ONLY},
    "admin-predictions-market-settle": {"POST": ADMIN_ONLY},
    "admin-predictions-market-void": {"POST": ADMIN_ONLY},
    # 4.9a challenge pools: the Coin Manager configures, only an Admin approves or rejects.
    "admin-challenge-pools": {"GET": ADMIN_SQM_COIN, "POST": ADMIN_SQM_COIN},
    "admin-challenge-pool": {"GET": ADMIN_SQM_COIN, "PATCH": ADMIN_SQM_COIN},
    "admin-challenge-definitions": {"POST": ADMIN_SQM_COIN},
    "admin-challenge-definition": {"PATCH": ADMIN_SQM_COIN},
    "admin-challenge-pool-fee": {"POST": ADMIN_SQM_COIN},
    "admin-challenge-pool-submit": {"POST": ADMIN_SQM_COIN},
    "admin-challenge-pool-approve": {"POST": ADMIN_ONLY},
    "admin-challenge-pool-reject": {"POST": ADMIN_ONLY},
    "admin-challenge-pool-activate": {"POST": ADMIN_SQM},
    "admin-challenge-pool-retire": {"POST": ADMIN_SQM},
    "admin-sponsor-tiers": {"GET": ADMIN_ONLY, "POST": ADMIN_ONLY},
    "admin-sponsor-tier": {"GET": ADMIN_ONLY, "PATCH": ADMIN_ONLY, "DELETE": ADMIN_ONLY},
    "admin-sponsors": {"GET": ADMIN_ONLY, "POST": ADMIN_ONLY},
    "admin-sponsor": {"GET": ADMIN_ONLY, "PATCH": ADMIN_ONLY, "DELETE": ADMIN_ONLY},
    "admin-sponsor-logo": {"PUT": ADMIN_ONLY, "DELETE": ADMIN_ONLY},
    "admin-speakers": {"GET": ADMIN_ONLY, "POST": ADMIN_ONLY},
    "admin-speaker": {"GET": ADMIN_ONLY, "PATCH": ADMIN_ONLY, "DELETE": ADMIN_ONLY},
    "admin-speaker-photo": {"PUT": ADMIN_ONLY, "DELETE": ADMIN_ONLY},
    "admin-faq-entries": {"GET": ADMIN_ONLY, "POST": ADMIN_ONLY},
    "admin-faq-entry": {"GET": ADMIN_ONLY, "PATCH": ADMIN_ONLY, "DELETE": ADMIN_ONLY},
    "admin-content-image": {"GET": ADMIN_ONLY},
    # Slice 4.7b1 (ED-35, ED-C16; merged at integration): announcements are Admin only (MANAGE_ANNOUNCEMENTS).
    "admin-announcements": {"GET": ADMIN_ONLY, "POST": ADMIN_ONLY},
    # Slice 4.14b1 (RC-5, ED-35): reconciliation, the close-out and the exports are Admin only.
    "admin-reconciliation-summary": {"GET": ADMIN_ONLY},
    "admin-reconciliation-runs": {"GET": ADMIN_ONLY, "POST": ADMIN_ONLY},
    "admin-reconciliation-run": {"GET": ADMIN_ONLY},
    "admin-reconciliation-orders": {"GET": ADMIN_ONLY},
    "admin-reconciliation-shortfalls": {"GET": ADMIN_ONLY},
    "admin-reconciliation-vendors": {"GET": ADMIN_ONLY},
    "admin-reconciliation-payment-apply": {"POST": ADMIN_ONLY},
    "admin-reconciliation-acknowledgements": {"POST": ADMIN_ONLY},
    "admin-reconciliation-closeout-preview": {"POST": ADMIN_ONLY},
    "admin-reconciliation-closeout-close": {"POST": ADMIN_ONLY},
    "admin-reconciliation-closeout-reopen": {"POST": ADMIN_ONLY},
    "admin-reconciliation-closeout": {"GET": ADMIN_ONLY},
    "admin-exports": {"GET": ADMIN_ONLY},
    # 4.14d (C-1, C-2; FR-ANL-1, FR-ANL-23; ED-35, ED-C16): scoped staff routes. The Admin is barred: the
    # full dashboard and the Admin exports are the Admin's own routes.
    "admin-staff-dashboard": {"GET": STAFF_SCOPED},
    "admin-event-export": {"POST": EC_ONLY},
    "admin-event-export-download": {"POST": EC_ONLY},
    "admin-announcement": {"GET": ADMIN_ONLY, "PATCH": ADMIN_ONLY},
    "admin-announcement-unpublish": {"POST": ADMIN_ONLY},
    "admin-announcement-deliveries": {"GET": ADMIN_ONLY},
    # Slice 4.8a (plan A.3): the SideQuest configuration routes. Approving a limit or an override is Admin
    # only.
    "admin-sidequest-settings": {"GET": ADMIN_SQM, "PATCH": ADMIN_SQM},
    "admin-sidequest-activities": {"GET": ADMIN_SQM, "POST": ADMIN_SQM},
    "admin-sidequest-activity": {"PATCH": ADMIN_SQM},
    "admin-sidequest-tiers": {"GET": ADMIN_SQM, "POST": ADMIN_SQM},
    "admin-sidequest-tier": {"PATCH": ADMIN_SQM},
    "admin-sidequest-terminals": {"GET": ADMIN_SQM, "POST": ADMIN_SQM},
    "admin-sidequest-terminal": {"PATCH": ADMIN_SQM},
    "admin-sidequest-windows": {"GET": ADMIN_SQM},
    "admin-sidequest-window": {"GET": ADMIN_SQM, "PUT": ADMIN_SQM},
    "admin-sidequest-limits": {"GET": ADMIN_SQM, "POST": ADMIN_SQM},
    "admin-sidequest-limit-approve": {"POST": ADMIN_ONLY},
    "admin-sidequest-limit-reject": {"POST": ADMIN_ONLY},
    "admin-sidequest-overrides": {"GET": ADMIN_SQM, "POST": ADMIN_SQM},
    "admin-sidequest-override-approve": {"POST": ADMIN_ONLY},
    "admin-sidequest-override-reject": {"POST": ADMIN_ONLY},
    "admin-sidequest-handle": {"PUT": ADMIN_SQM},
    # Slice 4.8d (plan §1.3): Admin + SQM read config; Admin-only writes (CONFIGURE_LEADERBOARD_REWARDS).
    "admin-sidequest-leaderboards-config": {"GET": ADMIN_SQM},
    "admin-sidequest-leaderboards-config-save": {"PUT": ADMIN_ONLY},
    # Slice 4.8e (plan §2.3): levels & activation Admin+SQM; authoring Admin+SQM+CM;
    # approve/reject Admin only.
    "admin-sidequest-mystery-levels": {"GET": ADMIN_SQM, "POST": ADMIN_SQM},
    "admin-sidequest-mystery-level": {"PATCH": ADMIN_SQM},
    "admin-sidequest-mystery-list": {"GET": ADMIN_SQM_COIN, "POST": ADMIN_SQM_COIN},
    "admin-sidequest-mystery-detail": {"GET": ADMIN_SQM_COIN, "PATCH": ADMIN_SQM_COIN},
    "admin-sidequest-mystery-submit": {"POST": ADMIN_SQM_COIN},
    "admin-sidequest-mystery-approve": {"POST": ADMIN_ONLY},
    "admin-sidequest-mystery-reject": {"POST": ADMIN_ONLY},
    "admin-sidequest-mystery-activate": {"POST": ADMIN_SQM},
    "admin-sidequest-mystery-retire": {"POST": ADMIN_SQM},
    "admin-accounts": {"GET": ADMIN_ONLY, "POST": ADMIN_ONLY},
    "admin-account-lookup": {"GET": ADMIN_ONLY},
    "admin-account-suspend": {"POST": ADMIN_ONLY},
    "admin-account-reinstate": {"POST": ADMIN_ONLY},
    "admin-account-role": {"POST": ADMIN_ONLY},
    "admin-account-recover": {"POST": ADMIN_ONLY},  # ED-C4
    "admin-external-queue": {"GET": ADMIN_ONLY},
    "admin-external-decision": {"POST": ADMIN_ONLY},
    "admin-credential-setup": {"POST": ADMIN_ONLY},
    "admin-force-password-reset": {"POST": ADMIN_ONLY},
    "admin-id-document": {"GET": ADMIN_ONLY},
    "admin-permission-grant": {"POST": ADMIN_ONLY},
    "admin-permission-revoke": {"POST": ADMIN_ONLY},
    "admin-account-grants": {"GET": ADMIN_ONLY},
    "admin-audit": {"GET": ADMIN_ONLY},
    "admin-audit-export": {"GET": ADMIN_ONLY},
    "admin-email-templates": {"GET": ADMIN_ONLY},
    "admin-email-template": {"GET": ADMIN_ONLY, "PUT": ADMIN_ONLY},
    "admin-email-template-reset": {"POST": ADMIN_ONLY},
    "admin-email-template-preview": {"POST": ADMIN_ONLY},
    "admin-email-template-versions": {"GET": ADMIN_ONLY},
    "admin-email-log": {"GET": ADMIN_ONLY},
    "accommodation-requests": {"GET": ADMIN_ONLY},
    "accommodation-summary": {"GET": ADMIN_ONLY},
    "accommodation-decision": {"PATCH": ADMIN_ONLY},
    # Deliberate change (4.13a, security review): every /api/admin/accommodation route of the booking and
    # PR #4's audited per-record read is Admin only (MANAGE_ACCOMMODATION; no role, no named permission).
    "accommodation-request-welfare": {"POST": ADMIN_ONLY},
    "admin-accommodation-settings": {"GET": ADMIN_ONLY, "PATCH": ADMIN_ONLY},
    "admin-accommodation-gender-options": {"GET": ADMIN_ONLY, "POST": ADMIN_ONLY},
    "admin-accommodation-gender-option": {"PATCH": ADMIN_ONLY},
    "admin-accommodation-applications": {"GET": ADMIN_ONLY},
    "admin-accommodation-application": {"GET": ADMIN_ONLY},
    "admin-accommodation-application-confirm": {"POST": ADMIN_ONLY},
    "admin-accommodation-application-reject": {"POST": ADMIN_ONLY},
    "admin-accommodation-application-welfare": {"POST": ADMIN_ONLY},
    # 4.13e (owner decisions ED-C49, ED-C51): the cash record of the warden's money.
    "admin-accommodation-cash": {"GET": ADMIN_ONLY},
    "admin-accommodation-application-cash": {"GET": ADMIN_ONLY, "POST": ADMIN_ONLY},
    "admin-accommodation-cash-collected": {"POST": ADMIN_ONLY},
    "admin-accommodation-cash-cancel": {"POST": ADMIN_ONLY},
    "admin-accommodation-welfare-lookup": {"POST": ADMIN_ONLY},
    "admin-accommodation-welfare-disclosures": {"POST": ADMIN_ONLY},
    "admin-accommodation-participant-gender": {"POST": ADMIN_ONLY},
    # Slice 4.13b (ED-35; merged at integration): warden export & post-festival completion are Admin only.
    "admin-accommodation-exports": {"POST": ADMIN_ONLY},
    "admin-accommodation-emergency-sheet": {"POST": ADMIN_ONLY},  # 4.13d, owner decision D5
    "admin-accommodation-complete": {"POST": ADMIN_ONLY},
    # Slice 4.14a1 (ED-35, ED-C16; AN-5): every analytics route is Admin only (VIEW_ANALYTICS), GET only.
    "admin-analytics-dashboard": {"GET": ADMIN_ONLY},
    "admin-analytics-funnel": {"GET": ADMIN_ONLY},
    "admin-analytics-circulation": {"GET": ADMIN_ONLY},
    "admin-analytics-holds": {"GET": ADMIN_ONLY},
    "admin-analytics-staff-activity": {"GET": ADMIN_ONLY},
    "admin-analytics-coin-managers": {"GET": ADMIN_ONLY},
    "admin-analytics-indicators": {"GET": ADMIN_ONLY},
    "admin-analytics-oversight": {"GET": ADMIN_ONLY},
    # FR-ANL-3: the record listings behind two dashboard figures.
    "admin-analytics-redemptions": {"GET": ADMIN_ONLY},
    "admin-analytics-issued-coins": {"GET": ADMIN_ONLY},
    "admin-analytics-records": {"GET": ADMIN_ONLY},
}


def _admin_routes() -> dict[tuple[str, str], str]:
    """(URL name, method) -> a concrete URL, for every handled method of every route under /api/admin/."""
    found: dict[tuple[str, str], str] = {}
    for route in walk(URLCONF):
        if not route.url.startswith("/api/admin/"):
            continue
        name = resolve(route.url, urlconf=URLCONF).view_name
        for method in DRF_METHODS:
            if route.accepts(method):
                found[(name, method)] = route.url
    return found


def test_every_admin_route_has_an_expected_role_set():
    """A new /api/admin route with no entry fails here; so does a stale entry for a removed route."""
    resolved = set(_admin_routes())
    pinned = {(name, method) for name, methods in EXPECTED.items() for method in methods}
    assert resolved - pinned == set(), f"routes with no expected role set: {sorted(resolved - pinned)}"
    assert pinned - resolved == set(), f"expected entries with no route: {sorted(pinned - resolved)}"


@pytest.mark.srs("FR-RBAC-1", "FR-RBAC-3a", scope="infrastructure")
@pytest.mark.parametrize("role", Role.values)
def test_every_role_is_refused_403_on_every_admin_route_outside_its_expected_set(role):
    api = Api()
    assert api.login(account(role=role).email).status_code == 200
    wrong = []
    for (name, method), url in sorted(_admin_routes().items()):
        response = api.client.generic(
            method, url, "{}", content_type="application/json", HTTP_X_CSRFTOKEN=api.token
        )
        body = response.json() if response["Content-Type"].startswith("application/json") else {}
        refused = response.status_code == 403 and body.get("code") == "FORBIDDEN"
        admitted = role in EXPECTED[name][method]
        if admitted == refused:  # an admitted role refused, or a barred role let through
            wrong.append(
                (name, method, response.status_code, body.get("code"), "admitted" if admitted else "barred")
            )
    assert wrong == [], f"{role}: {wrong}"


def test_no_role_but_the_admin_reaches_an_account_permission_or_audit_route():
    """The ED-C16 and ED-C17 families, stated outright so that a loosened table entry cannot hide."""
    for name in (
        "admin-accounts",
        "admin-account-lookup",
        "admin-account-suspend",
        "admin-account-reinstate",
        "admin-account-role",
        "admin-account-recover",
        "admin-credential-setup",
        "admin-force-password-reset",
        "admin-external-queue",
        "admin-external-decision",
        "admin-id-document",
        "admin-permission-grant",
        "admin-permission-revoke",
        "admin-account-grants",
        "admin-audit",
        "admin-audit-export",
    ):
        assert all(roles == ADMIN_ONLY for roles in EXPECTED[name].values()), name
