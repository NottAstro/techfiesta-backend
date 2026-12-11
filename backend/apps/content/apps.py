from django.apps import AppConfig


class ContentConfig(AppConfig):
    """Sponsors, speakers and the FAQ, with public-content images (SRS §13.5 to §13.7; slice 4.2a, CS-1), and
    announcements with their email (SRS §13.2; slice 4.7b1, AN-1)."""

    name = "apps.content"
    label = "content"

    def ready(self) -> None:
        from . import announcement_email

        # 4.7b1 AN-11 (ET-1, ET-17): the announcement template joins the registry the 4.7a screens edit.
        announcement_email.register()
