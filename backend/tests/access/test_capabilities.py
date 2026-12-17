"""The capability table against SRS §2.4, and the swap that must change no route's access (Task 11, C-8)."""

from __future__ import annotations

import pytest

from apps.access.capabilities import CAPABILITY_ROLES, Capability, role_has
from apps.accounts.models import Role
from tests.access.helpers import signed_in, staff

pytestmark = pytest.mark.django_db

ADMIN, COIN, SQM, EC, VOL, VENDOR, PART = (
    Role.ADMIN,
    Role.COIN_MANAGER,
    Role.SIDEQUEST_MANAGER,
    Role.EVENT_COORDINATOR,
    Role.VOLUNTEER,
    Role.VENDOR,
    Role.PARTICIPANT,
)

# Each row is read off §2.4 ("Y" columns of the matrix) for the Phase 2 capabilities.
SRS_2_4 = {
    Capability.CREATE_STAFF_ACCOUNT: {ADMIN},  # "Create staff accounts"
    Capability.MANAGE_VOLUNTEERS: {
        ADMIN
    },  # "Add / remove Volunteers"; deliberate change, ED-C16 (SD-122): was {ADMIN, EC}
    Capability.APPROVE_EXTERNAL: {ADMIN},  # "Approve external participants"
    Capability.RECOVER_PARTICIPANT_ACCOUNT: {ADMIN},  # deliberate change, ED-C4: restore a taken account
    Capability.GRANT_PROCTOR: {
        ADMIN
    },  # "Grant / revoke Proctor permission"; deliberate change, ED-C17 (SD-123): was {ADMIN, SQM, EC}
    Capability.GRANT_ANY: {ADMIN},  # §15.4a: every grantable permission
    Capability.ISSUE_CREDENTIALS: {ADMIN},  # SD-79; deliberate change, ED-C16 (SD-122): the EC reissue ended
    Capability.CONFIGURE_PLATFORM: {ADMIN},  # "Configure festival calendar" and the other Admin-only rows
    Capability.VIEW_FULL_AUDIT: {ADMIN},  # "View full audit log"
    Capability.VIEW_OWN_HISTORY: {ADMIN, COIN, SQM, EC, VOL, VENDOR, PART},  # "View own action history"
    # Deliberate change (4.3 plan §12.1, E-23): the four event capabilities.
    Capability.MANAGE_EVENTS: {ADMIN},  # "Create / delete events", "Edit event parameters"
    Capability.VIEW_EVENTS: {ADMIN, EC},  # the Coordinator sees assigned events only (service-level scope)
    Capability.EDIT_EVENT_SCHEDULE: {ADMIN, EC},  # SD-103 O-2: slots and venues of assigned events
    Capability.ASSIGN_EVENT_STAFF: {ADMIN, EC},  # FR-REG-25: a Coordinator assigns Volunteers on own events
    # Deliberate change (4.2a plan §12.1, CS-19): "Manage sponsors / speakers" and "Manage FAQ" are Admin
    # only.
    Capability.MANAGE_CONTENT: {ADMIN},
    # Deliberate change (4.4a plan §12.2, §8): §2.4 "View any participant's coin history: Participant, own".
    Capability.VIEW_OWN_COINS: {PART},
    # Deliberate change (4.4b plan section 11.3, 7): the §2.4 Coins rows for the Coin Manager and the Admin.
    # An Admin alone approves (FR-LDG-17); no named permission confers any of them (FR-RBAC-3a).
    Capability.VIEW_COIN_LEDGER: {ADMIN, COIN},  # "View any participant's coin history"
    Capability.ADJUST_COINS: {ADMIN, COIN},  # "Manual credit", "Manual debit", the request half of `A`
    Capability.APPROVE_COIN_ADJUSTMENTS: {ADMIN},  # the approval half of the two `A` rows
    # Deliberate change (4.6a1 plan §14.3, §10): §2.4 "Register for an event" and "View registrations: own"
    # (Participant only; 18 -> 20 capabilities, relative to the integration base).
    Capability.REGISTER_FOR_EVENTS: {PART},
    Capability.VIEW_OWN_REGISTRATIONS: {PART},
    # Deliberate change (4.12a plan section 13.2, 9): the §2.4 Redemption rows; 18 -> 22 capabilities.
    Capability.REDEEM_COINS: {PART},  # "Scan to redeem"
    Capability.OPERATE_STALL: {VENDOR},  # "Display stall QR"; "Manage inventory: S" (its own stall)
    Capability.OPERATE_ASSIGNED_STALL: {VOL},  # SRS §2.2.5 (4.12b2, O-7): operate an assigned stall
    Capability.MANAGE_INVENTORY: {ADMIN, COIN},  # FR-RDM-22 to 24
    Capability.MANAGE_VENDORS: {ADMIN},  # FR-RDM-4, 6, 10, 23, 24
    # Hostel accommodation: a participant requests a room; an Admin reviews the requests.
    Capability.REQUEST_ACCOMMODATION: {PART},
    Capability.MANAGE_ACCOMMODATION: {ADMIN},
    # Deliberate change (4.13d, owner decision D5): the offline emergency sheet has its own capability.
    Capability.DOWNLOAD_ACCOMMODATION_EMERGENCY_SHEET: {ADMIN},
    # Deliberate change (4.13a plan section 9): the paid booking's participant capability, beside PR #4's
    # `REQUEST_ACCOMMODATION`, so the intake-mode switch can never let one flow's permission open the other.
    Capability.APPLY_ACCOMMODATION: {PART},
    # Deliberate change (4.5 plan section 12.2, section 8): a participant pays for their own order; staff
    # never.
    Capability.MAKE_PAYMENTS: {PART},
    # Deliberate change (4.10 plan section 7 and 11.3, PR-18): §2.4 "Change coin rules" and §2.2.2 (a Coin
    # Manager may not change prediction bonuses without Admin approval) give Admin the market routes; a
    # participant stakes and reads their own (FR-PRD-8, 21). No named permission confers either (FR-RBAC-3a).
    Capability.MANAGE_PREDICTIONS: {ADMIN},
    Capability.PLACE_PREDICTIONS: {PART},
    # Deliberate change (4.9a; SRS §15.4a challenge pools): the Coin Manager configures pools and fees, only
    # an Admin approves, and the SideQuest Manager may also activate and retire.
    Capability.MANAGE_CHALLENGE_POOLS: {ADMIN, Role.SIDEQUEST_MANAGER, Role.COIN_MANAGER},
    Capability.APPROVE_CHALLENGE_POOLS: {ADMIN},
    Capability.ACTIVATE_CHALLENGE_POOLS: {ADMIN, Role.SIDEQUEST_MANAGER},
    # Deliberate change (4.7b1 plan AN-17; §2.4 "Publish announcements: Admin Y, every other role -";
    # ED-35, ED-C16): only an Admin manages announcements; a participant reads the feed and sets the email
    # preference.
    Capability.MANAGE_ANNOUNCEMENTS: {ADMIN},
    Capability.MANAGE_OWN_NOTIFICATIONS: {PART},
    # Deliberate change (4.14b1 RC-5; ED-35): reconciliation, close-out and exports are Admin only.
    Capability.MANAGE_RECONCILIATION: {ADMIN},
    Capability.EXPORT_FESTIVAL_DATA: {ADMIN},
    # Deliberate change (4.15b): the personal-data export and purge is Admin only.
    Capability.PURGE_PERSONAL_DATA: {ADMIN},
    # Deliberate change (4.6d1 plan RL-16; §2.4 "Cancel a registration: Admin Y, everyone else -"; ED-35,
    # ED-C16): only an Admin cancels a registration.
    Capability.CANCEL_REGISTRATIONS: {ADMIN},
    # Deliberate change (4.6d2 plan RL-15; ED-08, ED-09, ED-35): Admin only manages team rosters.
    Capability.MANAGE_TEAM_ROSTERS: {ADMIN},
    # Deliberate change (4.11b plan section 4; FR-TOP-20, FR-TOP-20a; ED-C6, ED-C1, ED-35): coin expiry
    # cohorts, their dry run, apply and the run list are Admin only; a Coin Manager must not apply an expiry.
    Capability.MANAGE_COIN_EXPIRY: {ADMIN},
    # Deliberate change (4.6e plan CI-4; SRS §2.4 "Scan QR for check-in": Admin Y, Coordinator S, Volunteer S;
    # FR-REG-32 and FR-REG-31 name Admin and Coordinators only for manual entry and the attendance read).
    # +3 capabilities. No named permission confers any (FR-RBAC-3a).
    Capability.CHECK_IN_PARTICIPANTS: {ADMIN, EC, VOL},
    Capability.RECORD_MANUAL_CHECKIN: {ADMIN, EC},
    Capability.VIEW_ATTENDANCE: {ADMIN, EC},
    # Deliberate change (4.14a1 plan AN-5; §2.4 "View analytics dashboard": the `S` cells of the other roles
    # are the owner's, plan C-1; ED-35, ED-C16): the Admin only.
    Capability.VIEW_ANALYTICS: {ADMIN},
    # Deliberate change (4.14d, C-1 and C-2; owner instruction of 17 December; ED-35, ED-C16): the §2.4 `S`
    # cells of the dashboard, and the Coordinator's export (FR-ANL-23). +2 capabilities.
    Capability.VIEW_SCOPED_DASHBOARD: {COIN, SQM, EC, VENDOR},
    Capability.EXPORT_EVENT_ROSTER: {EC},
    # Deliberate change (4.8a plan A.3, A.12; §2.4 "Configure SideQuest activities", "Configure attempt
    # limits",
    # "Start an attempt", FR-RBAC-3b; ED-C16, ED-C17): a capability only admits a role; the services decide
    # the named permission (an Event Coordinator needs SIDEQUEST_MANAGE to configure and PROCTOR to operate).
    # A Coin Manager has none (SQB-14). 32 -> 36 capabilities.
    Capability.CONFIGURE_SIDEQUEST: {ADMIN, SQM, EC},
    Capability.APPROVE_SIDEQUEST_LIMITS: {ADMIN},
    Capability.OPERATE_LAB: {ADMIN, SQM, EC, VOL},
    Capability.RECORD_RETROSPECTIVE_ATTEMPT: {ADMIN, SQM},
    # Deliberate change (4.8b plan B.3, B.12; FR-SQ-28, 29, 33, 35d): a role gate for the result import. A
    # Volunteer or Coordinator uploads only while a live PROCTOR counts (a Coordinator also with an
    # assignment) and an Event Coordinator reads files only with SIDEQUEST_REVIEW or an assignment: both
    # are judged in the service. 44 -> 47 capabilities.
    Capability.UPLOAD_RESULTS: {ADMIN, SQM, EC, VOL},
    Capability.BIND_RESULT_ROWS: {ADMIN, SQM},
    Capability.VIEW_RESULT_FILES: {ADMIN, SQM, EC},
    # Deliberate change (4.6f plan RF-15; SRS §2.4 "Submit event results": Admin Y, Coordinator S; "Finalise
    # winners": Admin only; §2.2.4 "cannot finalise winners"). +2 capabilities. No named permission confers
    # either (FR-RBAC-3a). `FINALISE_EVENTS` covers finalise, unfinalise, settle and unsettle.
    Capability.SUBMIT_EVENT_RESULTS: {ADMIN, EC},
    Capability.FINALISE_EVENTS: {ADMIN},
    # Deliberate change (4.6c2 plan §21; FR-TEAM-45, FR-TEAM-52, ED-08): read-only staff team rosters and
    # the at-risk report (+1 capability).
    Capability.VIEW_TEAM_ROSTERS: {ADMIN, EC},
    # Deliberate change (4.8c plan C.3, C.12; SQB-20): flags, review, attempt detail, force-settle and
    # evidence view. +5 capabilities (50 -> 55). Services judge PROCTOR, SIDEQUEST_REVIEW or assignment.
    Capability.FLAG_ATTEMPT: {ADMIN, SQM, EC, VOL},
    Capability.REVIEW_ATTEMPTS: {ADMIN, SQM, EC},
    Capability.VIEW_ATTEMPTS: {ADMIN, SQM, EC, VOL},
    Capability.FORCE_SETTLE_FLAGS: {ADMIN},
    Capability.VIEW_EVIDENCE: {ADMIN, SQM, EC},
    # Deliberate change (4.8d plan §1.3): leaderboards and day settlement (+4 capabilities, 55 -> 59).
    Capability.VIEW_SIDEQUEST_LEADERBOARD: {PART},
    Capability.VIEW_SIDEQUEST_BOARDS: {ADMIN, SQM, EC},
    Capability.CONFIGURE_LEADERBOARD_REWARDS: {ADMIN},
    Capability.SETTLE_SIDEQUEST_DAY: {ADMIN, SQM},
    # Deliberate change (4.8e plan §2.3): Mystery Quest (+5 capabilities, 61 -> 66).
    Capability.AUTHOR_MYSTERY_QUEST: {ADMIN, SQM, COIN},
    Capability.APPROVE_MYSTERY_QUEST: {ADMIN},
    Capability.ACTIVATE_MYSTERY_QUEST: {ADMIN, SQM},
    Capability.VERIFY_MYSTERY_COMPLETION: {ADMIN, SQM, EC, VOL},
    Capability.PLAY_MYSTERY_QUEST: {PART},
    # Slice 4.9b (SRS §15.4.3, FR-CHL-16): a participant takes their own challenge.
    Capability.TAKE_CHALLENGES: {PART},
    # Slice 4.9c (SRS §2.4; plan CL-20, CL-24): the Coin Manager monitors and never reviews; an Event
    # Coordinator reviews within a grant and has no platform-wide monitor.
    Capability.VIEW_CHALLENGE_ASSIGNMENTS: {ADMIN, SQM, Role.COIN_MANAGER},
    Capability.VERIFY_CHALLENGES: {ADMIN, SQM, EC},
}


@pytest.mark.srs("FR-RBAC-3d", scope="infrastructure")
def test_the_capability_table_matches_section_2_4_cell_by_cell():
    assert set(CAPABILITY_ROLES) == set(SRS_2_4) == set(Capability)
    for capability, expected in SRS_2_4.items():
        for role in Role.values:
            assert role_has(role, capability) is (role in expected), (capability, role)


# route -> roles admitted by the permission class before the swap (IsAdmin / IsAdminOrEventCoordinator)
ADMIN_ONLY = {ADMIN}
ADMIN_OR_EC = {ADMIN, EC}
ROUTES = [
    # Deliberate change, ED-C16 (SD-122): the five account routes were ADMIN_OR_EC (OD-11); Admin only now.
    ("GET", "/api/admin/accounts", ADMIN_ONLY),
    ("POST", "/api/admin/accounts", ADMIN_ONLY),
    ("POST", "/api/admin/accounts/999999/suspend", ADMIN_ONLY),
    ("POST", "/api/admin/accounts/999999/reinstate", ADMIN_ONLY),
    ("POST", "/api/admin/accounts/999999/credential-setup", ADMIN_ONLY),
    ("POST", "/api/admin/accounts/999999/role", ADMIN_ONLY),
    ("POST", "/api/admin/accounts/999999/recover", ADMIN_ONLY),
    ("POST", "/api/admin/accounts/999999/force-password-reset", ADMIN_ONLY),
    ("GET", "/api/admin/accounts/external", ADMIN_ONLY),
    ("POST", "/api/admin/accounts/external/999999/decision", ADMIN_ONLY),
    ("GET", "/api/admin/accounts/999999/id-document", ADMIN_ONLY),
    ("GET", "/api/admin/config", ADMIN_ONLY),
]


@pytest.mark.parametrize("role", Role.values)
def test_every_existing_route_admits_exactly_the_roles_it_admitted_before(role):
    api = signed_in(staff(role))
    for method, url, admitted in ROUTES:
        response = api.get(url) if method == "GET" else api.post(url, {})
        forbidden = response.status_code == 403 and response.json()["code"] == "FORBIDDEN"
        assert forbidden is (role not in admitted), (role, method, url, response.status_code)


def test_the_refusal_text_of_the_swapped_routes_is_unchanged():
    api = signed_in(staff(VOL))
    # Deliberate change, ED-C16 (SD-122): the accounts routes now refuse with the Admin-only text.
    assert api.get("/api/admin/accounts").json()["message"] == "Only an Admin may do this."
    assert api.get("/api/admin/accounts/external").json()["message"] == "Only an Admin may do this."
