"""Join the 4.9b assignment migrations and the 4.9c signal migration (branched off 0002 on purpose)."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("challenges", "0004_assignment_guards"),
        ("challenges", "0005_condition_signal"),
    ]
    operations = []
