from django.apps import AppConfig


class TopupsConfig(AppConfig):
    """Coin top-ups (SRS section 10; docs/phase-4/4.11a-TOPUPS-CP0-PLAN.md and
    docs/phase-4/4.6b-4.11a-CP0-ADOPTION.md, which wins where they differ).

    `topups` is a payable on the 4.5 seam: it imports only `apps.payments.api` and `apps.payments.payables`
    from payments, and nothing imports `topups` (TU-1; an AST guard checks both directions).
    """

    name = "apps.topups"
    label = "topups"

    def ready(self) -> None:
        from apps.core.db.privileges import register_append_only
        from apps.ledger import sources
        from apps.payments import api

        from . import emails, reversal_evidence
        from .constants import SOURCE_TYPE
        from .payable import TopupPayable

        # SD-14: the runtime role keeps only INSERT and SELECT on the payment link. topups.0001 revokes the
        # rest in its own transaction; the reconciliation after every migrate asserts it again, so this
        # registration is required.
        register_append_only("topups_topuppayment")
        # Registration lives in ready() so that every process (web, worker, a race suite that loads no app
        # conftest) has the source type, the payable and the template.
        sources.register(SOURCE_TYPE, "A coin top-up (4.11a)")
        api.register(TopupPayable())  # S-1
        emails.register()  # TU-17: the template of the confirmation email
        reversal_evidence.register()  # 4.11a2 X-2: evidence checker for top-up reversals
