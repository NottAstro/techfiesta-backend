# ruff: noqa: E501, S608  (long documentation lines and fixed SQL text)
from django.apps import AppConfig


class ReconciliationConfig(AppConfig):
    """Payment reconciliation, order checks, shortfalls, the close-out engine and the CSV exports (SRS 14.5,
    14.6; docs/phase-4/4.14-ANALYTICS-CLOSEOUT-CP0-PLAN.md, section 4.14b).

    The app reads other modules and writes only its own tables. The one write it makes elsewhere is through
    `apps.payments.reconcile.apply_missed`, the audited 4.5 service (T-3 proves it with a syntax-tree check).
    """

    name = "apps.reconciliation"
    label = "reconciliation"
    verbose_name = "Reconciliation and close-out"

    def ready(self) -> None:
        from apps.core.db.privileges import register_append_only

        # SD-14 / RC-3 / RC-11: the runtime role keeps only INSERT and SELECT on these three tables;
        # reconciliation.0001 revokes the rest in its own transaction and the reconciliation after every
        # migrate asserts it again, so this registration is required.
        register_append_only("reconciliation_item")
        register_append_only("reconciliation_acknowledgement")
        register_append_only("reconciliation_closeoutevent")

        from . import (
            emails,  # noqa: F401  (registers the close-out notice, RC-8)
            tasks,  # noqa: F401  (the background run and the stale-run sweep)
        )
