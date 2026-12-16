from django.apps import AppConfig


class RegistrationsConfig(AppConfig):
    """Checkout, capacity reservation and registrations (slice 4.6a1; plan 4.6a-CHECKOUT-CP0-PLAN)."""

    name = "apps.registrations"
    label = "registrations"

    def ready(self) -> None:
        from apps.accounts import hooks as account_hooks
        from apps.attendance import card as checkin_card
        from apps.core.db.privileges import register_append_only
        from apps.events import cancellation, guards

        from . import binding, hooks, payable, review_flags, selectors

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
        # hook; `accounts` never imports this app).
        binding.register()
        # 4.6c2 (FR-TEAM-51): re-judge confirmed registrations when year, campus or programme changes.
        account_hooks.register_on_profile_changed(review_flags.on_profile_changed)
        # 4.6d1 (ED-10, RL-3): the event-cancellation dry run and progress read count the registrations.
        cancellation.register_counter(hooks.cancellation_counts)
        # FR-REG-29 (4.6e CI-8): the team half of the check-in card (`attendance` never imports this app's
        # teams).
        checkin_card.team_provider = selectors.checkin_team_card
        from apps.events import blockers, transition_hooks

        from . import event_cancellation

        # 4.6d1 RL-23 (B-3; FR-CFG-17): the held rows at the end of an event. 4.6f's edges call these.
        transition_hooks.register("RESULTS_PENDING", hooks.void_held_at_end)
        blockers.register("RESULTS_PENDING", hooks.held_rows_with_rewards)
        blockers.register("ADMIN_FINALIZED", hooks.pending_team_confirmations)

        cancellation.register_blocked(event_cancellation.blocked_provider)
        cancellation.register_after_commit(event_cancellation.kick)
        # 4.6b1: the confirmation callbacks (S-6, S-7, S-8 SETTING) and the ledger source of the reward.
        from apps.ledger import sources

        from . import transitions

        sources.register("registration", "An event registration's Base Coin reward (4.6b)")
        transitions.install()
        # 4.7b2 (V-2; FR-CNT-9): confirmed-registration audience for event-scoped announcement emails.
        from apps.content import audiences

        from . import (
            audience,
            emails,  # noqa: F401  (registers the email templates, ET-1, ET-17)
        )

        audiences.register_event_audience(audience.EventAudience())
