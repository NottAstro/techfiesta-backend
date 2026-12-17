from django.apps import AppConfig


def _on_accepted(assignment, session) -> None:
    from apps.sidequest import clock

    from . import judge

    judge.evaluate_locked(session, assignment, clock.instant())


class ChallengesConfig(AppConfig):
    name = "apps.challenges"
    label = "challenges"
    verbose_name = "Challenges"

    def ready(self) -> None:
        from apps.core.db.privileges import register_append_only
        from apps.festival import days as festival_days
        from apps.ledger import sources as ledger_sources
        from apps.registrations import confirm_hooks
        from apps.sidequest import hooks as sidequest_hooks

        from . import (
            assignment,
            cancellation,
            conditions,
            emails,
            judge,
            lifecycle,
            references,
            signals,
        )

        # FR-CHL-4: the terms Admin approved are never changed or removed.
        register_append_only("challenges_challengepoolversion")
        register_append_only("challenges_challengeevidence")
        festival_days.register_day_reference_check(references.pool_day_references)
        # 4.9c CL-14: a confirmed registration is recorded for the condition worker.
        confirm_hooks.register(signals.record_confirmations)
        # CL-14: the sweep waits for what was met in time; accepting judges what is already met.
        conditions.register_failure_deferral(judge.waiting_on_us)
        conditions.register_on_accepted(_on_accepted)
        # ED-C34: a cancelled event's challenge is ended with its fee returned, not failed by the sweep.
        conditions.register_failure_deferral(cancellation.ends_challenge)
        # 4.9b: the daily challenge follows a human-approved attempt (FR-CHL-11a; IC-3); the fee and, in
        # 4.9c, the reward are keyed on the assignment (FR-CHL-26).
        sidequest_hooks.register(sidequest_hooks.ATTEMPT_APPROVED, assignment.on_attempt_approved)
        ledger_sources.register(lifecycle.SOURCE_TYPE, "A challenge assignment (4.9b)")
        emails.register()
