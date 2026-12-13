from django.apps import AppConfig


class RegistrationsConfig(AppConfig):
    """Checkout, capacity reservation and registrations (slice 4.6a1; plan 4.6a-CHECKOUT-CP0-PLAN)."""

    name = "apps.registrations"
    label = "registrations"

    def ready(self) -> None:
        from apps.core.db.privileges import register_append_only
        from apps.events import guards

        from . import binding, payable, selectors

        # SD-14 (plan section 4): line items, the order history and the payment links are append-only by
        # privilege removal. The migrations revoke them in their own transactions; reconciliation
        # re-asserts it.
        register_append_only("registrations_orderlineitem")
        register_append_only("registrations_orderstatechange")
        register_append_only("registrations_orderpayment")
        # CK-18 (E-14): structural fields freeze once an active registration exists.
        guards.register_registrations_check(selectors.event_has_registrations)
        guards.register_team_size_check(selectors.largest_live_team)  # 4.6c1 TM-11
        # FR-PRD-14 (4.10 review L-3): a participant registered for an event may not stake on its markets.
        from apps.predictions import eligibility

        eligibility.register_checker(selectors.participant_is_registered)
        # S-1: the `REGISTRATION_ORDER` payable (the payments core never imports this app).
        payable.register()
        # 4.6c1 TM-17 (ED-07): held team slots are bound inside the activation transaction (a fail-closed
        # hook;
        # `accounts` never imports this app).
        binding.register()
        # 4.6b1: the confirmation callbacks (S-6, S-7, S-8 SETTING) and the ledger source of the reward.
        from apps.ledger import sources

        from . import transitions

        sources.register("registration", "An event registration's Base Coin reward (4.6b)")
        transitions.install()
        from . import emails  # noqa: F401  (registers the email templates, ET-1, ET-17)
