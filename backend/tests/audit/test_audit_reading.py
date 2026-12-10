"""Audit reading (Task 13; FR-AUD-4, FR-AUD-5, AT-AUD-04; TB-33, I-15, C-14)."""

from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.accounts.models import Role
from apps.audit import csv_export, serializers, service
from apps.audit.actions import AuditAction
from apps.audit.csv_export import BOM, safe_cell
from apps.audit.models import AuditLog
from tests.access.helpers import signed_in
from tests.accounts.auth_api import Api, account, refused

pytestmark = pytest.mark.django_db

LIST = "/api/admin/audit"
MINE = "/api/audit/mine"
EXPORT = "/api/admin/audit/export"


def make_row(actor, action=AuditAction.LOGIN, *, at=None, correlation=None, participant=None, **extra):
    fields = {
        "actor": None if isinstance(actor, service._NonAccountActor) else actor,
        "actor_role": actor.role,
        "participant": participant,
        "action": action,
        "correlation_id": correlation or uuid.uuid4(),
        **extra,
    }
    if at is not None:
        fields["created_at"] = at
    return AuditLog.objects.create(**fields)


@pytest.fixture
def admin():
    return account(role=Role.ADMIN)


@pytest.fixture
def admin_api(admin):
    return signed_in(admin)


def results(response):
    assert response.status_code == 200, response.content
    return response.json()["results"]


def ids(response):
    return [r["audit_id"] for r in results(response)]


@pytest.mark.srs("FR-AUD-4")
def test_every_filter(admin_api):
    staffer = account(role=Role.COIN_MANAGER)
    person = account()
    corr = uuid.uuid4()
    a = make_row(staffer, AuditAction.LOGOUT, participant=person, correlation=corr)
    b = make_row(service.SYSTEM, AuditAction.PERMISSION_EXPIRED)
    c = make_row(service.ANONYMOUS, AuditAction.LOGIN_FAILED)
    mark = {str(a.audit_id), str(b.audit_id), str(c.audit_id)}

    def got(query):
        return {i for i in ids(admin_api.get(f"{LIST}?{query}&page_size=200")) if i in mark}

    assert got(f"actor={staffer.pk}") == {str(a.audit_id)}
    assert got("actor=SYSTEM") == {str(b.audit_id)}
    assert got("actor=ANONYMOUS") == {str(c.audit_id)}
    assert got(f"participant={person.pk}") == {str(a.audit_id)}
    assert got("action=identity.logout") == {str(a.audit_id)}
    assert got("module=access") == {str(b.audit_id)}
    assert got(f"correlation_id={corr}") == {str(a.audit_id)}
    assert got(f"actor={staffer.pk}&action=identity.logout&module=identity") == {str(a.audit_id)}


@pytest.mark.srs("FR-AUD-4")
def test_date_boundaries_and_kolkata_day(admin_api, admin):
    corr = uuid.uuid4()
    t0 = datetime(2031, 3, 1, 12, 0, tzinfo=UTC)
    rows = [make_row(admin, correlation=corr, at=t0 + timedelta(hours=h)) for h in (0, 1, 2)]

    def got(query):
        r = admin_api.get(f"{LIST}?correlation_id={corr}&{query}")
        return {i for i in ids(r)}

    iso = lambda t: t.isoformat().replace("+00:00", "Z")  # noqa: E731
    assert got(f"from={iso(t0 + timedelta(hours=1))}") == {str(r.audit_id) for r in rows[1:]}  # inclusive
    assert got(f"to={iso(t0 + timedelta(hours=1))}") == {str(rows[0].audit_id)}  # exclusive
    assert got("from=2031-03-01&to=2031-03-02") == {str(r.audit_id) for r in rows}  # Kolkata day
    # 12:00 UTC is 17:30 Kolkata: a Kolkata date boundary at 2031-03-01 00:00+05:30 = 2031-02-28 18:30 UTC
    assert got("from=2031-03-02") == set()
    # a date-only `to` is "through the end of that Kolkata day" (committee ruling)
    assert got("to=2031-03-01") == {str(r.audit_id) for r in rows}
    assert got("from=2031-03-01&to=2031-03-01") == {str(r.audit_id) for r in rows}
    assert got("to=2031-02-28") == set()
    assert got("from=2031-03-01T17%3A30%3A00%2B05%3A30&to=2031-03-01T18%3A30%3A00%2B05%3A30") == {
        str(rows[0].audit_id)
    }


@pytest.mark.srs("FR-AUD-4")
def test_date_only_chunks_neither_overlap_nor_gap(admin_api, admin):
    corr = uuid.uuid4()
    midnight = datetime(2031, 3, 1, 18, 30, tzinfo=UTC)  # 2031-03-02 00:00 in Asia/Kolkata
    spots = [-timedelta(seconds=1), timedelta(0), timedelta(seconds=1), -timedelta(days=1), timedelta(days=1)]
    rows = {d: make_row(admin, correlation=corr, at=midnight + d) for d in spots}

    def got(query):
        return {i for i in ids(admin_api.get(f"{LIST}?correlation_id={corr}&{query}"))}

    first = got("from=2031-03-01&to=2031-03-01")
    second = got("from=2031-03-02&to=2031-03-02")
    assert str(rows[-timedelta(seconds=1)].audit_id) in first
    assert str(rows[timedelta(0)].audit_id) not in first  # 00:00 of the next day belongs to the next chunk
    assert str(rows[timedelta(0)].audit_id) in second and str(rows[timedelta(seconds=1)].audit_id) in second
    assert first.isdisjoint(second)
    assert got("from=2031-03-01&to=2031-03-02") == first | second
    # a datetime `to` stays an exclusive instant
    assert str(rows[timedelta(0)].audit_id) not in got("to=2031-03-01T18%3A30%3A00Z")
    assert str(rows[timedelta(0)].audit_id) in got("to=2031-03-01T18%3A30%3A01Z")
    # `+` in an offset must be percent-encoded: a bare `+` reads as a space and is refused
    refused(admin_api.get(f"{LIST}?to=2031-03-01T18:30:00+05:30"), 400, "VALIDATION_FAILED")
    assert got("to=2031-03-02T00%3A00%3A00%2B05%3A30") >= first


@pytest.mark.srs("FR-AUD-4", "FR-API-7")
@pytest.mark.parametrize(
    "query,field",
    [
        ("actor=abc", "actor"),
        ("actor=0", "actor"),
        ("participant=x", "participant"),
        ("action=nope.nope", "action"),
        ("module=zzz", "module"),
        ("correlation_id=not-a-uuid", "correlation_id"),
        ("from=yesterday", "from"),
        ("to=2031-13-45", "to"),
        ("from=2031-03-01T10:00:00", "from"),  # no offset
        ("from=2031-03-03&to=2031-03-01", "from"),
        ("from=2031-03-02T00:00:00Z&to=2031-03-01T00:00:00Z", "from"),
        ("target=account", "target"),
        ("bogus=1", "bogus"),
        ("action=identity.login&action=identity.logout", "action"),
        ("actor=1&actor=2", "actor"),
        ("page=1&page=2", "page"),
        ("page_size=1&page_size=2", "page_size"),
        ("from=2031-03-01&from=2031-03-02", "from"),
    ],
)
def test_bad_filters_are_refused_per_field(admin_api, query, field):
    body = refused(admin_api.get(f"{LIST}?{query}"), 400, "VALIDATION_FAILED")
    assert field in body["errors"], body
    if field in ("target", "bogus"):
        assert "This field is not accepted." in str(body["errors"])
    if query.count(f"{field}=") == 2:
        assert body["errors"][field] == serializers.REPEATED


@pytest.mark.srs("FR-AUD-4", "FR-API-7")
@pytest.mark.parametrize("path", [MINE, LIST, EXPORT])
def test_a_date_past_the_calendar_end_is_a_400_not_a_500(admin_api, path):
    body = refused(admin_api.get(f"{path}?to=9999-12-31"), 400, "VALIDATION_FAILED")
    assert "to" in body["errors"]
    assert admin_api.get(f"{path}?from=9999-12-31").status_code in (200, 400)


@pytest.mark.srs("FR-AUD-4", "FR-API-7")
@pytest.mark.parametrize("path", [MINE, LIST])
def test_two_dates_in_the_wrong_order_and_the_plus_hint(admin_api, path):
    body = refused(admin_api.get(f"{path}?from=2031-03-02&to=2031-03-01"), 400, "VALIDATION_FAILED")
    assert "from" in body["errors"]
    body = refused(admin_api.get(f"{path}?to=2031-03-01T18:30:00+05:30"), 400, "VALIDATION_FAILED")
    assert "%2B" in str(body["errors"]["to"])
    assert admin_api.get(f"{path}?from=2031-03-01&to=2031-03-01").status_code == 200


@pytest.mark.srs("FR-AUD-4")
def test_a_render_failure_keeps_the_export_audit_row(admin_api, admin, monkeypatch):
    def boom(rows):
        raise RuntimeError("render failed")

    monkeypatch.setattr(csv_export, "render", boom)
    before = AuditLog.objects.filter(action="audit.exported", actor=admin).count()
    admin_api.raise_request_exception = False
    try:
        admin_api.get(f"{EXPORT}?correlation_id={uuid.uuid4()}")
    except RuntimeError:
        pass
    assert AuditLog.objects.filter(action="audit.exported", actor=admin).count() == before + 1


@pytest.mark.srs("FR-AUD-4", "FR-API-7")
@pytest.mark.parametrize("path", [MINE, EXPORT])
def test_repeated_parameters_are_refused_on_every_route(admin_api, path):
    for query in ("from=2031-03-01&from=2031-03-02", "to=2031-03-01&to=2031-03-02", "page=1&page=2"):
        name = query.split("=")[0]
        body = refused(admin_api.get(f"{path}?{query}"), 400, "VALIDATION_FAILED")
        assert body["errors"][name] == serializers.REPEATED


@pytest.mark.srs("FR-AUD-4")
def test_paging_params_allowed_and_envelope_and_order(admin_api, admin):
    corr = uuid.uuid4()
    t0 = datetime(2032, 1, 1, tzinfo=UTC)
    rows = [make_row(admin, correlation=corr, at=t0 + timedelta(minutes=m)) for m in range(5)]
    body = admin_api.get(f"{LIST}?correlation_id={corr}&page_size=2&page=1").json()
    assert body["ok"] is True and body["count"] == 5 and len(body["results"]) == 2 and body["next"]
    assert [r["audit_id"] for r in body["results"]] == [str(rows[4].audit_id), str(rows[3].audit_id)]
    row = body["results"][0]
    assert row["actor"] == {"id": admin.pk, "role": "ADMIN", "permission": ""}
    assert "name" not in str(row["actor"]) and admin.email not in str(row)
    assert {"metadata", "source_address", "correlation_id", "module"} <= set(row)


def _tie_rows(admin, corr):
    """Inserted out of time order: the larger ids carry the earlier times, and each time has two rows."""
    t1 = datetime(2034, 1, 1, 10, 0, tzinfo=UTC)
    t2 = t1 + timedelta(hours=1)
    r1 = make_row(admin, correlation=corr, at=t2)
    r2 = make_row(admin, correlation=corr, at=t1)  # larger id than r1, earlier time
    r3 = make_row(admin, correlation=corr, at=t2)  # ties r1
    r4 = make_row(admin, correlation=corr, at=t1)  # ties r2
    assert r1.id < r2.id < r3.id < r4.id
    return [str(r.audit_id) for r in (r1, r2, r3, r4)]


@pytest.mark.srs("FR-AUD-4")
def test_list_order_is_newest_first_with_id_tiebreak_across_pages(admin_api, admin):
    corr = uuid.uuid4()
    a1, a2, a3, a4 = _tie_rows(admin, corr)
    expected = [a3, a1, a4, a2]  # (-created_at, -id)
    assert ids(admin_api.get(f"{LIST}?correlation_id={corr}")) == expected
    paged = []
    for page in range(1, 5):  # page_size=1 splits every equal-timestamp pair across a page boundary
        paged += ids(admin_api.get(f"{LIST}?correlation_id={corr}&page_size=1&page={page}"))
    assert paged == expected


@pytest.mark.srs("FR-AUD-4")
def test_export_order_is_oldest_first_with_id_tiebreak(admin_api, admin):
    corr = uuid.uuid4()
    a1, a2, a3, a4 = _tie_rows(admin, corr)
    rows = _parse(_export(admin_api, f"correlation_id={corr}"))
    assert [r[0] for r in rows[1:]] == [a2, a4, a1, a3]  # (created_at, id)


@pytest.mark.srs("FR-AUD-4", "FR-RBAC-1")
@pytest.mark.parametrize("path", [LIST, EXPORT])
def test_admin_endpoints_refuse_others(path):
    assert Api().get(path).status_code == 401
    others = [role for role in Role if role != Role.ADMIN]
    assert Role.EVENT_COORDINATOR in others and len(others) == len(Role) - 1
    for role in others:
        refused(signed_in(account(role=role)).get(path), 403, "FORBIDDEN")


@pytest.mark.srs("AT-AUD-04", "FR-AUD-5")
@pytest.mark.parametrize("role", list(Role))  # every role in the catalogue, staff roles included
def test_AT_AUD_04_own_history_only(role):
    me = account(role=role)
    other = account(role=Role.COIN_MANAGER)
    person = account()
    mine = make_row(
        me,
        AuditAction.PROFILE_CHANGED,
        participant=person,
        target_type="account",
        target_id=str(person.pk),
        source_address="10.1.2.3",
        metadata={"k": "v"},
    )
    theirs = make_row(other, participant=me)  # I am the participant, not the actor
    api = signed_in(me)
    rows = results(api.get(MINE))
    got = {r["audit_id"] for r in rows}
    assert str(mine.audit_id) in got and str(theirs.audit_id) not in got
    row = next(r for r in rows if r["audit_id"] == str(mine.audit_id))
    assert "metadata" not in row and "source_address" not in row
    assert row["participant"] == {"unique_user_id": person.unique_user_id}
    assert row["target"]["id"] is None
    assert set(row["participant"]) == {"unique_user_id"}
    assert all(r["actor"].get("id") is None for r in rows)
    refused(api.get(f"{MINE}?actor=1"), 400, "VALIDATION_FAILED")
    refused(api.get(f"{MINE}?action=identity.login"), 400, "VALIDATION_FAILED")
    assert api.get(f"{MINE}?from=2000-01-01&to=2100-01-01&page_size=5").status_code == 200
    assert Api().get(MINE).status_code == 401


def _export(api, query="", **extra):
    response = api.get(f"{EXPORT}?{query}", **extra)
    assert response.status_code == 200, response.content
    return response


def _parse(response):
    raw = response.content
    assert raw.startswith(BOM)
    return list(csv.reader(io.StringIO(raw[len(BOM) :].decode("utf-8"))))


@pytest.mark.srs("FR-AUD-5")
def test_mine_withholds_every_target_id_unless_the_type_is_allowlisted(monkeypatch):
    me = account(role=Role.COIN_MANAGER)
    kinds = ("account", "permission_grant", "future_unknown_type")
    made = {kind: make_row(me, target_type=kind, target_id="4242") for kind in kinds}
    api = signed_in(me)

    def targets():
        return {r["audit_id"]: r["target"] for r in results(api.get(f"{MINE}?page_size=50"))}

    assert serializers.OWN_HISTORY_TARGET_ID_TYPES == frozenset()  # Phase 2: nothing is allowlisted
    for kind in kinds:
        assert targets()[str(made[kind].audit_id)] == {"type": kind, "id": None}
    monkeypatch.setattr(serializers, "OWN_HISTORY_TARGET_ID_TYPES", frozenset({"future_unknown_type"}))
    shown = targets()
    assert shown[str(made["future_unknown_type"].audit_id)]["id"] == "4242"
    assert shown[str(made["account"].audit_id)]["id"] is None


@pytest.mark.srs("FR-AUD-4")
def test_queries_are_bounded_and_never_read_account_secrets(admin_api, admin):
    corr = uuid.uuid4()
    for _ in range(6):
        make_row(admin, correlation=corr, participant=account())
    for path in (f"{LIST}?correlation_id={corr}", f"{EXPORT}?correlation_id={corr}"):
        with CaptureQueriesContext(connection) as ctx:
            assert admin_api.get(path).status_code == 200
        audit_sql = [q["sql"] for q in ctx.captured_queries if "audit_auditlog" in q["sql"]]
        assert audit_sql and not any("password" in sql.lower() for sql in audit_sql)
        assert len(ctx.captured_queries) <= BOUND[path.split("?")[0]], [
            q["sql"][:80] for q in ctx.captured_queries
        ]


# measured with six distinct participants: the count must not grow with the rows
# Deliberate change (4.4a plan review L-9): the export reads under `local_timeouts` (2 more statements: one
# that sets the statement timeout and one that restores it).
BOUND = {LIST: 6, EXPORT: 11}


@pytest.mark.srs("FR-AUD-4")
def test_export_format_and_single_audit_row(admin_api, admin):
    corr = uuid.uuid4()
    make_row(admin, correlation=corr, reason="=cmd|' /C calc'!A0")
    before = AuditLog.objects.filter(action="audit.exported", actor=admin).count()
    response = _export(admin_api, f"correlation_id={corr}", HTTP_ACCEPT="text/csv")
    assert response["Content-Type"] == "text/csv; charset=utf-8"
    assert "attachment" in response["Content-Disposition"]
    assert response["Cache-Control"] == "no-store" and response["X-Content-Type-Options"] == "nosniff"
    text = response.content[len(BOM) :].decode()
    assert text.startswith('"audit_id","created_at"')
    rows = _parse(response)
    assert len(rows) == 2 and "'=cmd" in rows[1][rows[0].index("reason")]
    exported = AuditLog.objects.filter(action="audit.exported", actor=admin)
    assert exported.count() == before + 1
    meta = exported.latest("id").metadata
    assert meta["row_count"] == 1 and meta["filters"] == {"correlation_id": str(corr)}


@pytest.mark.srs("FR-AUD-4")
def test_accept_csv_is_not_406_even_for_errors(admin_api):
    body = refused(admin_api.get(f"{EXPORT}?bogus=1", HTTP_ACCEPT="text/csv"), 400, "VALIDATION_FAILED")
    assert body["ok"] is False


@pytest.mark.srs("FR-AUD-4")
@pytest.mark.parametrize("char", ["=", "+", "-", "@", "\t", "\r", "\n", "＝", "＋", "－", "＠"])
def test_csv_escapes_every_trigger_character(char):
    for cell in (f"{char}x", f"  {char}x", f" \u00a0{char}x"):
        assert safe_cell(cell) == "'" + cell
    assert safe_cell("plain") == "plain" and safe_cell(None) == "" and safe_cell("a=b") == "a=b"
    assert safe_cell("   ") == "   "


@pytest.mark.srs("FR-AUD-4")
@pytest.mark.parametrize("hidden", ["\u200b", "\ufeff", "\u2060", "\u200b\u2060 ", " \ufeff "])
@pytest.mark.parametrize("char", ["=", "+", "-", "@"])
def test_csv_skips_invisible_format_characters_before_the_trigger(hidden, char):
    assert safe_cell(f"{hidden}{char}x") == f"'{hidden}{char}x"
    assert safe_cell(f"{hidden}x{char}") == f"{hidden}x{char}"  # not first: untouched
    assert safe_cell(hidden) == hidden  # only invisible characters, no trigger: left alone


@pytest.mark.srs("FR-AUD-4")
@pytest.mark.parametrize(
    "char", ["\ufe62", "\ufe63", "\ufe66", "\ufe6b", "\uff1d", "\uff0b", "\uff0d", "\uff20"]
)
def test_csv_normalises_compatibility_forms_of_the_triggers(char):
    # small-form ﹢ ﹣ ﹦ ﹫ and full-width ＝ ＋ － ＠ all fold to a trigger under NFKC
    assert safe_cell(f"{char}x") == f"'{char}x"
    assert safe_cell(f"\u200b {char}x") == f"'\u200b {char}x"
    assert safe_cell(f"x{char}") == f"x{char}"


@pytest.mark.srs("FR-AUD-4")
def test_csv_leaves_invisible_only_and_ordinary_cells_alone():
    for text in ("\u200b", "\ufeff \u2060", "\u200bplain", "\u00e9=", "5-3", "a\u200b=b"):
        assert safe_cell(text) == text


@pytest.mark.srs("FR-AUD-4")
def test_csv_header_and_metadata_cells_are_escaped(admin_api, admin, monkeypatch):
    corr = uuid.uuid4()
    meta = {"k": '=HYPERLINK("http://x","y"), z', "n": "line\nbreak"}
    make_row(admin, correlation=corr, metadata=meta)
    monkeypatch.setattr(csv_export, "COLUMNS", ("=evil", *csv_export.COLUMNS[1:]))
    rows = _parse(_export(admin_api, f"correlation_id={corr}"))
    assert rows[0][0] == "'=evil"
    cell = rows[1][-1]
    assert json.loads(cell) == meta  # quoted and round-trips, commas and newlines included
    assert not cell.startswith(tuple("=+-@"))


@pytest.mark.srs("FR-AUD-4")
def test_unfiltered_export_does_not_contain_its_own_audit_row(admin_api, admin):
    make_row(admin)
    before = set(AuditLog.objects.filter(action="audit.exported").values_list("audit_id", flat=True))
    rows = _parse(_export(admin_api, ""))
    mine = AuditLog.objects.filter(action="audit.exported").exclude(audit_id__in=before).get()
    assert str(mine.audit_id) not in {r[0] for r in rows}
    assert mine.metadata["row_count"] == len(rows) - 1
    assert str(mine.correlation_id) not in {r[16] for r in rows[1:] if r[11] == "audit.exported"}


@pytest.mark.srs("FR-AUD-4")
def test_csv_quotes_every_field_and_escapes_metadata(admin_api, admin):
    corr = uuid.uuid4()
    make_row(admin, correlation=corr, reason="\u3000＝1+1", metadata={"a": "b"})
    raw = _export(admin_api, f"correlation_id={corr}").content[len(BOM) :].decode()
    for line in raw.split("\r\n")[:2]:
        assert line.startswith('"') and line.endswith('"') and '","' in line
    rows = _parse(_export(admin_api, f"correlation_id={corr}"))
    assert rows[1][rows[0].index("reason")] == "'\u3000＝1+1"


@pytest.mark.srs("FR-AUD-4")
def test_over_cap_refused_with_no_audit_row(admin_api, admin, settings):
    corr = uuid.uuid4()
    for _ in range(3):
        make_row(admin, correlation=corr)
    settings.AUDIT_EXPORT_MAX_ROWS = 2
    before = AuditLog.objects.filter(action="audit.exported").count()
    body = refused(admin_api.get(f"{EXPORT}?correlation_id={corr}"), 400, "VALIDATION_FAILED")
    assert "from" in body["errors"] and "to" in body["errors"]
    assert AuditLog.objects.filter(action="audit.exported").count() == before
    settings.AUDIT_EXPORT_MAX_ROWS = 3  # exactly at the cap is allowed
    assert len(_parse(_export(admin_api, f"correlation_id={corr}"))) == 4


@pytest.mark.srs("FR-AUD-4")
def test_adjacent_range_exports_equal_the_unchunked_export(admin_api, admin):
    corr = uuid.uuid4()
    t0 = datetime(2033, 5, 1, 0, 0, tzinfo=UTC)
    # includes rows exactly on the boundary and two with identical timestamps
    # inserted out of time order, so ids do not follow created_at
    for minutes in (45, 30, 10, 60, 30, 0, 20, 10):
        make_row(admin, correlation=corr, at=t0 + timedelta(minutes=minutes))
    cut = (t0 + timedelta(minutes=30)).isoformat().replace("+00:00", "Z")
    whole = _parse(_export(admin_api, f"correlation_id={corr}"))
    first = _parse(_export(admin_api, f"correlation_id={corr}&to={cut}"))
    second = _parse(_export(admin_api, f"correlation_id={corr}&from={cut}"))
    assert whole[0] == first[0] == second[0]
    assert first[1:] + second[1:] == whole[1:]
    assert len(whole) == 9 and len({r[0] for r in whole[1:]}) == 8
    assert [r[1] for r in whole[1:]] == sorted(r[1] for r in whole[1:])  # oldest first
    by_id = {str(a): i for a, i in AuditLog.objects.filter(correlation_id=corr).values_list("audit_id", "id")}
    assert [(r[1], by_id[r[0]]) for r in whole[1:]] == sorted((r[1], by_id[r[0]]) for r in whole[1:])
