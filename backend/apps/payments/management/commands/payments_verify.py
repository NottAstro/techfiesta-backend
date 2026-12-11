"""`manage.py payments_verify`: check what the database cannot prove about payments (plan PY-12).

Prints counts and payment refs only (never a payload, signature or gateway id) and exits 1 on any problem."""

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from apps.core.db.snapshot import read_snapshot
from apps.core.db.timeouts import local_timeouts
from apps.payments import verify


class Command(BaseCommand):
    help = "Check payment state against history and receipts; exit 1 on any difference."

    def handle(self, *args, **options):
        # One read-only snapshot; the runtime role's 30 s statement timeout is lifted for it alone (as
        # ledger_verify).
        with read_snapshot(), local_timeouts(statement=0):
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM payments_payment")
                checked = cursor.fetchone()[0]
            found = verify.problems()
        self.stdout.write(f"payments checked: {checked}")
        for problem in found:
            self.stdout.write(problem)
        if found:
            raise CommandError(f"{len(found)} payment problem(s) found.")
        self.stdout.write("payments_verify: OK")
