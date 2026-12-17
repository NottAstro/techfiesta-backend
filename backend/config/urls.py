"""Root URL configuration. Every API route lives under /api (FR-API-1); errors keep the JSON envelope."""

from django.urls import include, path, re_path

from apps.core import views as core_views

urlpatterns = [
    path("api/", include("apps.core.urls")),
    path("api/", include("apps.festival.urls")),  # GET/PATCH /api/admin/config (Task 4)
    path("api/", include("apps.ledger.urls")),  # participant balance and history (4.4a)
    path("api/", include("apps.ledger.staff_urls")),  # staff adjustments, approvals, reversals (4.4b)
    path("api/", include("apps.ledger.expiry_urls")),  # Admin coin expiry cohorts and runs (4.11b)
    path("api/", include("apps.redemption.urls")),  # redemption, stalls and inventory (4.12a)
    path("api/", include("apps.payments.urls")),  # payment initiation, detail and the gateway webhook (4.5)
    path("api/", include("apps.topups.urls")),  # coin top-ups: terms, initiation, detail (4.11a)
    path("api/", include("apps.events.urls")),  # exhibits, events, schedule, staff, lifecycle (4.3)
    path("api/", include("apps.registrations.urls")),  # checkout, orders, own registrations (4.6a1)
    path("api/", include("apps.attendance.urls")),  # check-in desk and the attendance read (4.6e)
    path("api/", include("apps.results.urls")),  # results, finalisation, settlement (4.6f)
    path("api/", include("apps.predictions.urls")),  # prediction markets and stakes (4.10)
    path("api/", include("apps.content.urls")),  # sponsors, speakers, FAQ, images (4.2a)
    path("api/", include("apps.accounts.urls")),  # /api/auth/* (Task 7)
    path("api/", include("apps.access.urls")),  # permission grants (Task 11)
    path("api/", include("apps.audit.urls")),  # audit reading (Task 13)
    path("api/", include("apps.notifications.urls")),  # email templates and the email log (4.7a)
    path("api/", include("apps.accommodation.urls")),  # hostel accommodation requests
    path("api/", include("apps.accommodation.booking_urls")),  # the paid booking (4.13a)
    path("api/", include("apps.analytics.urls")),  # the Admin analytics dashboard and reports (4.14a1)
    path("api/", include("apps.staffdash.urls")),  # the scoped staff dashboard (4.14d)
    path("api/", include("apps.sidequest.urls")),  # SideQuest lab operations (4.8a)
    path("api/", include("apps.challenges.urls")),  # Challenge pools (4.9a)
    path("api/", include("apps.reconciliation.urls")),  # reconciliation, close-out and exports (4.14b1)
    path("api/", include("apps.privacy.urls")),  # personal-data export and purge (4.15b)
    # Keep last: every unrouted /api/* path gets the NOT_FOUND envelope, whether DEBUG is on or off.
    re_path(r"^api/", core_views.unknown_api_path, name="api-not-found"),
]

handler400 = "apps.core.views.bad_request"
handler404 = "apps.core.views.not_found"
handler500 = "apps.core.views.server_error"
