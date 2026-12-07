from django.apps import AppConfig


class NotificationsConfig(AppConfig):
    """Email log and outbox (FR-CNT-12–14; TB-12, TB-65 narrowed)."""

    name = "apps.notifications"
    label = "notifications"
