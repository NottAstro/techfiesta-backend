from django.apps import AppConfig


class PredictionsConfig(AppConfig):
    """Prediction markets (SRS section 9; slice 4.10; `docs/phase-4/4.10-CP0-ADOPTION.md`)."""

    name = "apps.predictions"
    label = "predictions"

    def ready(self) -> None:
        from apps.events import blockers, cancellation, transition_hooks
        from apps.ledger import sources

        from . import hooks

        # A stake is one PREDICTION hold; its source names the immutable stake row (PR-15, FR-LDG-3).
        sources.register("prediction_stake", "A prediction stake (4.10)")
        # SD-120 C3: an unresolved market blocks the event's move to SETTLED (the FR-CFG-17 mechanism) ...
        blockers.register("SETTLED", hooks.unresolved_markets_blocker)
        # ... and every OPEN market is closed inside the move to RESULTS_PENDING (FR-PRD-5).
        transition_hooks.register("RESULTS_PENDING", hooks.close_open_markets)
        # 4.6d1 (ED-10, RL-3; FR-PRD-7): an event's cancellation voids its open and closed markets in the
        # marker's own transaction, and the dry run counts them.
        cancellation.register_in_transaction(hooks.void_for_cancelled_event)
        cancellation.register_counter(hooks.cancellation_counts)
