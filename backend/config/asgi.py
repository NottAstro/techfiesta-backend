"""ASGI entry point.

DJANGO_SETTINGS_MODULE must be set explicitly by the process manager (config.settings.prod in production).
There is deliberately no default: importing this module imports the `config` package first, whose Celery
import refuses to start without the variable (AUD-03, fail-closed).
"""

from django.core.asgi import get_asgi_application

application = get_asgi_application()
