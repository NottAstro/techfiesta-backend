"""`manage.py redemption_verify`: recompute the redemption stock and triangle (4.12a RD-23; SRS section 18.2).

Prints counts and internal ids only and exits 1 on any problem."""

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from apps.core.db.timeouts import local_timeouts
from apps.redemption import verify


class Command(BaseCommand):
    help = "Check redemption stock counters, holds and entries against the records; exit 1 on any difference."

    def handle(self, *args, **options):
        with local_timeouts(statement=0):
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM redemption_redemption")
                redemptions = cursor.fetchone()[0]
                cursor.execute("SELECT count(*) FROM redemption_stockmovement")
                movements = cursor.fetchone()[0]
            found = verify.problems()
        self.stdout.write(f"redemptions checked: {redemptions}; stock movements checked: {movements}")
        for problem in found:
            self.stdout.write(problem)
        if found:
            raise CommandError(f"{len(found)} redemption problem(s) found.")
        self.stdout.write("redemption_verify: OK")
