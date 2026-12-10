# 4.1 festival configuration (S-1..S-3, DP-2..DP-4, TB-02 am., TB-03, TB-04). Reversible; seeds nothing (DP-13).
# festival_ps_values_positive and festival_ps_staff_timeout_shorter are deliberately not touched (S-1).

import django.db.models.functions.datetime
import django.db.models.functions.text
import django.db.models.lookups
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('festival', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='EventCategory',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=100)),
                ('display_order', models.IntegerField(default=0)),
                ('is_active', models.BooleanField(default=True)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'verbose_name_plural': 'event categories',
            },
        ),
        migrations.CreateModel(
            name='FestivalDay',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('day_number', models.IntegerField(unique=True)),
                ('label', models.CharField(blank=True, max_length=40, null=True)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='city',
            field=models.CharField(blank=True, max_length=100, null=True),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='contact_email',
            field=models.CharField(blank=True, max_length=254, null=True),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='edition',
            field=models.CharField(blank=True, max_length=40, null=True),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='festival_end_date',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='festival_name',
            field=models.CharField(blank=True, max_length=100, null=True),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='festival_start_date',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='former_name',
            field=models.CharField(blank=True, max_length=100, null=True),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='host',
            field=models.CharField(blank=True, max_length=200, null=True),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='provisional_timings',
            field=models.BooleanField(db_default=True),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='social_links',
            field=models.JSONField(db_default=models.Value([], output_field=models.JSONField())),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='tagline',
            field=models.CharField(blank=True, max_length=200, null=True),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='theme',
            field=models.CharField(blank=True, max_length=200, null=True),
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(('festival_end_date__isnull', True), ('festival_start_date__isnull', False), _connector='OR'), name='festival_ps_end_needs_start'),
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(('festival_end_date__isnull', True), ('festival_end_date__gte', models.F('festival_start_date')), _connector='OR'), name='festival_ps_end_not_before_start'),
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(('festival_end_date__isnull', True), django.db.models.lookups.LessThanOrEqual(models.Func(models.F('festival_end_date'), models.F('festival_start_date'), arg_joiner=' - ', output_field=models.IntegerField(), template='(%(expressions)s)'), 30), _connector='OR'), name='festival_ps_span_cap'),
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('festival_name__isnull', True), models.Q(('festival_name', ''), _negated=True), _connector='OR'), models.Q(('edition__isnull', True), models.Q(('edition', ''), _negated=True), _connector='OR'), models.Q(('theme__isnull', True), models.Q(('theme', ''), _negated=True), _connector='OR'), models.Q(('tagline__isnull', True), models.Q(('tagline', ''), _negated=True), _connector='OR'), models.Q(('former_name__isnull', True), models.Q(('former_name', ''), _negated=True), _connector='OR'), models.Q(('host__isnull', True), models.Q(('host', ''), _negated=True), _connector='OR'), models.Q(('city__isnull', True), models.Q(('city', ''), _negated=True), _connector='OR'), models.Q(('contact_email__isnull', True), models.Q(('contact_email', ''), _negated=True), _connector='OR')), name='festival_ps_info_not_blank'),
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(django.db.models.lookups.Exact(models.Func(models.F('social_links'), function='jsonb_typeof', output_field=models.CharField()), 'array')), name='festival_ps_social_links_array'),
        ),
        migrations.AddConstraint(
            model_name='eventcategory',
            constraint=models.UniqueConstraint(django.db.models.functions.text.Lower('name'), name='festival_eventcategory_name_ci_unique'),
        ),
        migrations.AddConstraint(
            model_name='eventcategory',
            constraint=models.CheckConstraint(condition=models.Q(('name', ''), _negated=True), name='festival_eventcategory_name_not_empty'),
        ),
        migrations.AddConstraint(
            model_name='festivalday',
            constraint=models.CheckConstraint(condition=models.Q(('day_number__gte', 1)), name='festival_fd_day_positive'),
        ),
        migrations.AddConstraint(
            model_name='festivalday',
            constraint=models.CheckConstraint(condition=models.Q(('label__isnull', True), models.Q(('label', ''), _negated=True), _connector='OR'), name='festival_fd_label_not_blank'),
        ),
    ]
