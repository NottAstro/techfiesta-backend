from django.apps import AppConfig
from django.db.models.signals import post_migrate


def _reconcile_after_migrate(sender, using="default", **kwargs):
    from .db.privileges import reconcile_privileges

    reconcile_privileges(using=using)


class CoreConfig(AppConfig):
    """Cross-cutting foundations: API conventions, database privileges, logging, health."""

    name = "apps.core"
    label = "core"

    def ready(self) -> None:
        from . import checks  # noqa: F401  (registers system checks)

        # After every migrate, grant the runtime role its privileges on any new table and re-assert the
        # append-only revocations. Runs once per migrate (sender=core) and is idempotent.
        post_migrate.connect(_reconcile_after_migrate, sender=self, dispatch_uid="core.reconcile_privileges")
