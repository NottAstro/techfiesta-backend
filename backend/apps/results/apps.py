from django.apps import AppConfig


class ResultsConfig(AppConfig):
    """Event results, finalisation and settlement (SRS section 5.9; slice 4.6f;
    docs/phase-4/4.6f-RESULTS-CP0-PLAN.md). Owns `EventResult`, the placements, the finalisation and its
    awards,
    the ledger source `event_finalisation`, the winner email and the blocker providers of the move to
    ADMIN_FINALIZED and SETTLED."""

    name = "apps.results"
    label = "results"

    def ready(self) -> None:
        from apps.core.db.privileges import register_append_only
        from apps.events import blockers
        from apps.ledger import sources

        from . import blockers as result_blockers
        from . import emails, resolvers  # noqa: F401  (emails registers its template on import)

        # RF-2: a placement is never changed or removed. `results.0001` revokes UPDATE, DELETE and TRUNCATE in
        # its own transaction; the reconciliation after every migrate asserts it again.
        register_append_only("results_resultplacement")
        # RF-8: the source of every `WINNER_REWARD` this module posts (the `FN-` ref).
        sources.register("event_finalisation", "An event finalisation's winner reward (4.6f)")
        # RF-12, RF-21: the blocker providers.
        blockers.register("RESULTS_PENDING", result_blockers.open_orders_blocker)
        blockers.register("SETTLED", result_blockers.winner_rewards_incomplete)
        blockers.register("SETTLED", result_blockers.base_coins_missing)
        blockers.register("SETTLED", result_blockers.event_holds_active)
        blockers.register("SETTLED", result_blockers.pending_event_corrections)
        # RF-13: tell the ledger which event a source belongs to (a seam until 4.6d1 adds the registry).
        resolvers.install()
