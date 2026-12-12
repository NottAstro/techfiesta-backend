from django.apps import AppConfig


class SidequestConfig(AppConfig):
    name = "apps.sidequest"
    label = "sidequest"
    verbose_name = "SideQuest"

    def ready(self) -> None:
        from apps.core.db.privileges import register_append_only

        # TB-49 (SQ-2): the configuration snapshots are append-only; the counter that numbers them is not.
        register_append_only("sidequest_configversion")

        from . import limits

        limits.register_defaults()
