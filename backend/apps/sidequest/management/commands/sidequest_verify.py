"""`manage.py sidequest_verify`: check the SideQuest lab tables against each other (plan A.2). Prints
counts and
references only; exits 1 on any problem."""

from django.core.management.base import BaseCommand, CommandError

from apps.core.db.snapshot import read_snapshot
from apps.core.db.timeouts import local_timeouts
from apps.sidequest import verify


class Command(BaseCommand):
    help = "Check attempts, attempt numbers and configuration versions; exit 1 on any problem."

    def handle(self, *args, **options):
        with read_snapshot(), local_timeouts(statement=0):
            found = verify.problems()
            counts = verify.counts()
        self.stdout.write("attempts by state: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
        for problem in found:
            self.stdout.write(problem)
        if found:
            raise CommandError(f"{len(found)} SideQuest problem(s) found.")
        self.stdout.write("sidequest_verify: OK")
