from django.apps import AppConfig


class AccommodationConfig(AppConfig):
    name = "apps.accommodation"
    label = "accommodation"
    verbose_name = "Hostel accommodation"

    def ready(self) -> None:
        # 4.13a (the paid booking, SRS section 12). PR #4's hostel request flow needs none of this.
        from apps.core.db.privileges import register_append_only
        from apps.payments import api as payments_api

        # SD-14: the runtime role keeps only INSERT and SELECT on the payment link table; 0002 revokes the
        # rest
        # in its own transaction, and the reconciliation after every migrate asserts it again.
        register_append_only("accommodation_applicationpayment")

        from . import (
            emails,  # noqa: F401  (registers the email templates, ET-1, ET-17)
            export_notice,  # noqa: F401  (4.13b WX-15: the notice to the other Admin)
        )
        from .payable import AccommodationPayable

        payments_api.register(AccommodationPayable())  # S-1
        from . import tasks  # noqa: F401  (the beat jobs)
