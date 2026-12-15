# ruff: noqa: S101, S608  (test assertions; fixed SQL text)
"""The content schema (content.0001): plan §3 and §4 checked against the real database.

Raw SQL runs as the restricted runtime role (`as_runtime_role`), so a CHECK or a UNIQUE rule, and not a
missing privilege, is what refuses a row. Every probe uses values of its own: a probe that succeeds keeps its
row inside the test's transaction, so probes must not collide."""

from __future__ import annotations

import importlib
import itertools
import json
import uuid

import pytest
from django.apps import apps
from django.db import DatabaseError, connection, transaction
from django.db.migrations.executor import MigrationExecutor

from apps.content.models import FaqEntry, Speaker, Sponsor, SponsorTier
from apps.core.db.privileges import privilege_problems

pytestmark = [pytest.mark.django_db]

CHECK, UNIQUE = "23514", "23505"
TABLES = (
    "content_sponsortier",
    "content_sponsor",
    "content_speaker",
    "content_faqentry",
    "content_contentimage",
)
_n = itertools.count(1)


def _violation(statement: str, params=()) -> tuple[str | None, str | None]:
    """(SQLSTATE, constraint name) of the failure of `statement`, or (None, None) when it succeeds."""
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(statement, params)
    except DatabaseError as exc:
        cause = exc.__cause__
        return getattr(cause, "sqlstate", None), getattr(
            getattr(cause, "diag", None), "constraint_name", None
        )
    return None, None


def _insert(table: str, **columns) -> tuple[str | None, str | None]:
    names = ", ".join(columns)
    marks = ", ".join("%s::jsonb" if name == "keywords" else "%s" for name in columns)
    values = [json.dumps(v) if name == "keywords" else v for name, v in columns.items()]
    return _violation(f"INSERT INTO {table} ({names}) VALUES ({marks})", values)


def _unique() -> str:
    return f"probe-{next(_n)}-{uuid.uuid4().hex[:8]}"


@pytest.fixture
def runtime(as_runtime_role):
    with as_runtime_role():
        yield


@pytest.fixture
def parents(runtime):
    tier = SponsorTier.objects.create(name=_unique())
    sponsor = Sponsor.objects.create(tier=tier, name=_unique())
    other_sponsor = Sponsor.objects.create(tier=tier, name=_unique())
    speaker = Speaker.objects.create(kind="SPEAKER", name=_unique())
    return tier, sponsor, other_sponsor, speaker


def _image(**overrides) -> dict:
    data = b"\x89PNG\r\n\x1a\n" + bytes(8)
    row = {
        "name": uuid.uuid4().hex + ".png",
        "content_type": "image/png",
        "byte_size": len(data),
        "width": 1,
        "height": 1,
        "sha256": "a" * 64,
        "data": data,
    }
    return {**row, **overrides}


# --- tiers, sponsors, speakers --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("columns", "constraint"),
    [
        ({"name": "   "}, "content_tier_name_not_blank"),
        ({"description": "d" * 1001}, "content_tier_description_cap"),
        ({"display_order": -1}, "content_tier_order_range"),
        ({"display_order": 100001}, "content_tier_order_range"),
        ({"version": 0}, "content_tier_version_positive"),
    ],
)
def test_the_tier_checks_refuse_a_bad_row_by_name(columns, constraint, runtime):
    """Mutation caught: any one CHECK removed from the migration."""
    row = {"name": _unique(), **columns}
    assert _insert("content_sponsortier", **row) == (CHECK, constraint)


def test_a_tier_or_sponsor_name_is_unique_ignoring_case(runtime):
    """SD-87, CS-17. Mutation caught: a case-sensitive key (the pre-check alone would decide)."""
    name = _unique()
    assert _insert("content_sponsortier", name=name) == (None, None)
    assert _insert("content_sponsortier", name=name.upper()) == (UNIQUE, "content_tier_name_ci_key")
    tier = SponsorTier.objects.get(name=name)
    assert _insert("content_sponsor", tier_id=tier.pk, name=name) == (None, None)
    assert _insert("content_sponsor", tier_id=tier.pk, name=name.upper()) == (
        UNIQUE,
        "content_sponsor_name_ci_key",
    )


@pytest.mark.parametrize(
    ("columns", "constraint"),
    [
        ({"name": ""}, "content_sponsor_name_not_blank"),
        ({"website_url": "http://example.org"}, "content_sponsor_url_https"),
        (
            {"website_url": "HTTPS://EXAMPLE.ORG"},
            "content_sponsor_url_https",
        ),  # M-3: the database is case-sensitive
        ({"website_url": "javascript:alert(1)"}, "content_sponsor_url_https"),
        ({"display_order": 100001}, "content_sponsor_order_range"),
        ({"version": 0}, "content_sponsor_version_positive"),
    ],
)
def test_the_sponsor_checks_refuse_a_bad_row_by_name(columns, constraint, parents):
    tier = parents[0]
    assert _insert("content_sponsor", tier_id=tier.pk, **{"name": _unique(), **columns}) == (
        CHECK,
        constraint,
    )


def test_a_sponsor_website_may_be_null_or_https(parents):
    tier = parents[0]
    assert _insert("content_sponsor", tier_id=tier.pk, name=_unique()) == (None, None)
    assert _insert(
        "content_sponsor", tier_id=tier.pk, name=_unique(), website_url="https://example.org/a"
    ) == (
        None,
        None,
    )


@pytest.mark.parametrize(
    ("columns", "constraint"),
    [
        ({"kind": "GUEST"}, "content_speaker_kind_valid"),
        ({"kind": "speaker"}, "content_speaker_kind_valid"),
        ({"name": " "}, "content_speaker_name_not_blank"),
        ({"biography": "b" * 5001}, "content_speaker_bio_cap"),
        ({"display_order": -5}, "content_speaker_order_range"),
        ({"version": -1}, "content_speaker_version_positive"),
    ],
)
def test_the_speaker_checks_refuse_a_bad_row_by_name(columns, constraint, runtime):
    row = {"kind": "JUDGE", "name": _unique(), **columns}
    assert _insert("content_speaker", **row) == (CHECK, constraint)
    assert _insert("content_speaker", kind="JUDGE", name=_unique()) == (None, None)  # the control row


# --- FAQ entries ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("columns", "constraint"),
    [
        ({"question": "  "}, "content_faq_question_not_blank"),
        ({"answer": "   "}, "content_faq_answer_bounds"),
        ({"answer": "a" * 5001}, "content_faq_answer_bounds"),
        ({"display_order": 100001}, "content_faq_order_range"),
        ({"version": 0}, "content_faq_version_positive"),
    ],
)
def test_the_faq_text_checks_refuse_a_bad_row_by_name(columns, constraint, runtime):
    row = {"question": "Q?", "answer": "A.", **columns}
    assert _insert("content_faqentry", **row) == (CHECK, constraint)


KEYWORD_CASES = [
    ("a scalar string", "x", False, False),
    ("a scalar number", 7, False, False),
    ("null", None, False, False),
    ("an object", {"a": "b"}, False, False),
    ("a number in the list", ["a", 1], False, False),
    ("a null in the list", [None], False, False),
    ("a nested list", [["a"]], False, False),
    ("31 keywords", [f"k{i}" for i in range(31)], False, False),
    ("a published entry with none", [], True, False),
    ("an empty draft", [], False, True),
    ("one keyword, published", ["a"], True, True),
    ("30 keywords, published", [f"k{i}" for i in range(30)], True, True),
]


@pytest.mark.parametrize(
    ("label", "keywords", "published", "accepted"), KEYWORD_CASES, ids=[c[0] for c in KEYWORD_CASES]
)
def test_the_keyword_check_is_a_23514_for_every_bad_shape_never_a_22023(
    label, keywords, published, accepted, runtime
):
    """CS-15: a CASE, not AND. `jsonb_array_length` raises 22023 on a scalar and AND does not short-circuit,
    so without the CASE a scalar would fail with the wrong error. Also the backstop for the service's publish
    rule.

    Mutation caught: rewrite the check with AND (a scalar gives 22023 or a pass), or drop the
    published-needs-a-keyword clause."""
    result = _insert(
        "content_faqentry", question=_unique(), answer="A.", keywords=keywords, is_published=published
    )
    assert result == ((None, None) if accepted else (CHECK, "content_faq_keywords_shape")), label


# --- images ---------------------------------------------------------------------------------------


def test_a_valid_image_row_is_accepted_for_a_sponsor_and_for_a_speaker(parents):
    _tier, sponsor, other, speaker = parents
    assert _insert("content_contentimage", sponsor_id=sponsor.pk, **_image()) == (None, None)
    assert _insert("content_contentimage", speaker_id=speaker.pk, **_image()) == (None, None)
    assert other.pk  # an unused owner, for the uniqueness probes below


@pytest.mark.parametrize(
    ("overrides", "constraint", "owners"),
    [
        ({}, "content_image_one_owner", "both"),
        ({}, "content_image_one_owner", "none"),
        ({"name": "x.png"}, "content_image_name_format", "sponsor"),
        ({"name": "A" * 32 + ".png"}, "content_image_name_format", "sponsor"),
        ({"name": "a" * 32 + ".gif", "content_type": "image/gif"}, "content_image_name_format", "sponsor"),
        ({"content_type": "image/jpeg"}, "content_image_type_matches", "sponsor"),
        ({"content_type": "image/gif"}, "content_image_type_matches", "sponsor"),
        ({"byte_size": 5}, "content_image_size", "sponsor"),
        ({"byte_size": 0, "data": b""}, "content_image_size", "sponsor"),
        ({"width": 0}, "content_image_dimensions", "sponsor"),
        ({"width": 4097}, "content_image_dimensions", "sponsor"),
        ({"height": 4097}, "content_image_dimensions", "sponsor"),
        ({"sha256": "G" * 64}, "content_image_sha_format", "sponsor"),
        ({"sha256": "a" * 63}, "content_image_sha_format", "sponsor"),
    ],
)
def test_the_image_checks_refuse_a_bad_row_by_name(overrides, constraint, owners, parents):
    """Two owners, no owner, a malformed or mismatched name, a size different from `octet_length(data)`, bad
    dimensions and a malformed hash. Mutation caught: any one CHECK removed."""
    _tier, sponsor, _other, speaker = parents
    owner = {
        "both": {"sponsor_id": sponsor.pk, "speaker_id": speaker.pk},
        "none": {},
        "sponsor": {"sponsor_id": sponsor.pk},
    }[owners]
    assert _insert("content_contentimage", **owner, **_image(**overrides)) == (CHECK, constraint)


def test_the_size_check_follows_the_bytes_and_caps_at_one_mebibyte(parents):
    _tier, sponsor, other, _speaker = parents
    over = bytes(1_048_577)
    assert _insert(
        "content_contentimage", sponsor_id=sponsor.pk, **_image(data=over, byte_size=len(over))
    ) == (
        CHECK,
        "content_image_size",
    )
    exact = bytes(1_048_576)
    assert _insert(
        "content_contentimage", sponsor_id=other.pk, **_image(data=exact, byte_size=len(exact))
    ) == (
        None,
        None,
    )


def test_an_owner_has_at_most_one_image_and_a_name_is_never_reused(parents):
    """CS-2: the database enforces one image per owner. Mutation caught: either unique key removed (a race
    would then leave two images for one owner)."""
    _tier, sponsor, other, speaker = parents
    assert _insert("content_contentimage", sponsor_id=sponsor.pk, **_image()) == (None, None)
    assert _insert("content_contentimage", sponsor_id=sponsor.pk, **_image()) == (
        UNIQUE,
        "content_image_sponsor_key",
    )
    assert _insert("content_contentimage", speaker_id=speaker.pk, **_image()) == (None, None)
    assert _insert("content_contentimage", speaker_id=speaker.pk, **_image()) == (
        UNIQUE,
        "content_image_speaker_key",
    )
    shared = uuid.uuid4().hex + ".png"
    assert _insert("content_contentimage", sponsor_id=other.pk, **_image(name=shared)) == (None, None)
    more = Sponsor.objects.create(tier=parents[0], name=_unique())
    assert _insert("content_contentimage", sponsor_id=more.pk, **_image(name=shared)) == (
        UNIQUE,
        "content_image_name_key",
    )


# --- privileges, names and the migration ----------------------------------------------------------


def test_no_content_table_is_append_only_and_the_runtime_role_is_otherwise_compliant():
    """CS-17: content rows are edited and hard-deleted, so the runtime role keeps UPDATE and DELETE
    (FR-DATA-21 does not apply). Mutation caught: a REVOKE copied from an append-only migration."""
    with connection.cursor() as cursor:
        for table in TABLES:
            cursor.execute(
                "SELECT has_table_privilege(%s, %s, p)"
                " FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) AS p",
                ["techfiesta_app", table],
            )
            assert [row[0] for row in cursor.fetchall()] == [True] * 4, table
    assert privilege_problems() == []


def test_every_constraint_the_integrity_map_and_the_services_rely_on_exists_by_name():
    expected = {
        c.name for model in apps.get_app_config("content").get_models() for c in model._meta.constraints
    }
    expected |= {"content_faq_keywords_shape", "content_speaker_event_idx", "content_sponsor_tier_idx"}
    # 4.7b1: the three announcement indexes (declared in Meta.indexes, so not in `_meta.constraints`).
    expected |= {"content_ann_active_idx", "content_ann_due_email_idx", "content_ann_event_idx"}
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT conname FROM pg_constraint WHERE conrelid::regclass::text LIKE 'content\\_%'"
            " UNION SELECT indexname FROM pg_indexes WHERE tablename LIKE 'content\\_%'"
        )
        present = {row[0] for row in cursor.fetchall()}
    assert expected <= present, sorted(expected - present)
    # 28 model constraints, the keyword CHECK and the two indexes; deliberate change (4.7b1 plan 4): the
    # announcement tables add 12 model constraints and 3 indexes (content.0002), 31 -> 46. Deliberate
    # change (4.7b2 §B.2): content.0003 drops content_ann_email_scope_4_7b1 and adds content_ann_id_event_key
    # and content_dispatch_audience_event, 46 -> 47.
    assert len(expected) == 47


def _migrate(targets) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    MigrationExecutor(connection).migrate(targets)


def _migrate_to_latest() -> None:
    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())


def _tables_exist() -> list[bool]:
    with connection.cursor() as cursor:
        out = []
        for table in TABLES:
            cursor.execute("SELECT to_regclass(%s) IS NOT NULL", [f"public.{table}"])
            out.append(cursor.fetchone()[0])
    return out


def test_the_migration_ends_with_the_reverse_guard_and_depends_on_events_only():
    module = importlib.import_module("apps.content.migrations.0001_initial")
    operations = module.Migration.operations
    kinds = [type(op).__name__ for op in operations]
    assert kinds == ["CreateModel"] * 5 + ["RunSQL", "RunSQL"]
    assert "content_faq_keywords_shape" in operations[-2].sql and "CASE WHEN" in operations[-2].sql
    last = operations[-1]
    assert last.sql == last.noop and "cannot be reversed while content rows exist" in last.reverse_sql
    assert "SHARE MODE" in last.reverse_sql
    assert module.Migration.dependencies == [("events", "0002_current_config_fk")]


def test_reversing_the_migration_is_refused_while_any_content_row_exists_and_round_trips_when_none_does():
    """TD-42 pattern. Mutation caught: no guard (every sponsor, speaker, FAQ entry and image would be
    dropped)."""
    tier = SponsorTier.objects.create(name=_unique())
    try:
        with pytest.raises(DatabaseError, match="cannot be reversed while content rows exist"):
            _migrate([("content", None)])
        assert all(_tables_exist())  # the refusal left everything alone
        assert SponsorTier.objects.filter(pk=tier.pk).exists()
        SponsorTier.objects.filter(pk=tier.pk).delete()
        for _ in range(2):
            _migrate([("content", None)])
            assert not any(_tables_exist())
            _migrate_to_latest()
            assert all(_tables_exist())
    finally:
        _migrate_to_latest()
    assert FaqEntry.objects.count() == 0
