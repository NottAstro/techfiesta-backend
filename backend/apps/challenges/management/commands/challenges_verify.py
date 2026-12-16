"""`manage.py challenges_verify`: exit 1 when a reward or an evidence file does not agree with its record."""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from apps.challenges import verify


class Command(BaseCommand):
    help = "Check challenge rewards and evidence files (read only)."

    def handle(self, *args, **options):
        found = verify.problems()
        for line in found:
            self.stdout.write(line)
        if found:
            raise CommandError(f"{len(found)} problem(s).")
        self.stdout.write("Challenges verified: no problems.")
