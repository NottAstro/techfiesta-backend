from django.apps import AppConfig


class RedemptionConfig(AppConfig):
    """Coin redemption, inventory and vendors (SRS section 11; docs/phase-4/4.12-REDEMPTION-CP0-PLAN.md)."""

    name = "apps.redemption"
    label = "redemption"

    def ready(self) -> None:
        from apps.core.db.privileges import register_append_only

        # RD-5, FR-RDM-22, FR-DATA-16: the runtime role keeps only INSERT and SELECT on stock movements.
        # redemption.0001 revokes the rest in its own transaction; the reconciliation after every migrate
        # (which first grants DML on every table) asserts it again, so this registration is required.
        register_append_only("redemption_stockmovement")

        # RD-13, plan section 7: the source type and the releaser of expired holds. Registration lives in
        # ready()
        # so that every process (the web app, the worker, a race suite that loads no app conftest) has them.
        from apps.ledger import releasers, sources

        from .constants import SOURCE_TYPE
        from .services.flow import release_expired_redemption

        sources.register(SOURCE_TYPE, "A coin redemption at a stall (4.12a)")
        releasers.register(SOURCE_TYPE, release_expired_redemption)

        # 4.12b2 (O-9, plan §D.4): end live operator assignments when a Volunteer's role changes.
        from apps.accounts.services import role_change_releasers

        from .services.operators import end_assignments_on_role_change

        role_change_releasers.register("redemption.stall_operators", end_assignments_on_role_change)
