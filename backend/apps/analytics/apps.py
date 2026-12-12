from django.apps import AppConfig


class AnalyticsConfig(AppConfig):
    """The Admin analytics dashboard and oversight reports (4.14a1; SRS section 14).

    Read-only: no model, no migration of its own and no write to any other app's table (AN-1). Every route is
    Admin only (ED-35, ED-C16), and every report runs in one snapshot (AN-2).
    """

    name = "apps.analytics"
    label = "analytics"
