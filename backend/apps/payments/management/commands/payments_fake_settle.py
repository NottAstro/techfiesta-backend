"""`manage.py payments_fake_settle PY-XXXXXXXX --outcome captured|failed|cancelled`: development only.

Plays the part of the fake gateway: records the payment on the fake gateway's own state and posts a SIGNED
webhook to the running server. Refused unless the provider is `fake` and fakes are allowed by the settings
(never in production, `PAYMENT_FAKE_ALLOWED`). Makes one request to the URL given (default: the local
server)."""

import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.payments import refs
from apps.payments.adapters import fake_simulator as sim
from apps.payments.adapters import registry
from apps.payments.models import Payment

LOCAL_HOSTS = ("127.0.0.1", "localhost")
EVENTS = {"captured": "payment.captured", "failed": "order.failed", "cancelled": "payment.cancelled"}


class Command(BaseCommand):
    help = "Post a signed fake-gateway webhook for a payment (development only)."

    def add_arguments(self, parser):
        parser.add_argument("ref")
        parser.add_argument("--outcome", choices=sorted(EVENTS), default="captured")
        parser.add_argument("--url", default="http://127.0.0.1:8000/api/webhooks/payment")

    def handle(self, *args, **options):
        if settings.PAYMENT_PROVIDER != "fake" or not registry.fake_allowed():
            raise CommandError("The fake gateway is not allowed here.")
        target = urllib.parse.urlsplit(options["url"])
        if target.scheme != "http" or target.username is not None or target.hostname not in LOCAL_HOSTS:
            raise CommandError("Only a local URL is allowed.")
        if not refs.valid_ref(options["ref"]):
            raise CommandError("Give a payment reference such as PY-7K2M9QXA.")
        payment = Payment.objects.filter(ref=options["ref"]).first()
        if payment is None or not payment.gateway_order_id:
            raise CommandError("No such payment, or it has no gateway order yet.")
        if not settings.PAYMENT_WEBHOOK_SECRETS:
            raise CommandError("TF_PAYMENT_WEBHOOK_SECRETS is not set.")
        gateway_payment_id = None
        if options["outcome"] == "captured":
            captured = sim.capture(gateway_order_id=payment.gateway_order_id)
            gateway_payment_id = captured.gateway_payment_id
        body = sim.event_body(
            event=EVENTS[options["outcome"]],
            order_id=payment.gateway_order_id,
            payment_id=gateway_payment_id,
            receipt=payment.ref,
            amount=payment.amount_paise,
            currency=payment.currency,
        )
        request = urllib.request.Request(  # noqa: S310  (a local development URL, checked above)
            options["url"],
            data=body,
            method="POST",
            headers={"Content-Type": "application/json", **sim.signed_headers(body)},
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310
                self.stdout.write(f"webhook answered {response.status}")
        except urllib.error.HTTPError as failure:
            self.stdout.write(f"webhook answered {failure.code}")
