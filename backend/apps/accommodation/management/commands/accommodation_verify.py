"""`manage.py accommodation_verify`: check the accommodation tables against each other and against 4.5's
payments (plan section 7). Prints counts and application references only; exits 1 on any problem."""

from django.core.management.base import BaseCommand, CommandError

from apps.accommodation import verify
from apps.core.db.snapshot import read_snapshot
from apps.core.db.timeouts import local_timeouts


class Command(BaseCommand):
    help = (
        "Check applications, occupants, payments, emails and welfare rows against one another; "
        "exit 1 on any problem."
    )

    def handle(self, *args, **options):
        with read_snapshot(), local_timeouts(statement=0):
            found = verify.problems()
            counts = verify.counts()
        self.stdout.write(
            "applications by state: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
        )
        for problem in found:
            self.stdout.write(problem)
        if found:
            raise CommandError(f"{len(found)} accommodation problem(s) found.")
        self.stdout.write("accommodation_verify: OK")
