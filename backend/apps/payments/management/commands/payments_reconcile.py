"""`manage.py payments_reconcile --flow REGISTRATION --hours 24`: print the reconciliation counts and refs.

Prints counts per class and payment refs only (never a payload, signature or gateway id) and audits
`payments.reconciliation_run`. The Admin trigger and report are slice 4.14b's."""

from collections import Counter
from datetime import UTC, datetime, timedelta

from django.core.management.base import BaseCommand, CommandError

from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.payments import reconcile
from apps.payments.types import Flow


class Command(BaseCommand):
    help = "Compare payments with the gateway for one flow and print the discrepancy counts and refs."

    def add_arguments(self, parser):
        parser.add_argument("--flow", required=True, choices=[f.value for f in Flow])
        parser.add_argument("--hours", type=int, default=24)

    def handle(self, *args, **options):
        if not 1 <= options["hours"] <= 24 * 31:
            raise CommandError("--hours must be from 1 to 744.")
        until = datetime.now(UTC)
        result = reconcile.compare_with_cap(
            flow=options["flow"], since=until - timedelta(hours=options["hours"]), until=until
        )
        items = result.items
        counts = Counter(item.klass for item in items)
        for klass in reconcile.CLASSES:
            self.stdout.write(f"{klass}: {counts.get(klass, 0)}")
        for item in items:
            self.stdout.write(f"{item.klass} {item.payment_ref or '-'}")
        if result.refetch_capped:  # 4.14b1 review H-2: captures past the cap were NOT checked
            self.stdout.write(
                f"REFETCH_CAPPED: only the first {reconcile.MAX_REFETCH} candidates were checked; "
                "narrow --hours and run again"
            )
        audit.record(
            AuditAction.PAYMENT_RECONCILIATION_RUN,
            actor=audit.SYSTEM,
            correlation_id=audit.new_correlation_id(),
            metadata={
                "flow": options["flow"],
                "counts": {klass: counts.get(klass, 0) for klass in reconcile.CLASSES},
                "refetch_capped": result.refetch_capped,
            },
        )
