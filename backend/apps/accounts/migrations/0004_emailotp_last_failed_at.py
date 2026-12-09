# SD-98: durable OTP failure window on the OTP row.

from django.db import migrations, models


class Migration(migrations.Migration):

    atomic = True

    dependencies = [
        ('accounts', '0003_pendingprofilechange'),
    ]

    operations = [
        migrations.AddField(
            model_name='emailotp',
            name='last_failed_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name='emailotp',
            constraint=models.CheckConstraint(
                condition=models.Q(('last_failed_at__isnull', True), ('attempt_count__gte', 1), _connector='OR'),
                name='accounts_emailotp_failed_at_has_count',
            ),
        ),
    ]
