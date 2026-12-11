from django.apps import AppConfig


class IdempotencyConfig(AppConfig):
    """The general `Idempotency-Key` record (TB-17; FR-API-6; docs/phase-4/4.5-PAYMENTS-CP0-PLAN.md PY-13)."""

    name = "apps.idempotency"
    label = "idempotency"
