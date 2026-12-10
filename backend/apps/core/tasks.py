from celery import shared_task


@shared_task(name="core.ping")
def ping() -> str:
    """Diagnostic task proving the broker-to-worker path end to end. Touches no data."""
    return "pong"
