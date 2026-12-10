"""`manage.py ledger_verify`: recompute the ledger from its entries (4.4a plan 5.8, LG-19; SRS section 18.2).

Prints counts and internal ids only (never a reference, key or personal value) and exits 1 on any problem."""

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from apps.core.db.snapshot import read_snapshot
from apps.core.db.timeouts import local_timeouts
from apps.ledger import verify


class Command(BaseCommand):
    help = (
        "Recompute every participant's balance and holds from the ledger entries; exit 1 on any difference."
    )

    def handle(self, *args, **options):
        # An operator's full recompute may scan the whole ledger, so the runtime role's 30 s statement timeout
        # (TD-22) is lifted for this one transaction only. One read-only snapshot keeps the counts consistent
        # (`read_snapshot` sets the isolation level first, as PostgreSQL requires, before `local_timeouts`).
        with read_snapshot(), local_timeouts(statement=0):
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM ledger_ledgerentry")
                entries = cursor.fetchone()[0]
            found = verify.problems(strict_corrections=True)
        self.stdout.write(f"ledger entries checked: {entries}")
        for problem in found:
            self.stdout.write(problem)
        if found:
            raise CommandError(f"{len(found)} ledger problem(s) found.")
        self.stdout.write("ledger_verify: OK")
