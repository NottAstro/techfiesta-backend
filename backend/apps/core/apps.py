from django.apps import AppConfig


class CoreConfig(AppConfig):
    """Cross-cutting foundations: API conventions, database privileges, logging, health."""

    name = "apps.core"
    label = "core"
