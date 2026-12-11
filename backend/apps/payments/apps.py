from django.apps import AppConfig


class PaymentsConfig(AppConfig):
    """The payments core (SRS section 3.1 and 3.2; docs/phase-4/4.5-PAYMENTS-CP0-PLAN.md and
    docs/phase-4/4.5-4.6a-CP0-ADOPTION.md, which wins where they differ).

    `payments` never imports `ledger` or a business app (PY-1, FR-PAY-1): business apps register a payable
    handler through `apps.payments.api.register` from their own `AppConfig.ready`.
    """

    name = "apps.payments"
    label = "payments"

    def ready(self) -> None:
        from apps.core.db.privileges import register_append_only

        # FR-PAY-9 / SD-14: the runtime role keeps only INSERT and SELECT on the state history.
        # payments.0001 revokes the rest in its own transaction; reconciliation after every migrate asserts
        # it.
        register_append_only("payments_paymenthistory")
