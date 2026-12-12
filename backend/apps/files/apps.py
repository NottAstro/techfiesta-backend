from django.apps import AppConfig


class FilesConfig(AppConfig):
    """Private stored files (TB-11; slice 4.8b plan B.2 SB-1): one audited mechanism for result files, and
    later evidence (4.8c), Mystery photos (4.8e) and challenge evidence (4.9)."""

    name = "apps.files"
    label = "files"
    verbose_name = "Stored files"
