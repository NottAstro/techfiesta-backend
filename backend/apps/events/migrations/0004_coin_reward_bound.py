# 4.6b1 CF-9: a reward above the ledger's MAX_AMOUNT (10^9) could never be posted, which would make every
# confirmation of that event a poison pill. Validated on add: a development row above the bound fails loudly.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0003_option_owner_key'),
    ]

    operations = [
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(
                condition=models.Q(('base_coin_reward__lte', 1000000000), ('winner_coin_reward__lte', 1000000000)),
                name='events_event_coin_reward_bound',
            ),
        ),
    ]
