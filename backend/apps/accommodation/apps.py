from django.apps import AppConfig


class AccommodationConfig(AppConfig):
    """Accommodation applications (SRS section 12; docs/phase-4/4.13-ACCOMMODATION-CP0-PLAN.md)."""

    name = "apps.accommodation"
    label = "accommodation"

    def ready(self) -> None:
        from apps.core.db.privileges import register_append_only

        # SD-14: the runtime role keeps only INSERT and SELECT on the payment link table; 0001 revokes the rest
        # in its own transaction, and the reconciliation after every migrate asserts it again.
        register_append_only("accommodation_applicationpayment")

        from . import emails  # noqa: F401  (registers the three email templates, ET-1, ET-17)
