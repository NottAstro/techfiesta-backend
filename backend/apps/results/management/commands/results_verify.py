"""`manage.py results_verify`: check the results book against the ledger and the events (plan 4.6f RF-18).

Prints counts and references only (never a person) and exits 1 on any problem; notices (a placed registration
cancelled since) are listed but do not fail the run."""

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from apps.core.db.snapshot import read_snapshot
from apps.core.db.timeouts import local_timeouts
from apps.results import verify


class Command(BaseCommand):
    help = "Check every finalisation and award against the ledger; exit 1 on any difference."

    def handle(self, *args, **options):
        with read_snapshot(), local_timeouts(statement=120):
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM results_eventfinalisation")
                finalisations = cursor.fetchone()[0]
            found = verify.problems()
            notices = verify.notices()
        self.stdout.write(f"finalisations checked: {finalisations}")
        for notice in notices:
            self.stdout.write(f"notice: {notice}")
        for problem in found:
            self.stdout.write(problem)
        if found:
            raise CommandError(f"{len(found)} results problem(s) found.")
        self.stdout.write("results_verify: OK")
