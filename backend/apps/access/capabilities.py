"""The capability table: the Phase 2 rows of SRS §2.4 (Task 11, C-8).

A capability is a role-level ability (FR-RBAC-3d: "the permission matrix expresses role-level capability").
Named permissions from the catalogue (FR-RBAC-3a) are separate: they are grants held by an account, read by
`apps.access.selectors`. Services still decide the finer scope (for example an Event Coordinator's
Volunteer-only authority, OD-11); a capability only admits the role.

Also the two grant rules that depend only on roles (Task 11 plan §2):
- which roles may HOLD each grantable permission (`HOLDER_ROLES`; FR-RBAC-3a, FR-RBAC-8, C-2);
- which roles may GRANT and REVOKE each (`grantable_by`; §15.4a, §2.2.3, §2.2.4, C-2).
"""

from __future__ import annotations

from enum import StrEnum

from apps.accounts.models import Role

from .models import GrantablePermission


class Capability(StrEnum):
    CREATE_STAFF_ACCOUNT = "CREATE_STAFF_ACCOUNT"  # §2.4 "Create staff accounts"
    MANAGE_VOLUNTEERS = "MANAGE_VOLUNTEERS"  # "Add / remove Volunteers" (OD-11)
    APPROVE_EXTERNAL = "APPROVE_EXTERNAL"  # "Approve external participants"
    RECOVER_PARTICIPANT_ACCOUNT = "RECOVER_PARTICIPANT_ACCOUNT"  # ED-C4: not an SRS §2.4 row
    GRANT_PROCTOR = "GRANT_PROCTOR"  # "Grant / revoke Proctor permission"
    GRANT_ANY = "GRANT_ANY"  # every grantable permission (§15.4a)
    ISSUE_CREDENTIALS = "ISSUE_CREDENTIALS"  # setup link / temporary password (FR-RBAC-14e; SD-79)
    CONFIGURE_PLATFORM = "CONFIGURE_PLATFORM"  # "Configure festival calendar" and the other Admin rows
    VIEW_FULL_AUDIT = "VIEW_FULL_AUDIT"  # "View full audit log"
    VIEW_OWN_HISTORY = "VIEW_OWN_HISTORY"  # "View own action history"
    # Slice 4.3 (E-23). Capabilities admit a role; the events services decide scope under the event lock.
    MANAGE_EVENTS = "MANAGE_EVENTS"  # "Create / delete events", "Edit event parameters"
    VIEW_EVENTS = "VIEW_EVENTS"  # Coordinator: effectively assigned events only (E-11)
    EDIT_EVENT_SCHEDULE = "EDIT_EVENT_SCHEDULE"  # Coordinator: slots on own events (SD-103 O-2)
    ASSIGN_EVENT_STAFF = "ASSIGN_EVENT_STAFF"  # Admin: any; Coordinator: Volunteers on own events (FR-REG-25)
    # Slice 4.2a (CS-19): the §2.4 rows "Manage sponsors / speakers" and "Manage FAQ" (Admin only).
    MANAGE_CONTENT = "MANAGE_CONTENT"
    # Slice 4.4a (LG-21): §2.4 "View any participant's coin history: Participant, own". The Coin Manager's
    # rows are 4.4b's.
    VIEW_OWN_COINS = "VIEW_OWN_COINS"
    # Slice 4.4b (AJ-16, plan section 7): §2.4 Coins rows. A Coin Manager (and an Admin) looks up any
    # participant's coin history, requests a manual credit or debit, an adjustment or a reversal, and
    # cancels their own pending request; only an Admin approves or rejects a request (FR-LDG-16, 17).
    VIEW_COIN_LEDGER = "VIEW_COIN_LEDGER"  # "View any participant's coin history"
    ADJUST_COINS = "ADJUST_COINS"  # "Manual credit", "Manual debit", and the request half of the two `A` rows
    APPROVE_COIN_ADJUSTMENTS = "APPROVE_COIN_ADJUSTMENTS"  # the approval half of the two `A` rows
    # Slice 4.6a1 (plan section 10; SRS section 2.4 "Register for an event", "View registrations: own"). No
    # named permission confers either; checked before any lookup.
    REGISTER_FOR_EVENTS = "REGISTER_FOR_EVENTS"
    VIEW_OWN_REGISTRATIONS = "VIEW_OWN_REGISTRATIONS"
    # Slice 4.13a (plan section 9): SRS section 12. §2.4 has no accommodation row; §2.2 lets a participant
    # apply, and every staff action of §12 names Admin (ED-C13: no separate permission).
    APPLY_ACCOMMODATION = "APPLY_ACCOMMODATION"
    # Slice 4.12a (plan section 9; FR-RDM-4, 6, 10, 23, 24): the §2.4 Redemption rows. No named permission
    # confers any of them.
    REDEEM_COINS = "REDEEM_COINS"  # "Scan to redeem" (Participant)
    OPERATE_STALL = "OPERATE_STALL"  # "Display stall QR", "Manage inventory: S" (Vendor, its own stall)
    OPERATE_ASSIGNED_STALL = "OPERATE_ASSIGNED_STALL"  # §2.2.5: operate an assigned stall (Volunteer, O-7)
    MANAGE_INVENTORY = "MANAGE_INVENTORY"  # items, stock adjustments and the stock view (Coin Manager, Admin)
    MANAGE_VENDORS = "MANAGE_VENDORS"  # stalls, scope, threshold and assignments (Admin)
    # Hostel accommodation: a participant requests a room; an Admin reviews the requests.
    REQUEST_ACCOMMODATION = "REQUEST_ACCOMMODATION"
    MANAGE_ACCOMMODATION = "MANAGE_ACCOMMODATION"
    # Slice 4.13d (owner decision D5): the offline emergency sheet, the one download with welfare data.
    DOWNLOAD_ACCOMMODATION_EMERGENCY_SHEET = "DOWNLOAD_ACCOMMODATION_EMERGENCY_SHEET"
    # Slice 4.5 (plan section 8): a participant pays for their own order (SRS 15.4.2 payments; FR-PAY-1).
    MAKE_PAYMENTS = "MAKE_PAYMENTS"
    # Slice 4.6d1 (RL-16; SRS §2.4 "Cancel a registration: Admin Y, everyone else -"; ED-35, ED-C16). No named
    # permission confers it.
    CANCEL_REGISTRATIONS = "CANCEL_REGISTRATIONS"
    # Slice 4.6d2 (RL-16; FR-TEAM-42 "Admin may still intervene"; ED-09, ED-35, ED-C16): remove a member,
    # transfer leadership. Admin only; no named permission confers it.
    MANAGE_TEAM_ROSTERS = "MANAGE_TEAM_ROSTERS"
    # Slice 4.10 (PR-18; SRS §2.4 "Change coin rules", §2.2.2 "Coin Manager may not change prediction bonuses
    # without Admin approval"; FR-PRD-3). Admin runs every market route; a participant stakes and reads their
    # own. A Coin Manager has neither (AT-PRD-13).
    MANAGE_PREDICTIONS = "MANAGE_PREDICTIONS"
    PLACE_PREDICTIONS = "PLACE_PREDICTIONS"
    # Slice 4.7b1 (AN-17; SRS §2.4 "Publish announcements: Admin Y, every other role -"; ED-35, ED-C16). Only
    # an Admin manages announcements; a participant reads the dashboard feed and sets the announcement email
    # preference. No named permission confers either (FR-RBAC-3a).
    MANAGE_ANNOUNCEMENTS = "MANAGE_ANNOUNCEMENTS"
    MANAGE_OWN_NOTIFICATIONS = "MANAGE_OWN_NOTIFICATIONS"
    # Slice 4.14b1 (plan 4.14b RC-5; ED-35, ED-C16): reconciliation and the close-out are Admin only. Exports
    # move personal data out of the system (FR-ANL-22), so they have a capability of their own and the walk
    # and the security review can see the boundary. No named permission confers either (FR-RBAC-3a).
    MANAGE_RECONCILIATION = "MANAGE_RECONCILIATION"
    EXPORT_FESTIVAL_DATA = "EXPORT_FESTIVAL_DATA"
    # Slice 4.15b (NFR-PRIV-3, SD-94): the personal-data export and purge. Admin only, never grantable.
    PURGE_PERSONAL_DATA = "PURGE_PERSONAL_DATA"
    # Slice 4.11b (FR-TOP-20, FR-TOP-20a; ED-C6, ED-C1, ED-35): coin expiry cohorts, their dry run and
    # apply, and
    # the run list. Admin only, server-side; a Coin Manager must not set, change, extend or apply an expiry.
    MANAGE_COIN_EXPIRY = "MANAGE_COIN_EXPIRY"
    # Slice 4.6e (plan CI-4; SRS §2.4 "Scan QR for check-in": Admin Y, Event Coordinator S, Volunteer S;
    # §5.7). No named permission confers any of them (FR-RBAC-3a); the check-in service decides event scope.
    CHECK_IN_PARTICIPANTS = "CHECK_IN_PARTICIPANTS"  # scan, key lookup and key check-in (B-1)
    RECORD_MANUAL_CHECKIN = "RECORD_MANUAL_CHECKIN"  # free-text manual check-in (FR-REG-32): not a Volunteer
    VIEW_ATTENDANCE = "VIEW_ATTENDANCE"  # the per-event counts and list (FR-REG-31): not a Volunteer
    # Slice 4.14a1 (AN-5; SRS §2.4 "View analytics dashboard"; ED-35, ED-C16): the Admin only. The scoped `S`
    # cells of the other roles are the owner's (4.14 plan C-1); no named permission confers it (FR-RBAC-3a).
    VIEW_ANALYTICS = "VIEW_ANALYTICS"
    # Slice 4.14d (C-1, C-2; owner instruction of 17 December; ED-35, ED-C16): the §2.4 `S` cells. Each role
    # sees only its own module, assigned events or stall; the export is the Coordinator's (FR-ANL-23).
    VIEW_SCOPED_DASHBOARD = "VIEW_SCOPED_DASHBOARD"
    EXPORT_EVENT_ROSTER = "EXPORT_EVENT_ROSTER"
    # Slice 4.8a (plan A.3; SRS §2.4 "Configure SideQuest activities", "Configure attempt limits", "Start an
    # attempt"; FR-RBAC-3b; ED-C16, ED-C17). A capability only admits a role: the service then decides the
    # named permission, the scope and the state under lock. An Event Coordinator configures only while holding
    # `SIDEQUEST_MANAGE`, and operates the lab only while holding `PROCTOR` (SQB-1). A Coin Manager has none
    # (SQB-14).
    CONFIGURE_SIDEQUEST = "CONFIGURE_SIDEQUEST"
    APPROVE_SIDEQUEST_LIMITS = "APPROVE_SIDEQUEST_LIMITS"
    OPERATE_LAB = "OPERATE_LAB"
    RECORD_RETROSPECTIVE_ATTEMPT = "RECORD_RETROSPECTIVE_ATTEMPT"
    # Slice 4.8b (plan B.3; FR-SQ-28, 29, 33, 35d). Again a role gate only: a Volunteer or Event Coordinator
    # uploads only while a live `PROCTOR` counts for the session (an Event Coordinator also with an effective
    # assignment to the event), and an Event Coordinator sees result files only with `SIDEQUEST_REVIEW` or an
    # assignment. A participant is refused every one of these before the body is read (AT-SQ-14).
    UPLOAD_RESULTS = "UPLOAD_RESULTS"
    BIND_RESULT_ROWS = "BIND_RESULT_ROWS"
    VIEW_RESULT_FILES = "VIEW_RESULT_FILES"
    # Slice 4.6f (plan RF-15; SRS §2.4 "Submit event results": Admin Y, Coordinator S; "Finalise winners":
    # Admin only; §2.2.4 "cannot finalise winners"). No named permission confers either (FR-RBAC-3a). The
    # service decides a Coordinator's event scope under the assignment lock. `FINALISE_EVENTS` covers
    # finalise, unfinalise, settle and unsettle: authority that widens is Admin-only.
    SUBMIT_EVENT_RESULTS = "SUBMIT_EVENT_RESULTS"
    FINALISE_EVENTS = "FINALISE_EVENTS"
    # Slice 4.6c2 (plan §21; FR-TEAM-45, FR-TEAM-52, ED-08): read-only Coordinator/Admin team roster
    # and at-risk views. No named permission confers it; Coordinator scope lives in `events.scope`.
    VIEW_TEAM_ROSTERS = "VIEW_TEAM_ROSTERS"
    # Slice 4.8c (plan C.3; FR-SQ-39 to 53; FR-RBAC-3b, 10 to 12; ED-15 to 18; SQB-20).
    # Capabilities only admit a role; services judge PROCTOR, SIDEQUEST_REVIEW, or assignment under locks.
    FLAG_ATTEMPT = "FLAG_ATTEMPT"
    REVIEW_ATTEMPTS = "REVIEW_ATTEMPTS"
    VIEW_ATTEMPTS = "VIEW_ATTEMPTS"
    FORCE_SETTLE_FLAGS = "FORCE_SETTLE_FLAGS"
    VIEW_EVIDENCE = "VIEW_EVIDENCE"
    # Slice 4.8d (leaderboards and day settlement).
    VIEW_SIDEQUEST_LEADERBOARD = "VIEW_SIDEQUEST_LEADERBOARD"
    VIEW_SIDEQUEST_BOARDS = "VIEW_SIDEQUEST_BOARDS"
    CONFIGURE_LEADERBOARD_REWARDS = "CONFIGURE_LEADERBOARD_REWARDS"
    SETTLE_SIDEQUEST_DAY = "SETTLE_SIDEQUEST_DAY"
    # Slice 4.8e (plan §2.3; FR-SQ-54..58): Mystery Quest authoring, approval, activation,
    # staff verification, and participant play. Coin Manager edits own DRAFTs only (authoring route).
    AUTHOR_MYSTERY_QUEST = "AUTHOR_MYSTERY_QUEST"
    APPROVE_MYSTERY_QUEST = "APPROVE_MYSTERY_QUEST"
    ACTIVATE_MYSTERY_QUEST = "ACTIVATE_MYSTERY_QUEST"
    VERIFY_MYSTERY_COMPLETION = "VERIFY_MYSTERY_COMPLETION"
    PLAY_MYSTERY_QUEST = "PLAY_MYSTERY_QUEST"
    # Slice 4.9a (SRS §2.4: create pool, approve pool and fees, activate pool).
    MANAGE_CHALLENGE_POOLS = "MANAGE_CHALLENGE_POOLS"
    APPROVE_CHALLENGE_POOLS = "APPROVE_CHALLENGE_POOLS"
    ACTIVATE_CHALLENGE_POOLS = "ACTIVATE_CHALLENGE_POOLS"
    # Slice 4.9b (SRS §15.4.3: the participant's own challenge).
    TAKE_CHALLENGES = "TAKE_CHALLENGES"
    # Slice 4.9c (the assignment monitor; the reviewer's decision and evidence view).
    VIEW_CHALLENGE_ASSIGNMENTS = "VIEW_CHALLENGE_ASSIGNMENTS"
    VERIFY_CHALLENGES = "VERIFY_CHALLENGES"


_ADMIN = frozenset({Role.ADMIN})

CAPABILITY_ROLES: dict[Capability, frozenset[str]] = {
    Capability.CREATE_STAFF_ACCOUNT: _ADMIN,
    Capability.MANAGE_VOLUNTEERS: _ADMIN,  # OD-11 superseded by ED-C16 (SD-122): Admin only
    Capability.APPROVE_EXTERNAL: _ADMIN,
    Capability.RECOVER_PARTICIPANT_ACCOUNT: _ADMIN,  # ED-C4; no named permission confers it
    # ED-C17 (SD-123, 2026-12-11): only an Admin grants or revokes PROCTOR; supersedes the FR-RBAC-8
    # delegation to the SideQuest Manager and the Event Coordinator.
    Capability.GRANT_PROCTOR: _ADMIN,
    Capability.GRANT_ANY: _ADMIN,
    Capability.ISSUE_CREDENTIALS: _ADMIN,  # SD-79; the Coordinator reissue ended (ED-C16, SD-122)
    Capability.CONFIGURE_PLATFORM: _ADMIN,
    Capability.VIEW_FULL_AUDIT: _ADMIN,
    Capability.VIEW_OWN_HISTORY: frozenset(Role.values),
    Capability.MANAGE_EVENTS: _ADMIN,
    Capability.VIEW_EVENTS: frozenset({Role.ADMIN, Role.EVENT_COORDINATOR}),
    Capability.EDIT_EVENT_SCHEDULE: frozenset({Role.ADMIN, Role.EVENT_COORDINATOR}),
    Capability.ASSIGN_EVENT_STAFF: frozenset({Role.ADMIN, Role.EVENT_COORDINATOR}),
    Capability.MANAGE_CONTENT: _ADMIN,
    Capability.VIEW_OWN_COINS: frozenset({Role.PARTICIPANT}),
    # Slice 4.4b (AJ-16; SRS §2.4 Coins rows). No named permission confers any of them (FR-RBAC-3a).
    Capability.VIEW_COIN_LEDGER: frozenset({Role.ADMIN, Role.COIN_MANAGER}),
    Capability.ADJUST_COINS: frozenset({Role.ADMIN, Role.COIN_MANAGER}),
    Capability.APPROVE_COIN_ADJUSTMENTS: _ADMIN,
    Capability.REGISTER_FOR_EVENTS: frozenset({Role.PARTICIPANT}),
    Capability.VIEW_OWN_REGISTRATIONS: frozenset({Role.PARTICIPANT}),
    Capability.APPLY_ACCOMMODATION: frozenset({Role.PARTICIPANT}),  # 4.13a: the paid booking (BOOKING mode)
    Capability.REDEEM_COINS: frozenset({Role.PARTICIPANT}),
    Capability.OPERATE_STALL: frozenset({Role.VENDOR}),
    Capability.OPERATE_ASSIGNED_STALL: frozenset({Role.VOLUNTEER}),
    Capability.MANAGE_INVENTORY: frozenset({Role.ADMIN, Role.COIN_MANAGER}),
    Capability.MANAGE_VENDORS: _ADMIN,
    Capability.REQUEST_ACCOMMODATION: frozenset({Role.PARTICIPANT}),
    Capability.MANAGE_ACCOMMODATION: _ADMIN,
    Capability.DOWNLOAD_ACCOMMODATION_EMERGENCY_SHEET: _ADMIN,
    Capability.MAKE_PAYMENTS: frozenset({Role.PARTICIPANT}),  # 4.5; staff are refused
    Capability.CANCEL_REGISTRATIONS: _ADMIN,  # 4.6d1
    Capability.MANAGE_TEAM_ROSTERS: _ADMIN,  # 4.6d2
    # Slice 4.10 (PR-18). No named permission confers either (FR-RBAC-3a).
    Capability.MANAGE_PREDICTIONS: _ADMIN,
    Capability.PLACE_PREDICTIONS: frozenset({Role.PARTICIPANT}),
    # Slice 4.7b1 (AN-17).
    Capability.MANAGE_ANNOUNCEMENTS: _ADMIN,
    Capability.MANAGE_OWN_NOTIFICATIONS: frozenset({Role.PARTICIPANT}),
    # Slice 4.14b1 (RC-5).
    Capability.MANAGE_RECONCILIATION: _ADMIN,
    Capability.EXPORT_FESTIVAL_DATA: _ADMIN,
    Capability.PURGE_PERSONAL_DATA: _ADMIN,
    Capability.MANAGE_COIN_EXPIRY: _ADMIN,  # 4.11b: FR-TOP-20, FR-TOP-20a
    # Slice 4.6e (CI-4).
    Capability.CHECK_IN_PARTICIPANTS: frozenset({Role.ADMIN, Role.EVENT_COORDINATOR, Role.VOLUNTEER}),
    Capability.RECORD_MANUAL_CHECKIN: frozenset({Role.ADMIN, Role.EVENT_COORDINATOR}),
    Capability.VIEW_ATTENDANCE: frozenset({Role.ADMIN, Role.EVENT_COORDINATOR}),
    # Slice 4.14a1 (AN-5).
    Capability.VIEW_ANALYTICS: _ADMIN,
    # Slice 4.14d (C-1, C-2).
    Capability.VIEW_SCOPED_DASHBOARD: frozenset(
        {Role.COIN_MANAGER, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR, Role.VENDOR}
    ),
    Capability.EXPORT_EVENT_ROSTER: frozenset({Role.EVENT_COORDINATOR}),
    # Slice 4.8a. A participant, a Vendor and a Coin Manager are refused every lab route.
    Capability.CONFIGURE_SIDEQUEST: frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR}),
    Capability.APPROVE_SIDEQUEST_LIMITS: _ADMIN,
    Capability.OPERATE_LAB: frozenset(
        {Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR, Role.VOLUNTEER}
    ),
    Capability.RECORD_RETROSPECTIVE_ATTEMPT: frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER}),
    # Slice 4.8b.
    Capability.UPLOAD_RESULTS: frozenset(
        {Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR, Role.VOLUNTEER}
    ),
    Capability.BIND_RESULT_ROWS: frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER}),
    Capability.VIEW_RESULT_FILES: frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR}),
    # Slice 4.6f (RF-15).
    Capability.SUBMIT_EVENT_RESULTS: frozenset({Role.ADMIN, Role.EVENT_COORDINATOR}),
    Capability.FINALISE_EVENTS: _ADMIN,
    # Slice 4.6c2 (plan §21; ED-08).
    Capability.VIEW_TEAM_ROSTERS: frozenset({Role.ADMIN, Role.EVENT_COORDINATOR}),
    # Slice 4.8c (plan C.3).
    Capability.FLAG_ATTEMPT: frozenset(
        {Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR, Role.VOLUNTEER}
    ),
    Capability.REVIEW_ATTEMPTS: frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR}),
    Capability.VIEW_ATTEMPTS: frozenset(
        {Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR, Role.VOLUNTEER}
    ),
    Capability.FORCE_SETTLE_FLAGS: _ADMIN,
    Capability.VIEW_EVIDENCE: frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR}),
    # Slice 4.8d (plan §1.3). Neither CONFIGURE_LEADERBOARD_REWARDS nor SETTLE_SIDEQUEST_DAY has a grant.
    Capability.VIEW_SIDEQUEST_LEADERBOARD: frozenset({Role.PARTICIPANT}),
    Capability.VIEW_SIDEQUEST_BOARDS: frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR}),
    Capability.CONFIGURE_LEADERBOARD_REWARDS: _ADMIN,
    Capability.SETTLE_SIDEQUEST_DAY: frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER}),
    # Slice 4.8e (plan §2.3).
    Capability.AUTHOR_MYSTERY_QUEST: frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.COIN_MANAGER}),
    Capability.APPROVE_MYSTERY_QUEST: _ADMIN,
    Capability.ACTIVATE_MYSTERY_QUEST: frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER}),
    Capability.VERIFY_MYSTERY_COMPLETION: frozenset(
        {Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR, Role.VOLUNTEER}
    ),
    Capability.PLAY_MYSTERY_QUEST: frozenset({Role.PARTICIPANT}),
    # Slice 4.9a.
    Capability.MANAGE_CHALLENGE_POOLS: frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.COIN_MANAGER}),
    Capability.APPROVE_CHALLENGE_POOLS: _ADMIN,
    Capability.ACTIVATE_CHALLENGE_POOLS: frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER}),
    # Slice 4.9b.
    Capability.TAKE_CHALLENGES: frozenset({Role.PARTICIPANT}),
    # Slice 4.9c (CL-20, CL-24).
    Capability.VIEW_CHALLENGE_ASSIGNMENTS: frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.COIN_MANAGER}),
    Capability.VERIFY_CHALLENGES: frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR}),
}


def role_has(role: str, capability: Capability) -> bool:
    return role in CAPABILITY_ROLES[capability]


# --- Who may hold a grantable permission (C-2) -------------------------------------------------------------

HOLDER_ROLES: dict[str, frozenset[str]] = {
    # FR-RBAC-8: an existing SideQuest Manager, Event Coordinator or (approved) Volunteer.
    GrantablePermission.PROCTOR: frozenset({Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR, Role.VOLUNTEER}),
    # FR-RBAC-3a / AT-RBAC-18, 19: an Event Coordinator holds the SideQuest permissions.
    GrantablePermission.SIDEQUEST_MANAGE: frozenset({Role.EVENT_COORDINATOR}),
    GrantablePermission.SIDEQUEST_REVIEW: frozenset({Role.EVENT_COORDINATOR}),
}


def role_may_hold(role: str, permission: str) -> bool:
    return role in HOLDER_ROLES.get(permission, frozenset())


# --- Who may grant and revoke (C-2) ------------------------------------------------------------------------


def grantable_by(actor_role: str) -> frozenset[str]:
    """The permissions an account in `actor_role` may grant and revoke."""
    if role_has(actor_role, Capability.GRANT_ANY):
        return frozenset(HOLDER_ROLES)
    if role_has(actor_role, Capability.GRANT_PROCTOR):
        return frozenset({GrantablePermission.PROCTOR.value})
    return frozenset()


def in_authority(actor_role: str, target_role: str) -> bool:
    """Whether an account with `target_role` is within `actor_role`'s grant authority: an Admin reaches every
    account; a SideQuest Manager every role that may hold Proctor; an Event Coordinator Volunteers only
    (§2.2.4, prov.). Being in authority does not make the target eligible for a given permission."""
    if role_has(actor_role, Capability.GRANT_ANY):
        return True
    if actor_role == Role.EVENT_COORDINATOR:
        return target_role == Role.VOLUNTEER
    if role_has(actor_role, Capability.GRANT_PROCTOR):
        return role_may_hold(target_role, GrantablePermission.PROCTOR)
    return False
