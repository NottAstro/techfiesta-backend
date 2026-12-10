from django.core.management.base import BaseCommand, CommandError

from apps.accounts.services.first_admin import FirstAdminRefused, create_first_admin, reissue_setup_link


class Command(BaseCommand):
    help = (
        "Create the first Admin account and email it a password-setup link (TB-52). Refused while any Admin "
        "account exists. With --reissue-setup-link, re-send the link to the only Admin while it is still "
        "awaiting password setup (Task 10 D-6). No password is accepted or shown."
    )

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True, help="The Admin's email address.")
        parser.add_argument("--name", help="The Admin's full name (required unless --reissue-setup-link).")
        parser.add_argument(
            "--reissue-setup-link",
            action="store_true",
            help="Re-send the setup link to the only Admin, which must still be awaiting password setup.",
        )

    def handle(self, *args, **options):
        try:
            if options["reissue_setup_link"]:
                account = reissue_setup_link(options["email"])
                done = "A new setup link has been queued; earlier links no longer work."
            else:
                if not options.get("name"):
                    raise FirstAdminRefused("--name is required to create the first Admin.")
                account = create_first_admin(options["email"], options["name"])
                done = "The first Admin was created; a setup link has been queued for its email address."
        except FirstAdminRefused as refused:
            raise CommandError(str(refused)) from refused
        self.stdout.write(self.style.SUCCESS(f"Account {account.pk}: {done}"))
