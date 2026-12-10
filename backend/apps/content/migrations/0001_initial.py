# 4.2a CP-1 (plan sections 3 and 4; CS-1, CS-2, CS-10 to CS-17): sponsors, speakers, the FAQ and their images.
#
# 1. CreateModel for the five tables, every CHECK and UNIQUE as a named constraint (integrity.py maps by name);
#    constant `db_default`s (order 0, version 1, flags false) and `Now()` for timestamps. There is no composite
#    foreign key, so TD-41 (a)'s deferral cannot bite; the foreign keys are DEFERRABLE INITIALLY DEFERRED as
#    Django creates them. No table is append-only, so nothing is revoked (CS-17): the runtime role keeps
#    SELECT, INSERT, UPDATE and DELETE through the default privileges of core.0001.
# 2. RunSQL: the FAQ keyword CHECK. A CASE, not AND: `jsonb_array_length` raises on a scalar and AND does not
#    short-circuit, so a scalar `keywords` must be refused as 23514, never 22023. The JSON path is `strict`:
#    lax mode unwraps a nested array before the element test, so `[["a"]]` would pass.
# 3. LAST: the reverse guard. Unapplying runs the operations backwards, so the guard runs first and refuses
#    while any content row exists: dropping the tables would erase every sponsor, speaker, FAQ entry and image.
#    SHARE mode blocks every concurrent write until this migration's transaction ends (as access.0002).

import django.db.models.deletion
import django.db.models.functions.datetime
import django.db.models.functions.text
import django.db.models.lookups
from django.db import migrations, models

KEYWORDS_CHECK = """
ALTER TABLE content_faqentry ADD CONSTRAINT content_faq_keywords_shape CHECK (
  CASE WHEN jsonb_typeof(keywords) = 'array'
    THEN jsonb_array_length(keywords) <= 30
     AND NOT jsonb_path_exists(keywords, 'strict $[*] ? (@.type() != "string")')
     AND (NOT is_published OR jsonb_array_length(keywords) >= 1)
    ELSE false END);
"""
KEYWORDS_CHECK_REVERSE = "ALTER TABLE content_faqentry DROP CONSTRAINT content_faq_keywords_shape;"

GUARD = """
DO $$
BEGIN
  LOCK TABLE content_sponsortier, content_sponsor, content_speaker, content_faqentry, content_contentimage
    IN SHARE MODE;
  IF EXISTS (SELECT 1 FROM content_sponsortier)
     OR EXISTS (SELECT 1 FROM content_sponsor)
     OR EXISTS (SELECT 1 FROM content_speaker)
     OR EXISTS (SELECT 1 FROM content_faqentry)
     OR EXISTS (SELECT 1 FROM content_contentimage) THEN
    RAISE EXCEPTION 'content.0001 cannot be reversed while content rows exist: dropping the tables would erase every sponsor, speaker, FAQ entry and image.';
  END IF;
END $$;
"""


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('events', '0002_current_config_fk'),
    ]

    operations = [
        migrations.CreateModel(
            name='SponsorTier',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=100)),
                ('description', models.TextField(blank=True, db_default='', default='')),
                ('display_order', models.IntegerField(db_default=0, default=0)),
                ('version', models.IntegerField(db_default=1, default=1)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
            ],
            options={
                'constraints': [models.UniqueConstraint(django.db.models.functions.text.Lower('name'), name='content_tier_name_ci_key'), models.CheckConstraint(condition=models.Q(django.db.models.lookups.Exact(django.db.models.functions.text.Trim('name'), ''), _negated=True), name='content_tier_name_not_blank'), models.CheckConstraint(condition=models.Q(django.db.models.lookups.LessThanOrEqual(django.db.models.functions.text.Length('description'), 1000)), name='content_tier_description_cap'), models.CheckConstraint(condition=models.Q(('display_order__range', (0, 100000))), name='content_tier_order_range'), models.CheckConstraint(condition=models.Q(('version__gte', 1)), name='content_tier_version_positive')],
            },
        ),
        migrations.CreateModel(
            name='Sponsor',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=200)),
                ('website_url', models.CharField(blank=True, max_length=500, null=True)),
                ('display_order', models.IntegerField(db_default=0, default=0)),
                ('is_active', models.BooleanField(db_default=False, default=False)),
                ('version', models.IntegerField(db_default=1, default=1)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('tier', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='sponsors', to='content.sponsortier')),
            ],
            options={
                'indexes': [models.Index(fields=['tier'], name='content_sponsor_tier_idx')],
                'constraints': [models.UniqueConstraint(django.db.models.functions.text.Lower('name'), name='content_sponsor_name_ci_key'), models.CheckConstraint(condition=models.Q(django.db.models.lookups.Exact(django.db.models.functions.text.Trim('name'), ''), _negated=True), name='content_sponsor_name_not_blank'), models.CheckConstraint(condition=models.Q(('website_url__isnull', True), ('website_url__startswith', 'https://'), _connector='OR'), name='content_sponsor_url_https'), models.CheckConstraint(condition=models.Q(('display_order__range', (0, 100000))), name='content_sponsor_order_range'), models.CheckConstraint(condition=models.Q(('version__gte', 1)), name='content_sponsor_version_positive')],
            },
        ),
        migrations.CreateModel(
            name='Speaker',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(choices=[('SPEAKER', 'Speaker'), ('JUDGE', 'Judge')], max_length=8)),
                ('name', models.CharField(max_length=200)),
                ('title', models.CharField(blank=True, db_default='', default='', max_length=200)),
                ('organisation', models.CharField(blank=True, db_default='', default='', max_length=200)),
                ('biography', models.TextField(blank=True, db_default='', default='')),
                ('session_title', models.CharField(blank=True, db_default='', default='', max_length=200)),
                ('session_time', models.DateTimeField(blank=True, null=True)),
                ('display_order', models.IntegerField(db_default=0, default=0)),
                ('is_active', models.BooleanField(db_default=False, default=False)),
                ('version', models.IntegerField(db_default=1, default=1)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('event', models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.registerableevent')),
            ],
            options={
                'indexes': [models.Index(fields=['event'], name='content_speaker_event_idx')],
                'constraints': [models.CheckConstraint(condition=models.Q(('kind__in', ['SPEAKER', 'JUDGE'])), name='content_speaker_kind_valid'), models.CheckConstraint(condition=models.Q(django.db.models.lookups.Exact(django.db.models.functions.text.Trim('name'), ''), _negated=True), name='content_speaker_name_not_blank'), models.CheckConstraint(condition=models.Q(django.db.models.lookups.LessThanOrEqual(django.db.models.functions.text.Length('biography'), 5000)), name='content_speaker_bio_cap'), models.CheckConstraint(condition=models.Q(('display_order__range', (0, 100000))), name='content_speaker_order_range'), models.CheckConstraint(condition=models.Q(('version__gte', 1)), name='content_speaker_version_positive')],
            },
        ),
        migrations.CreateModel(
            name='FaqEntry',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('question', models.CharField(max_length=300)),
                ('answer', models.TextField()),
                ('keywords', models.JSONField(db_default=models.Value([], output_field=models.JSONField()), default=list)),
                ('category', models.CharField(blank=True, db_default='', default='', max_length=60)),
                ('display_order', models.IntegerField(db_default=0, default=0)),
                ('is_published', models.BooleanField(db_default=False, default=False)),
                ('version', models.IntegerField(db_default=1, default=1)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
            ],
            options={
                'constraints': [models.CheckConstraint(condition=models.Q(django.db.models.lookups.Exact(django.db.models.functions.text.Trim('question'), ''), _negated=True), name='content_faq_question_not_blank'), models.CheckConstraint(condition=models.Q(models.Q(django.db.models.lookups.Exact(django.db.models.functions.text.Trim('answer'), ''), _negated=True), django.db.models.lookups.LessThanOrEqual(django.db.models.functions.text.Length('answer'), 5000)), name='content_faq_answer_bounds'), models.CheckConstraint(condition=models.Q(('display_order__range', (0, 100000))), name='content_faq_order_range'), models.CheckConstraint(condition=models.Q(('version__gte', 1)), name='content_faq_version_positive')],
            },
        ),
        migrations.CreateModel(
            name='ContentImage',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=40)),
                ('content_type', models.CharField(max_length=10)),
                ('byte_size', models.IntegerField()),
                ('width', models.IntegerField()),
                ('height', models.IntegerField()),
                ('sha256', models.CharField(max_length=64)),
                ('data', models.BinaryField()),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('speaker', models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='images', to='content.speaker')),
                ('sponsor', models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='images', to='content.sponsor')),
            ],
            options={
                'constraints': [models.CheckConstraint(condition=models.Q(models.Q(('sponsor__isnull', False), ('speaker__isnull', True)), models.Q(('sponsor__isnull', True), ('speaker__isnull', False)), _connector='OR'), name='content_image_one_owner'), models.UniqueConstraint(fields=('sponsor',), name='content_image_sponsor_key'), models.UniqueConstraint(fields=('speaker',), name='content_image_speaker_key'), models.UniqueConstraint(fields=('name',), name='content_image_name_key'), models.CheckConstraint(condition=models.Q(('name__regex', '^[0-9a-f]{32}\\.(jpg|png)$')), name='content_image_name_format'), models.CheckConstraint(condition=models.Q(models.Q(('content_type', 'image/png'), ('name__endswith', '.png')), models.Q(('content_type', 'image/jpeg'), ('name__endswith', '.jpg')), _connector='OR'), name='content_image_type_matches'), models.CheckConstraint(condition=models.Q(('byte_size__range', (1, 1048576)), ('byte_size', models.Func('data', function='octet_length', output_field=models.IntegerField()))), name='content_image_size'), models.CheckConstraint(condition=models.Q(('height__range', (1, 4096)), ('width__range', (1, 4096))), name='content_image_dimensions'), models.CheckConstraint(condition=models.Q(('sha256__regex', '^[0-9a-f]{64}$')), name='content_image_sha_format')],
            },
        ),
        migrations.RunSQL(sql=KEYWORDS_CHECK, reverse_sql=KEYWORDS_CHECK_REVERSE),
        # LAST: nothing on the way forward, the refusal on the way back.
        migrations.RunSQL(sql=migrations.RunSQL.noop, reverse_sql=GUARD),
    ]
