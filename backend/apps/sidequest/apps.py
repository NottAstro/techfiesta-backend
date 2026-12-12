from django.apps import AppConfig


class SidequestConfig(AppConfig):
    name = "apps.sidequest"
    label = "sidequest"
    verbose_name = "SideQuest"

    def ready(self) -> None:
        from apps.core.db.privileges import register_append_only

        # TB-49 (SQ-2): the configuration snapshots are append-only; the counter that numbers them is not.
        register_append_only("sidequest_configversion")
        # 4.8b (FR-SQ-33): the raw result file record is never changed or removed. `ResultRow` is not
        # registered: its one-time bind needs UPDATE, which a trigger confines to the bind columns.
        register_append_only("sidequest_resultfile")

        from . import limits

        limits.register_defaults()
