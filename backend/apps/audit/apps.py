from django.apps import AppConfig


class AuditConfig(AppConfig):
    """The append-only audit log (SRS §3.4; design: docs/design/SECURITY_ARCHITECTURE.md §3)."""

    name = "apps.audit"
    label = "audit"

    def ready(self) -> None:
        from apps.core.db.privileges import register_append_only

        # FR-AUD-3 / FR-DATA-16: the runtime role keeps only INSERT and SELECT on audit records. Privilege
        # reconciliation after every migrate revokes UPDATE, DELETE and TRUNCATE (apps.core.db.privileges).
        register_append_only("audit_auditlog")
