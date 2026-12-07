from django.apps import AppConfig


class FestivalConfig(AppConfig):
    """Platform-wide configuration (SRS §4.5; TB-01, TB-02)."""

    name = "apps.festival"
    label = "festival"

    def ready(self) -> None:
        from apps.core.db.privileges import register_append_only

        # SD-14: settings history is append-only by privilege removal only (no triggers). The runtime role
        # keeps SELECT and INSERT; reconciliation after every migrate re-asserts the REVOKE in festival.0001.
        register_append_only("festival_platformsettingshistory")
