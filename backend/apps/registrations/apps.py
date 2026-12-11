from django.apps import AppConfig


class RegistrationsConfig(AppConfig):
    """Checkout, capacity reservation and registrations (slice 4.6a1; "
    "docs/phase-4/4.6a-CHECKOUT-CP0-PLAN.md)."""

    name = "apps.registrations"
    label = "registrations"

    def ready(self) -> None:
        from apps.core.db.privileges import register_append_only
        from apps.events import guards

        from . import selectors

        # SD-14 (plan section 4): line items and the order history are append-only by privilege removal.
        # `registrations.0001` revokes them in its own transaction; reconciliation re-asserts it after
        # migrate.
        register_append_only("registrations_orderlineitem")
        register_append_only("registrations_orderstatechange")
        # CK-18 (E-14): structural fields freeze once an active registration exists.
        guards.register_registrations_check(selectors.event_has_registrations)
