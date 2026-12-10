from django.apps import AppConfig


class NotificationsConfig(AppConfig):
    """Email log, outbox and templates (FR-CNT-12-15; TB-12, TB-65 narrowed; 4.7a)."""

    name = "apps.notifications"
    label = "notifications"

    def ready(self) -> None:
        from apps.core.db.privileges import register_append_only

        # 4.7a H-1 (SD-14): template versions are append-only by privilege removal only. The runtime role
        # keeps SELECT and INSERT; notifications.0002 revokes in its own transaction, and the reconciliation
        # after every migrate re-asserts it.
        register_append_only("notifications_emailtemplateversion")
