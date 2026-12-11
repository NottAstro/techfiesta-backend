"""`manage.py registrations_verify`: check the registration records against each other (plan 7.3; FR-DATA-2b).

Prints counts and references only (never a personal value) and exits 1 on any problem. Repeated unpaid
expiries per payer (ED-05) are printed as notices and do not fail the run."""

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from apps.core.db.snapshot import read_snapshot
from apps.core.db.timeouts import local_timeouts
from apps.registrations import verify


class Command(BaseCommand):
    help = "Check orders, reservations, registrations and the capacity counters; exit 1 on any problem."

    def handle(self, *args, **options):
        with read_snapshot(), local_timeouts(statement=0):
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM registrations_registrationorder")
                orders = cursor.fetchone()[0]
            found = verify.problems()
            notices = verify.notices()
        self.stdout.write(f"orders checked: {orders}")
        for notice in notices:
            self.stdout.write(f"notice: {notice}")
        for problem in found:
            self.stdout.write(problem)
        if found:
            raise CommandError(f"{len(found)} registration problem(s) found.")
        self.stdout.write("registrations_verify: OK")
