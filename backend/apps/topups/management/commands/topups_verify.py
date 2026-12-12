"""`manage.py topups_verify`: check what the database cannot prove about top-ups (plan TU-20).

Prints counts and refs only and exits 1 on any problem."""

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from apps.core.db.snapshot import read_snapshot
from apps.core.db.timeouts import local_timeouts
from apps.topups import verify


class Command(BaseCommand):
    help = "Check top-ups against the ledger and the payments; exit 1 on any difference."

    def handle(self, *args, **options):
        # One read-only snapshot; the runtime role's 30 s statement timeout is lifted for it alone (as
        # ledger_verify and payments_verify).
        with read_snapshot(), local_timeouts(statement=0):
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM topups_topup")
                checked = cursor.fetchone()[0]
            found = verify.problems()
            stale = verify.warnings()
        self.stdout.write(f"top-ups checked: {checked}")
        for line in stale:  # check 6: job health, never a failure
            self.stdout.write(line)
        for problem in found:
            self.stdout.write(problem)
        if found:
            raise CommandError(f"{len(found)} top-up problem(s) found.")
        self.stdout.write("topups_verify: OK")
