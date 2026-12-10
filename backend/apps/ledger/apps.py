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
