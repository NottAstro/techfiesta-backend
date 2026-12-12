from django.apps import AppConfig


class LedgerConfig(AppConfig):
    """The coin ledger (SRS §3.3, §16.2 Ledger entry; docs/phase-4/4.4-LEDGER-CP0-PLAN.md)."""

    name = "apps.ledger"
    label = "ledger"

    def ready(self) -> None:
        from apps.core.db.privileges import register_append_only

        # FR-LDG-12 / FR-DATA-6: the runtime role keeps only INSERT and SELECT on ledger entries. ledger.0001
        # revokes the rest in its own transaction; reconciliation after every migrate asserts it again.
        register_append_only("ledger_ledgerentry")

        from . import sources

        # 4.4b AJ-4: a manual credit, a manual debit or an adjustment names the request that caused it; its
        # key is `<TYPE>:coin_adjustment:<AJ ref>:<participant>`. A reversal is keyed by its target entry
        # (source type `entry`).
        sources.register("coin_adjustment", "A manual coin adjustment request (4.4b)")

        # 4.11b (ED-12, FR-TOP-18): an EXPIRY is keyed by the run that wrote it (`expiry_run`) or by the
        # release or
        # bonus entry it follows (`after`).
        sources.register("expiry_run", "A coin expiry run (4.11b)")
        sources.register("after", "A release or bonus after an expiry sweep (4.11b, ED-12)")
