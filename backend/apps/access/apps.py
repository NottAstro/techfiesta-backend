from django.apps import AppConfig


class AccessConfig(AppConfig):
    """Permission catalogue and grants (SRS §2.1.1, FR-RBAC-3a–3d, FR-RBAC-8/9)."""

    name = "apps.access"
    label = "access"
