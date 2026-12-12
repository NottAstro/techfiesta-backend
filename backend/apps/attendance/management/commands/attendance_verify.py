"""`manage.py attendance_verify`: check the attendance book against the registrations (plan 4.6e section 12).

Prints counts and references only (never a person) and exits 1 on any problem."""

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from apps.attendance import verify
from apps.core.db.snapshot import read_snapshot
from apps.core.db.timeouts import local_timeouts


class Command(BaseCommand):
    help = "Check every attendance record against its registration; exit 1 on any difference."

    def handle(self, *args, **options):
        with read_snapshot(), local_timeouts(statement=120):
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM attendance_attendancerecord")
                records = cursor.fetchone()[0]
            found = verify.problems()
        self.stdout.write(f"records checked: {records}")
        for problem in found:
            self.stdout.write(problem)
        if found:
            raise CommandError(f"{len(found)} attendance problem(s) found.")
        self.stdout.write("attendance_verify: OK")
