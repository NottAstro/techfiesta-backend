"""The route registry: every route, its methods, and the exact set an anonymous caller may reach (Task 14).

FR-API-2 ("endpoints fall into three access classes"; SRS section 15.1) is evidenced here at infrastructure
scope: the registry pins what exists today, so that a route added later (or one made public by a slip) fails
a test and has to be added deliberately, with its access class reviewed.

- (a) the inventory: the exact (URL name, methods) pairs of every route in `config.urls`;
- (b) the public set (committee ruling C-17): the views an anonymous caller can reach, read from each
  view's own permission classes, must be exactly the approved list. It pins existing behaviour, not a rule;
- (c) the behaviour: an anonymous caller who holds a valid CSRF token sends every method to every route and
  gets 401 AUTHENTICATION_REQUIRED, except on the public set (never refused for authentication) and the /api
  catch-all (404).

Requests go through the real middleware with CSRF enforced; the walk reads the resolver, so a new route is
tried automatically and fails the exact-set assertions until it is added below.
"""

from __future__ import annotations

import pytest
from django.contrib.auth.models import AnonymousUser
from django.http import HttpRequest
from django.urls import resolve
from rest_framework.request import Request

from apps.accounts.models import AccountSession
from apps.accounts.services import password as password_service
from tests.accounts.auth_api import Api
from tests.security.routes import ALL_METHODS, walk

pytestmark = pytest.mark.django_db
URLCONF = "config.urls"
CATCH_ALL = "api-not-found"
DRF_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")

# Every route in config.urls, with the HTTP methods its view handles (HEAD and OPTIONS come with the view).
# The catch-all is a plain Django view that answers every method with 404.
EXPECTED_INVENTORY: dict[str, frozenset[str]] = {
    "health": frozenset({"GET"}),
    "admin-config": frozenset({"GET", "PATCH"}),
    # Deliberate change (4.1 plan 10.2): +1 public route and +4 admin routes.
    "public-fest": frozenset({"GET"}),
    "admin-campuses": frozenset({"GET", "POST"}),
    "admin-campus": frozenset({"PATCH"}),
    "admin-event-categories": frozenset({"GET", "POST"}),
    "admin-event-category": frozenset({"PATCH"}),
    # Deliberate change (4.3 plan §12.1, §6.1): +13 admin routes (4 exhibit, 9 event), all non-public.
    "admin-exhibits": frozenset({"GET", "POST"}),
    "admin-exhibit": frozenset({"GET", "PATCH"}),
    "admin-exhibit-archive": frozenset({"POST"}),
    "admin-exhibit-restore": frozenset({"POST"}),
    "admin-events": frozenset({"GET", "POST"}),
    "admin-event": frozenset({"GET", "PATCH"}),
    "admin-event-schedule": frozenset({"PUT"}),
    "admin-event-transition": frozenset({"POST"}),
    "admin-event-archive": frozenset({"POST"}),
    "admin-event-restore": frozenset({"POST"}),
    "admin-event-blockers": frozenset({"GET"}),
    "admin-event-staff": frozenset({"GET", "POST"}),
    "admin-event-staff-remove": frozenset({"POST"}),
    # Deliberate change (4.6d1 plan RL-3, section 8): +2 admin routes, the event cancellation (with its dry
    # run) and its progress read; Admin only, non-public.
    "admin-event-cancel": frozenset({"POST"}),
    "admin-event-cancellation": frozenset({"GET"}),
    # 4.6d1 (RL-9): +1 admin route, one registration's cancellation; Admin only, non-public.
    "admin-registration-cancel": frozenset({"POST"}),
    # 4.6d2 (RL-12..RL-14): +3 admin routes, team cancel, member removal, leadership transfer.
    "admin-team-cancel": frozenset({"POST"}),
    "admin-team-member-remove": frozenset({"POST"}),
    "admin-team-leader": frozenset({"POST"}),
    # 4.6c2 (plan §21; FR-TEAM-45, FR-TEAM-51, FR-TEAM-52, ED-08): +5 admin routes, team roster reads,
    # at-risk report, and registration review flags.
    "admin-event-teams": frozenset({"GET"}),
    "admin-event-teams-at-risk": frozenset({"GET"}),
    "admin-team": frozenset({"GET"}),
    "admin-registration-review-flags": frozenset({"GET"}),
    "admin-registration-review-flag-resolve": frozenset({"POST"}),
    # Deliberate change (4.7a plan §12.1, §6): +6 admin routes (5 template, 1 email log), all non-public.
    "admin-email-templates": frozenset({"GET"}),
    "admin-email-template": frozenset({"GET", "PUT"}),
    "admin-email-template-reset": frozenset({"POST"}),
    "admin-email-template-preview": frozenset({"POST"}),
    "admin-email-template-versions": frozenset({"GET"}),
    "admin-email-log": frozenset({"GET"}),
    # Deliberate change (4.2a plan §12.1, §6): +15 routes. Four are public (GET only: the three content
    # lists and the image route) and eleven are Admin routes (MANAGE_CONTENT).
    "public-sponsors": frozenset({"GET"}),
    "public-speakers": frozenset({"GET"}),
    "public-faq": frozenset({"GET"}),
    "public-content-image": frozenset({"GET"}),
    # Deliberate change (4.2b plan §10.1, EF-1): +3 public routes (GET only): the event list, the event
    # detail and the schedule. 71 -> 74 entries.
    "public-events": frozenset({"GET"}),
    "public-event": frozenset({"GET"}),
    "public-schedule": frozenset({"GET"}),
    "admin-sponsor-tiers": frozenset({"GET", "POST"}),
    "admin-sponsor-tier": frozenset({"GET", "PATCH", "DELETE"}),
    "admin-sponsors": frozenset({"GET", "POST"}),
    "admin-sponsor": frozenset({"GET", "PATCH", "DELETE"}),
    "admin-sponsor-logo": frozenset({"PUT", "DELETE"}),
    "admin-speakers": frozenset({"GET", "POST"}),
    "admin-speaker": frozenset({"GET", "PATCH", "DELETE"}),
    "admin-speaker-photo": frozenset({"PUT", "DELETE"}),
    "admin-faq-entries": frozenset({"GET", "POST"}),
    "admin-faq-entry": frozenset({"GET", "PATCH", "DELETE"}),
    "admin-content-image": frozenset({"GET"}),
    # Deliberate change (4.4a plan §12.2, §7): +2 participant routes (GET only), non-public. 74 -> 76 entries.
    "coins-balance": frozenset({"GET"}),
    "coins-history": frozenset({"GET"}),
    # Deliberate change (4.4b plan section 11.3, 6.1): +12 staff coin routes (13 name-method pairs), all
    # non-public. 76 -> 88 entries.
    "admin-coins-adjust": frozenset({"POST"}),
    "admin-coins-adjustments": frozenset({"GET"}),
    "admin-coins-adjustment-approve": frozenset({"POST"}),
    "admin-coins-adjustment-reject": frozenset({"POST"}),
    "admin-coins-adjustment-cancel": frozenset({"POST"}),
    "admin-coins-reversals": frozenset({"GET", "POST"}),
    "admin-coins-reversal-approve": frozenset({"POST"}),
    "admin-coins-reversal-reject": frozenset({"POST"}),
    "admin-coins-reversal-cancel": frozenset({"POST"}),
    # 4.11b: the coin expiry routes (Admin only).
    "admin-coin-expiry-cohorts": frozenset({"GET", "POST"}),
    "admin-coin-expiry-dry-run": frozenset({"GET"}),
    "admin-coin-expiry-apply": frozenset({"POST"}),
    "admin-coin-expiry-runs": frozenset({"GET"}),
    "admin-coin-expiry-run": frozenset({"GET"}),
    "admin-coins-participant": frozenset({"GET"}),
    "admin-coins-participant-history": frozenset({"GET"}),
    "admin-coins-entry": frozenset({"GET"}),
    # Deliberate change (4.6a1 plan §14.3, §9): +5 participant routes (6 name-method pairs), all non-public.
    "registrations-validate": frozenset({"POST"}),
    "registrations": frozenset({"GET", "POST"}),
    "registration": frozenset({"GET"}),
    "orders": frozenset({"GET"}),
    "admin-event-registrations": frozenset({"GET"}),  # 4.6a2
    "admin-registration": frozenset({"GET"}),  # 4.6a2
    "order": frozenset({"GET"}),
    # Deliberate change (4.6c1 plan 13.4, §8): +7 participant routes (the lookup, the team, its roster,
    # and the
    # invitations), all non-public.
    "teams-lookup": frozenset({"GET"}),
    "team": frozenset({"GET"}),
    "team-members": frozenset({"POST"}),
    "team-member": frozenset({"DELETE"}),
    "invitations": frozenset({"GET"}),
    "invitation-accept": frozenset({"POST"}),
    "invitation-decline": frozenset({"POST"}),
    # Deliberate change (4.6e plan section 6, CI-5): +5 routes (the desk's four under /api/staff/checkin and
    # the attendance read), all non-public.
    "staff-checkin-events": frozenset({"GET"}),
    "staff-checkin-lookup": frozenset({"POST"}),
    "staff-checkin-scan": frozenset({"POST"}),
    "staff-checkin-manual": frozenset({"POST"}),
    "admin-event-attendance": frozenset({"GET"}),
    # Deliberate change (4.6f plan section 6): +6 routes (results read and submit, the candidate picker,
    # and the
    # four Admin-only lifecycle moves), all non-public.
    "admin-event-results": frozenset({"GET", "POST"}),
    "admin-event-result-candidates": frozenset({"GET"}),
    "admin-event-finalize": frozenset({"POST"}),
    "admin-event-unfinalize": frozenset({"POST"}),
    "admin-event-settle": frozenset({"POST"}),
    "admin-event-unsettle": frozenset({"POST"}),
    # Deliberate change (4.12a plan section 13.2, 8.1): +18 routes (participant, stall and staff), all
    # non-public. 88 -> 106 entries.
    "redemptions-scan": frozenset({"POST"}),
    "redemptions": frozenset({"GET", "POST"}),
    "redemption-detail": frozenset({"GET", "DELETE"}),
    "vendor-stall": frozenset({"GET"}),
    "vendor-stall-qr": frozenset({"GET"}),
    "vendor-holds": frozenset({"GET"}),
    "vendor-redemption-lookup": frozenset({"POST"}),
    "vendor-redemption-confirm": frozenset({"POST"}),
    "vendor-inventory": frozenset({"GET"}),
    "admin-vendors": frozenset({"GET", "POST"}),
    "admin-vendor": frozenset({"GET", "PATCH"}),
    "admin-vendor-state": frozenset({"POST"}),
    "admin-vendor-qr-rotate": frozenset({"POST"}),
    "admin-inventory-items": frozenset({"GET", "POST"}),
    "admin-inventory-item": frozenset({"GET", "PATCH"}),
    "admin-inventory-item-vendors": frozenset({"PUT"}),
    "admin-inventory-item-adjustments": frozenset({"GET", "POST"}),
    "admin-inventory-stock": frozenset({"GET"}),
    # Deliberate change (4.12b1 plan section 4): +5 routes, all non-public: the stall's own settlement, the
    # settlement and reconciliation reads, and the two Admin exports.
    "vendor-settlement": frozenset({"GET"}),
    "admin-redemption-settlement": frozenset({"GET"}),
    "admin-redemption-reconciliation": frozenset({"GET"}),
    "admin-redemption-export-settlement": frozenset({"GET"}),
    "admin-redemption-export-inventory": frozenset({"GET"}),
    # Deliberate change (4.12b2 plan §D.3): +3 routes, all non-public.
    "vendor-redemptions": frozenset({"GET"}),
    "admin-vendor-operators": frozenset({"GET", "POST"}),
    "admin-vendor-operator-end": frozenset({"POST"}),
    # Deliberate change (4.5 plan section 12.2, section 8): +3 routes (payment initiation and detail for a
    # participant, and the gateway webhook, which is public to the resolver). 88 -> 91 entries.
    "payments-initiate": frozenset({"POST"}),
    "payments-detail": frozenset({"GET"}),
    "payments-webhook": frozenset({"POST"}),
    # Deliberate change (4.11a plan section 13.3, TU-9): +3 routes for a participant (the terms, initiation
    # and detail of a top-up), all non-public.
    "topups-terms": frozenset({"GET"}),
    "topups-initiate": frozenset({"POST"}),
    "topups-detail": frozenset({"GET"}),
    # Deliberate change (4.11a2 §C.3, §C.12): +2 staff top-up routes (VIEW_COIN_LEDGER), non-public.
    "admin-topups": frozenset({"GET"}),
    "admin-topups-availability": frozenset({"GET"}),
    "admin-topup": frozenset({"GET"}),
    # Deliberate change (4.10 plan section 6, 11.3): +9 names (11 name-method pairs), all non-public: three
    # participant routes and six Admin routes. 88 -> 97 entries.
    "predictions-markets": frozenset({"GET"}),
    "predictions-stake": frozenset({"POST"}),
    "predictions-mine": frozenset({"GET"}),
    "admin-predictions-markets": frozenset({"GET", "POST"}),
    "admin-predictions-market": frozenset({"GET", "PATCH"}),
    "admin-predictions-market-open": frozenset({"POST"}),
    "admin-predictions-market-close": frozenset({"POST"}),
    "admin-predictions-market-settle": frozenset({"POST"}),
    "admin-predictions-market-void": frozenset({"POST"}),
    # 4.9a challenge pools (SRS §15.4a).
    "admin-challenge-pools": frozenset({"GET", "POST"}),
    "admin-challenge-pool": frozenset({"GET", "PATCH"}),
    "admin-challenge-definitions": frozenset({"POST"}),
    "admin-challenge-definition": frozenset({"PATCH"}),
    "admin-challenge-pool-fee": frozenset({"POST"}),
    "admin-challenge-pool-submit": frozenset({"POST"}),
    "admin-challenge-pool-approve": frozenset({"POST"}),
    "admin-challenge-pool-reject": frozenset({"POST"}),
    "admin-challenge-pool-activate": frozenset({"POST"}),
    "admin-challenge-pool-retire": frozenset({"POST"}),
    # Deliberate change (4.7b1 plan 8, 13.4): +7 names (8 name-method pairs). One is public (GET only: the
    # active announcements); the dashboard feed and the preferences are participant routes; four are Admin
    # routes (MANAGE_ANNOUNCEMENTS). 97 -> 104 entries.
    "public-announcements": frozenset({"GET"}),
    "dashboard-announcements": frozenset({"GET"}),
    "notification-preferences": frozenset({"GET", "PUT"}),
    "admin-announcements": frozenset({"GET", "POST"}),
    "admin-announcement": frozenset({"GET", "PATCH"}),
    "admin-announcement-unpublish": frozenset({"POST"}),
    "admin-announcement-deliveries": frozenset({"GET"}),
    # Deliberate change (4.14a1 plan A.3): +7 names, GET only, all Admin routes (VIEW_ANALYTICS). 104 -> 111.
    "admin-analytics-dashboard": frozenset({"GET"}),
    "admin-analytics-funnel": frozenset({"GET"}),
    "admin-analytics-circulation": frozenset({"GET"}),
    "admin-analytics-holds": frozenset({"GET"}),
    "admin-analytics-staff-activity": frozenset({"GET"}),
    "admin-analytics-coin-managers": frozenset({"GET"}),
    "admin-analytics-indicators": frozenset({"GET"}),
    "admin-analytics-oversight": frozenset({"GET"}),
    # Deliberate change (FR-ANL-3, AT-ANL-06): +2 names, GET only, the record listings behind two dashboard
    # figures. Admin only (VIEW_ANALYTICS with the capability that covers the records).
    "admin-analytics-redemptions": frozenset({"GET"}),
    "admin-analytics-issued-coins": frozenset({"GET"}),
    # One route for every other figure's records (FR-ANL-3); each dataset needs its own capability too.
    "admin-analytics-records": frozenset({"GET"}),
    # Deliberate change (4.8a plan A.3, A.12): +24 names (31 name-method pairs), all non-public: 16 Admin
    # configuration routes and 8 lab-desk routes under /api/staff/sidequest. 104 -> 128 entries.
    "admin-sidequest-settings": frozenset({"GET", "PATCH"}),
    "admin-sidequest-activities": frozenset({"GET", "POST"}),
    "admin-sidequest-activity": frozenset({"PATCH"}),
    "admin-sidequest-tiers": frozenset({"GET", "POST"}),
    "admin-sidequest-tier": frozenset({"PATCH"}),
    "admin-sidequest-terminals": frozenset({"GET", "POST"}),
    "admin-sidequest-terminal": frozenset({"PATCH"}),
    "admin-sidequest-windows": frozenset({"GET"}),
    "admin-sidequest-window": frozenset({"GET", "PUT"}),
    "admin-sidequest-limits": frozenset({"GET", "POST"}),
    "admin-sidequest-limit-approve": frozenset({"POST"}),
    "admin-sidequest-limit-reject": frozenset({"POST"}),
    "admin-sidequest-overrides": frozenset({"GET", "POST"}),
    "admin-sidequest-override-approve": frozenset({"POST"}),
    "admin-sidequest-override-reject": frozenset({"POST"}),
    "admin-sidequest-handle": frozenset({"PUT"}),
    "staff-sidequest-sessions": frozenset({"GET", "POST"}),
    "staff-sidequest-session-close": frozenset({"POST"}),
    "staff-sidequest-board": frozenset({"GET"}),
    "staff-sidequest-lookup": frozenset({"POST"}),
    "staff-sidequest-checkin": frozenset({"POST"}),
    "staff-sidequest-attempts": frozenset({"POST"}),
    "staff-sidequest-retrospective": frozenset({"POST"}),
    "staff-sidequest-attempt-finish": frozenset({"POST"}),
    # Deliberate change (4.14b1 B.3, RC-5): +12 names (13 name-method pairs), all non-public Admin routes.
    # Deliberate change (4.15b): the personal-data export routes, all Admin only.
    "admin-privacy-purge-preview": frozenset({"POST"}),
    "admin-privacy-attestations": frozenset({"GET", "POST"}),
    "admin-privacy-purge-runs": frozenset({"GET", "POST"}),
    "admin-privacy-purge-run": frozenset({"GET"}),
    "admin-privacy-purge-run-export": frozenset({"POST"}),
    "admin-privacy-purge-run-cancel": frozenset({"POST"}),
    "admin-privacy-purge-run-start": frozenset({"POST"}),
    "admin-privacy-purge-run-halt": frozenset({"POST"}),
    "admin-privacy-purge-run-resume": frozenset({"POST"}),
    "admin-privacy-purge-run-close": frozenset({"POST"}),
    "admin-reconciliation-summary": frozenset({"GET"}),
    "admin-reconciliation-runs": frozenset({"GET", "POST"}),
    "admin-reconciliation-run": frozenset({"GET"}),
    "admin-reconciliation-orders": frozenset({"GET"}),
    "admin-reconciliation-shortfalls": frozenset({"GET"}),
    "admin-reconciliation-vendors": frozenset({"GET"}),
    "admin-reconciliation-payment-apply": frozenset({"POST"}),
    "admin-reconciliation-acknowledgements": frozenset({"POST"}),
    "admin-reconciliation-closeout-preview": frozenset({"POST"}),
    "admin-reconciliation-closeout-close": frozenset({"POST"}),
    "admin-reconciliation-closeout-reopen": frozenset({"POST"}),
    "admin-reconciliation-closeout": frozenset({"GET"}),
    "admin-exports": frozenset({"GET"}),
    # Deliberate change (4.14d, C-1 and C-2): +3 admin routes for scoped staff roles, all non-public.
    "admin-staff-dashboard": frozenset({"GET"}),
    "admin-event-export": frozenset({"POST"}),
    "admin-event-export-download": frozenset({"POST"}),
    # Deliberate change (4.8b plan B.3, B.12): +6 names (7 name-method pairs), all non-public: the result
    # import, the file list and report, the raw download, the unmatched rows and the manual bind.
    "staff-sidequest-results-import": frozenset({"POST"}),
    "staff-sidequest-results-unmatched": frozenset({"GET"}),
    "staff-sidequest-results": frozenset({"GET"}),
    "staff-sidequest-result-row-bind": frozenset({"POST"}),
    "staff-sidequest-result": frozenset({"GET"}),
    "staff-sidequest-result-download": frozenset({"GET"}),
    # Deliberate change (4.8c plan C.3, C.12): +14 names, all non-public: attempt flags, post-reward
    # resolutions, notes, evidence attachment download, review queue/decisions, bulk approve, Admin
    # force-settle and reversals due.
    "staff-sidequest-attempt": frozenset({"GET"}),
    "staff-sidequest-attempt-flag": frozenset({"POST"}),
    "staff-sidequest-attempt-notes": frozenset({"POST"}),
    "staff-sidequest-attempt-review": frozenset({"POST"}),
    "staff-sidequest-attempt-force-settle": frozenset({"POST"}),
    "staff-sidequest-review": frozenset({"GET"}),
    "staff-sidequest-review-bulk-approve": frozenset({"POST"}),
    "staff-sidequest-flags-unresolved": frozenset({"GET"}),
    "staff-sidequest-flags-decided": frozenset({"GET"}),
    "staff-sidequest-flag-resolve": frozenset({"POST"}),
    "staff-sidequest-reversals-due": frozenset({"GET"}),
    "staff-sidequest-reversal-due-file": frozenset({"POST"}),
    "staff-sidequest-reversal-due-waive": frozenset({"POST"}),
    "staff-sidequest-evidence-download": frozenset({"GET"}),
    # Deliberate change (4.8d plan §1.3): +7 names, all non-public: participant leaderboard, staff boards,
    # Admin reward configuration read/save, day settlement preview/execute, and derived amendments.
    "sidequest-leaderboard": frozenset({"GET"}),
    "staff-sidequest-leaderboards": frozenset({"GET"}),
    "admin-sidequest-leaderboards-config": frozenset({"GET"}),
    "admin-sidequest-leaderboards-config-save": frozenset({"PUT"}),
    "staff-sidequest-day-settlement": frozenset({"GET"}),
    "staff-sidequest-day-settle": frozenset({"POST"}),
    "staff-sidequest-day-amendments": frozenset({"GET"}),
    # Deliberate change (4.8e plan §2.3; SRS §7.10, §15.4a): +14 names, all non-public: Mystery Quest levels,
    # config lifecycle (draft/submit/approve/reject/activate/retire), staff verify & import, participant play.
    "admin-sidequest-mystery-levels": frozenset({"GET", "POST"}),
    "admin-sidequest-mystery-level": frozenset({"PATCH"}),
    "admin-sidequest-mystery-list": frozenset({"GET", "POST"}),
    "admin-sidequest-mystery-detail": frozenset({"GET", "PATCH"}),
    "admin-sidequest-mystery-submit": frozenset({"POST"}),
    "admin-sidequest-mystery-approve": frozenset({"POST"}),
    "admin-sidequest-mystery-reject": frozenset({"POST"}),
    "admin-sidequest-mystery-activate": frozenset({"POST"}),
    "admin-sidequest-mystery-retire": frozenset({"POST"}),
    "staff-sidequest-mystery-verify": frozenset({"POST"}),
    "staff-sidequest-mystery-import": frozenset({"POST"}),
    "sidequest-mystery-today": frozenset({"GET"}),
    "sidequest-mystery-answer": frozenset({"POST"}),
    "sidequest-mystery-photo": frozenset({"POST"}),
    # Slice 4.9b (SRS 15.4.3): the participant challenge routes.
    "challenge-current": frozenset({"GET"}),
    "challenge-accept": frozenset({"POST"}),
    "challenge-reject": frozenset({"POST"}),
    # Slice 4.9c (SRS §15.4.3, §15.4a): evidence, and the staff monitor, decision and evidence view.
    "challenge-evidence": frozenset({"POST"}),
    "staff-challenge-assignments": frozenset({"GET"}),
    "staff-challenge-assignment": frozenset({"GET"}),
    "staff-challenge-verify": frozenset({"POST"}),
    "staff-challenge-evidence": frozenset({"GET"}),
    "auth-me": frozenset({"GET"}),
    "auth-profile": frozenset({"PATCH"}),
    "auth-login": frozenset({"POST"}),
    "auth-logout": frozenset({"POST"}),
    "auth-signup-nmims": frozenset({"POST"}),
    "auth-otp-verify": frozenset({"POST"}),
    "auth-otp-resend": frozenset({"POST"}),
    "auth-signup-external": frozenset({"POST"}),
    "auth-password-change": frozenset({"POST"}),
    "auth-password-reset-request": frozenset({"POST"}),
    "auth-password-reset-verify": frozenset({"POST"}),
    "auth-password-reset-complete": frozenset({"POST"}),
    "auth-password-setup": frozenset({"POST"}),
    "admin-accounts": frozenset({"GET", "POST"}),
    "admin-account-lookup": frozenset({"GET"}),
    "admin-account-suspend": frozenset({"POST"}),
    "admin-account-reinstate": frozenset({"POST"}),
    "admin-account-role": frozenset({"POST"}),
    "admin-account-recover": frozenset({"POST"}),  # ED-C4
    "admin-external-queue": frozenset({"GET"}),
    "admin-external-decision": frozenset({"POST"}),
    "admin-credential-setup": frozenset({"POST"}),
    "admin-force-password-reset": frozenset({"POST"}),
    "admin-id-document": frozenset({"GET"}),
    "admin-permission-grant": frozenset({"POST"}),
    "admin-permission-revoke": frozenset({"POST"}),
    "admin-account-grants": frozenset({"GET"}),
    "audit-mine": frozenset({"GET"}),
    "admin-audit": frozenset({"GET"}),
    "admin-audit-export": frozenset({"GET"}),
    # Deliberate change (hostel accommodation): the participant's own request and the Admin review. All
    # non-public.
    "accommodation-request": frozenset({"GET", "PUT", "DELETE"}),
    "accommodation-requests": frozenset({"GET"}),
    "accommodation-summary": frozenset({"GET"}),
    # Deliberate change (4.13a CADO-05): the per-record, audited read of a hostel request's sensitive text.
    "accommodation-request-welfare": frozenset({"POST"}),
    "accommodation-decision": frozenset({"PATCH"}),
    # Deliberate change (4.13a plan section 8.1 and 13.3): the paid booking, +18 routes, all non-public
    # (participant routes need APPLY_ACCOMMODATION, Admin routes MANAGE_ACCOMMODATION).
    "accommodation-config": frozenset({"GET"}),
    "accommodation-preference": frozenset({"GET", "PUT"}),
    "accommodation-me": frozenset({"GET"}),
    "accommodation-applications": frozenset({"GET", "POST"}),
    "accommodation-application": frozenset({"GET"}),
    "accommodation-welfare-mine": frozenset({"GET", "PUT"}),
    "admin-accommodation-settings": frozenset({"GET", "PATCH"}),
    "admin-accommodation-gender-options": frozenset({"GET", "POST"}),
    "admin-accommodation-gender-option": frozenset({"PATCH"}),
    "admin-accommodation-applications": frozenset({"GET"}),
    "admin-accommodation-application": frozenset({"GET"}),
    "admin-accommodation-application-confirm": frozenset({"POST"}),
    "admin-accommodation-application-reject": frozenset({"POST"}),
    "admin-accommodation-application-welfare": frozenset({"POST"}),
    # 4.13e (owner decisions ED-C49, ED-C51): the cash record of the warden's money, Admin only.
    "admin-accommodation-cash": frozenset({"GET"}),
    "admin-accommodation-application-cash": frozenset({"GET", "POST"}),
    "admin-accommodation-cash-collected": frozenset({"POST"}),
    "admin-accommodation-cash-cancel": frozenset({"POST"}),
    "admin-accommodation-welfare-lookup": frozenset({"POST"}),
    "admin-accommodation-welfare-disclosures": frozenset({"POST"}),
    "admin-accommodation-participant-gender": frozenset({"POST"}),
    # Deliberate change (4.13b WX-2, WX-18): the warden export & post-festival completion, Admin only.
    "admin-accommodation-exports": frozenset({"POST"}),
    "admin-accommodation-emergency-sheet": frozenset({"POST"}),  # 4.13d, owner decision D5
    "admin-accommodation-complete": frozenset({"POST"}),
    CATCH_ALL: frozenset({"ANY"}),
}

# Committee ruling C-17: SRS section 15.2 "Public" access plus the Phase 1 health check.
PUBLIC_VIEWS = frozenset(
    {
        "auth-me",
        "auth-login",
        "auth-signup-nmims",
        "auth-signup-external",
        "auth-otp-verify",
        "auth-otp-resend",
        "auth-password-reset-request",
        "auth-password-reset-verify",
        "auth-password-reset-complete",
        "auth-password-setup",
        "health",
        "public-fest",  # 4.1: SRS 15.2 "Public" festival content (GET /api/fest)
        # Deliberate change (4.2a plan §12.1): the public content lists and the image route (SRS 15.3).
        "public-sponsors",
        "public-speakers",
        "public-faq",
        "public-content-image",
        # Deliberate change (4.2b plan §10.1, EF-1): the public event list, detail and schedule (SRS 15.3).
        "public-events",
        "public-event",
        "public-schedule",
        # Deliberate change (4.7b1 plan 8): the active announcements (SRS 15.3), GET only.
        "public-announcements",
        # Deliberate change (4.5 plan section 12.2): the gateway webhook (SRS 15.4.2) has no session and is
        # not
        # public content: it is verified by signature, so the resolver sees it as reachable and answers 400.
        "payments-webhook",
    }
)
# `GET /api/auth/me` is public so that an anonymous caller can obtain the CSRF cookie (I-3); it then answers
# 401 itself, by design, because there is no account to describe. No other public route answers 401.
ME_ANONYMOUS_401 = {("auth-me", "GET"), ("auth-me", "HEAD")}


def _methods(route) -> frozenset[str]:
    if route.drf_view is None:
        return frozenset({"ANY"})
    return frozenset(m for m in DRF_METHODS if route.accepts(m))


def _name(route) -> str:
    return resolve(route.url, urlconf=URLCONF).view_name


def _admits_anonymous(route) -> bool:
    """Whether every permission class of the view lets an anonymous caller through (the view's own rule)."""
    view = route.drf_view
    if view is None:
        return True  # a plain Django view has no permission class: only the catch-all, which changes nothing
    request = Request(HttpRequest())
    request.user = AnonymousUser()
    return all(permission().has_permission(request, view()) for permission in view.permission_classes)


@pytest.fixture(autouse=True)
def _no_reset_floor(monkeypatch):
    monkeypatch.setattr(password_service, "RESET_REQUEST_MIN_SECONDS", 0)  # the 500 ms floor (TB-46)


# --- (a) The inventory ------------------------------------------------------------------------------------


@pytest.mark.srs("FR-API-2", scope="infrastructure")
def test_the_route_inventory_is_exactly_the_approved_one():
    routes = walk(URLCONF)
    names = [_name(route) for route in routes]
    assert len(names) == len(set(names)), "two routes share a URL name (an allowlisted name must be unique)"
    actual = {name: _methods(route) for name, route in zip(names, routes, strict=True)}
    assert set(actual) - set(EXPECTED_INVENTORY) == set(), "a route was added: register it in this test"
    assert set(EXPECTED_INVENTORY) - set(actual) == set(), "a route was removed: update this test"
    assert actual == EXPECTED_INVENTORY  # same routes, and each answers exactly the approved methods


@pytest.mark.srs("FR-API-2", scope="infrastructure")
def test_the_catch_all_is_the_last_route_and_the_only_plain_django_view():
    routes = walk(URLCONF)
    assert _name(routes[-1]) == CATCH_ALL  # anything routed after it would never be reached
    assert [_name(route) for route in routes if route.drf_view is None] == [CATCH_ALL]


# --- (b) The public set (C-17) ----------------------------------------------------------------------------


@pytest.mark.srs("FR-API-2", scope="infrastructure")
def test_C_17_the_views_an_anonymous_caller_may_reach_are_exactly_the_approved_public_set():
    public = {
        _name(route) for route in walk(URLCONF) if route.drf_view is not None and _admits_anonymous(route)
    }
    assert public == PUBLIC_VIEWS
    # Every public view is a real route with a handler (the list names no ghost).
    assert PUBLIC_VIEWS <= set(EXPECTED_INVENTORY)


@pytest.mark.srs("FR-API-2", scope="infrastructure")
def test_the_public_set_excludes_every_view_that_changes_or_reads_account_data():
    protected = set(EXPECTED_INVENTORY) - PUBLIC_VIEWS - {CATCH_ALL}
    assert protected  # the walk really covers authenticated routes
    for name in ("auth-profile", "auth-logout", "auth-password-change", "audit-mine", "admin-config"):
        assert name in protected, name


# --- (c) The behaviour of an anonymous caller who holds a valid CSRF token --------------------------------


@pytest.mark.srs("FR-API-2", scope="infrastructure")
def test_an_anonymous_caller_with_a_valid_csrf_token_is_refused_401_on_every_route_but_the_public_set():
    routes = walk(URLCONF)
    reached: dict[str, set[int]] = {}
    for route in routes:
        name = _name(route)
        for method in ALL_METHODS:
            api = Api()  # a fresh anonymous client, holding the CSRF cookie that GET /api/auth/me issued
            response = api.client.generic(
                method, route.url, "{}", content_type="application/json", HTTP_X_CSRFTOKEN=api.token
            )
            reached.setdefault(name, set()).add(response.status_code)
            where = f"{method} {route.url} ({name})"
            if name == CATCH_ALL:
                assert response.status_code == 404, where
            elif name in PUBLIC_VIEWS:
                if (name, method) in ME_ANONYMOUS_401:
                    assert response.status_code == 401, where
                else:
                    assert response.status_code != 401, f"{where} refused a public caller for authentication"
                    assert response.status_code != 403, where  # CSRF passed: the token was valid
            else:
                assert response.status_code == 401, where
                if method != "HEAD":
                    body = response.json()
                    assert body["ok"] is False and body["code"] == "AUTHENTICATION_REQUIRED", where
                assert response["WWW-Authenticate"] == "Session", where
    # Only the public views and the catch-all ever ran for a caller with no account.
    never_401 = {name for name, codes in reached.items() if 401 not in codes}
    assert never_401 == (PUBLIC_VIEWS - {"auth-me"}) | {CATCH_ALL}
    assert not AccountSession.objects.exists()  # nothing signed anyone in


@pytest.mark.srs("FR-API-2", scope="infrastructure")
def test_the_behavioural_public_set_agrees_with_the_static_one():
    """A view that answers an anonymous caller with anything but 401 (404 of the catch-all excepted) is public
    by behaviour; that set must equal the one read from the permission classes."""
    behavioural: set[str] = set()
    for route in walk(URLCONF):
        name = _name(route)
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            api = Api()
            response = api.client.generic(
                method, route.url, "{}", content_type="application/json", HTTP_X_CSRFTOKEN=api.token
            )
            if response.status_code != 401:
                behavioural.add(name)
    assert behavioural == PUBLIC_VIEWS | {CATCH_ALL}  # (405 for an unsupported method counts: the view ran)
