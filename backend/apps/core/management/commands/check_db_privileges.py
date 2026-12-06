from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.core.db.privileges import privilege_problems


class Command(BaseCommand):
    help = (
        "Verify the restricted runtime role's database privileges (FR-DATA-6, FR-DATA-16): it owns no table, "
        "cannot CREATE in the schema, has DML on ordinary tables and no UPDATE/DELETE on append-only tables."
    )

    def handle(self, *args, **options):
        problems = privilege_problems()
        if problems:
            for problem in problems:
                self.stderr.write(f"- {problem}")
            raise CommandError(f"{len(problems)} privilege problem(s) for role {settings.DB_RUNTIME_ROLE!r}.")
        self.stdout.write(self.style.SUCCESS(f"Runtime role {settings.DB_RUNTIME_ROLE!r}: privileges OK."))
