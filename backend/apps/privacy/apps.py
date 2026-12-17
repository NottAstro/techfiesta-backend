from django.apps import AppConfig


class PrivacyConfig(AppConfig):
    """Personal-data export and purge (NFR-PRIV-3, SD-94; docs/phase-4/4.15b-PLAN-REFRESH.md).

    The app writes its own two tables and the private export files. Every write to another app's table goes
    through that app's `purge_hooks` module (PG-1).
    """

    name = "apps.privacy"
    label = "privacy"
    verbose_name = "Personal data export and purge"

    def ready(self) -> None:
        from apps.core.db.privileges import register_append_only

        register_append_only("privacy_attestation")

        from . import (
            checks,  # noqa: F401  (system check privacy.E001)
            emails,  # noqa: F401  (registers the privacy notice, PG-20)
            tasks,  # noqa: F401  (the background jobs)
        )
