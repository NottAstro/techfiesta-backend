"""`manage.py predictions_verify`: check the predictions book against the ledger (4.10 plan PR-21; review
M-4).

Prints counts and internal ids only (never a reference, key or personal value) and exits 1 on any problem."""

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from apps.core.db.snapshot import read_snapshot
from apps.core.db.timeouts import local_timeouts
from apps.predictions import verify


class Command(BaseCommand):
    help = "Check every stake, bonus and market resolution against the ledger; exit 1 on any difference."

    def handle(self, *args, **options):
        # One read-only snapshot keeps the counts consistent; the statement timeout is raised for this
        # transaction only (TD-53 (g)).
        with read_snapshot(), local_timeouts(statement=120):
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM predictions_stake")
                stakes = cursor.fetchone()[0]
            found = verify.problems()
        self.stdout.write(f"stakes checked: {stakes}")
        for problem in found:
            self.stdout.write(problem)
        if found:
            raise CommandError(f"{len(found)} prediction problem(s) found.")
        self.stdout.write("predictions_verify: OK")
