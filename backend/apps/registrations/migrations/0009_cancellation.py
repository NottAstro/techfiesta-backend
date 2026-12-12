# Slice 4.6d1 CP-2 (plan 4.6d section 4; RL-2, RL-7, RL-8, RL-23; FR-REG-35, 36): an Admin cancels a
# registration.
#
# Registration: cancelled_at, cancelled_by, cancellation_reason, qr_invalidated_at (SRS 16.2 names), two
# CHECKs
# (every branch NULL-safe, no database default, no composite FK), the void vocabulary gains EVENT_ENDED, the
# order
# history gains the cause EVENT_CANCELLED, a reservation may be RELEASED with the reason EVENT_CANCELLED.
#
# THIS MIGRATION IS RE-PARENTABLE (review H1). Four slices replace `registrations_registration_guard` and
# widen the
# same vocabularies: 4.6b1 (0004), 4.6e (`0006_checked_in`: the edge CONFIRMED -> CHECKED_IN), 4.6c1
# (`team_id`
# frozen in the identity row, the edges CONFIRMED -> PENDING_TEAM_CONFIRMATION and CONFIRMED -> VOID, the void
# reason MEMBER_REMOVED) and this one. So nothing here overwrites a text it did not read:
# * the guard is EDITED, not replaced: `add_cancellation(text)` takes the function body in force, unions this
# slice's edges (`MY_EDGES`) into its edge clause and appends the set-once rule for the cancellation columns,
# leaving the identity row (whatever columns it freezes, `team_id` included) and every other rule as they are;
# * the vocabularies are DATA: the values in force are read from the installed constraint, this slice's values
#     (`MY_*`) are unioned in, and a token this migration does not know makes it refuse (fail closed);
# * `refuse_unless_predecessor` refuses unless the installed guard is a text this migration knows how to edit
# (known edges, known identity columns, no cancellation rule yet); `refuse_unless_successor` refuses the
# reverse
#     unless the installed body is exactly the one this migration wrote;
#   * the reverse restores the IMMEDIATE predecessor's exact text, which is kept in the function's COMMENT.
# Order of the final chain (integrator): 4.6e -> 4.6c1 -> 4.6d1. TD-42 reverse guard last (runs first in
# reverse).

import json
import re

from django.conf import settings
from django.db import migrations, models
from psycopg import sql

REGISTRATION = "registrations_registration"
HISTORY = "registrations_orderstatechange"
RESERVATION = "registrations_capacityreservation"
FUNCTION = "registrations_registration_guard"

# --- The guard, as data
# -------------------------------------------------------------------------------------------

# The edges this slice adds. CANCELLED and VOID have no edge out.
MY_EDGES = {
    "PENDING_PAYMENT": ("CANCELLED",),
    "PENDING_TEAM_CONFIRMATION": ("CANCELLED",),
    "CONFIRMED": ("CANCELLED",),
    "CHECKED_IN": ("CANCELLED",),
}
# Every edge a predecessor may already allow (4.6b1, 4.6e, 4.6c1). An edge outside this set is a text this
# migration was not written against.
KNOWN_PREDECESSOR_EDGES = {
    "PENDING_PAYMENT": {"PENDING_TEAM_CONFIRMATION", "CONFIRMED", "VOID"},
    "PENDING_TEAM_CONFIRMATION": {"CONFIRMED", "VOID"},
    "CONFIRMED": {"CHECKED_IN", "PENDING_TEAM_CONFIRMATION", "VOID"},
}
# The identity columns the guard freezes (0001), and `team_id` (4.6c1).
KNOWN_IDENTITY = {
    "id",
    "ref",
    "event_id",
    "participant_id",
    "order_id",
    "capacity_reservation_id",
    "option_id",
    "event_config_version",
    "created_at",
    "team_id",
}
EDGE_CLAUSE_START = "IF NEW.state IS DISTINCT FROM OLD.state AND NOT ("
EDGE_RE = re.compile(r"\(OLD\.state = '([A-Z_]+)' AND NEW\.state (?:IN \(([^)]*)\)|= '([A-Z_]+)')\)")
IDENTITY_RE = re.compile(r"ROW\(NEW\.(.*?)\)\s*IS DISTINCT FROM", re.S)
CANCELLATION_MARK = "cancellation and QR invalidation are set once"
GUARD_CANCELLATION_ONCE = """    IF (OLD.cancelled_at IS NOT NULL AND NEW.cancelled_at IS DISTINCT FROM
OLD.cancelled_at)
       OR (OLD.cancelled_by_id IS NOT NULL AND NEW.cancelled_by_id IS DISTINCT FROM OLD.cancelled_by_id)
       OR (OLD.cancellation_reason IS NOT NULL AND NEW.cancellation_reason IS DISTINCT FROM
       OLD.cancellation_reason)
       OR (OLD.qr_invalidated_at IS NOT NULL AND NEW.qr_invalidated_at IS DISTINCT FROM OLD.qr_invalidated_at)
    THEN
        RAISE EXCEPTION 'a registration''s cancellation and QR invalidation are set once'
            USING ERRCODE = 'restrict_violation';
    END IF;
"""


def parse_edges(clause: str) -> dict[str, list[str]]:
    edges: dict[str, list[str]] = {}
    for old, many, one in EDGE_RE.findall(clause):
        targets = re.findall(r"'([A-Z_]+)'", many) if many else [one]
        edges.setdefault(old, []).extend(t for t in targets if t not in edges.get(old, []))
    return edges


def parse_identity(body: str) -> list[str]:
    found = IDENTITY_RE.search(body)
    return [] if found is None else [part.strip() for part in found.group(1).replace("NEW.", "").split(",")]


def _edge_clause_bounds(body: str) -> tuple[int, int]:
    start = body.index(EDGE_CLAUSE_START)
    return start, body.index("    THEN", start)


def render_edges(edges: dict[str, list[str]]) -> str:
    parts = []
    for old, news in edges.items():
        if len(news) == 1:  # the form 4.6e wrote for its one edge
            parts.append(f"(OLD.state = '{old}' AND NEW.state = '{news[0]}')")
            continue
        listed = ", ".join(f"'{state}'" for state in news)
        parts.append(f"(OLD.state = '{old}' AND NEW.state IN ({listed}))")
    return EDGE_CLAUSE_START + "\n           " + "\n        OR ".join(parts) + ")\n"


def add_cancellation(body: str) -> str:
    """The guard body in force plus this slice's edges and set-once rule. Nothing else changes: the identity
    row
    (and so `team_id`, when 4.6c1 froze it) and every other rule are carried over as they are."""
    start, end = _edge_clause_bounds(body)
    edges = parse_edges(body[start:end])
    for old, news in MY_EDGES.items():
        merged = edges.setdefault(old, [])
        merged.extend(new for new in news if new not in merged)
    body = body[:start] + render_edges(edges) + body[end:]
    if CANCELLATION_MARK not in body:
        tail = body.rindex("    RETURN NEW;")
        body = body[:tail] + GUARD_CANCELLATION_ONCE + body[tail:]
    return body


def predecessor_problem(body: str) -> str | None:
    """Why `body` is not a guard this migration can edit (None when it is)."""
    if CANCELLATION_MARK in body or "cancelled_at" in body:
        return "it already carries the cancellation rule"
    if EDGE_CLAUSE_START not in body or "    RETURN NEW;" not in body:
        return "its edge clause or its end was not found"
    start, end = _edge_clause_bounds(body)
    clause = body[start:end]
    parsed = parse_edges(clause)
    for old, news in parsed.items():
        if old not in KNOWN_PREDECESSOR_EDGES or not set(news) <= KNOWN_PREDECESSOR_EDGES[old]:
            return f"it allows an edge from {old} this migration does not know"
    # The edit re-renders the clause from the edges it parsed: refuse unless that loses nothing, so a condition
    # the parser does not understand (a conditional edge) is never silently loosened (review F5).
    if " ".join(render_edges(parsed).split()) != " ".join(clause.split()):
        return "its edge clause has a form this migration cannot reproduce exactly"
    columns = parse_identity(body)
    if not columns or not set(columns) <= KNOWN_IDENTITY:
        return "its frozen identity row names a column this migration does not know"
    return None


# --- The vocabularies, as data
# ----------------------------------------------------------------------------------

VOID_UNIVERSE = ("ORDER_EXPIRED", "ORDER_FAILED", "ROSTER_LOCK", "MEMBER_REMOVED", "EVENT_ENDED")
MY_VOID = ("EVENT_ENDED",)
CAUSE_UNIVERSE = (
    "SUBMITTED",
    "RESERVATION_LAPSED",
    "PAYMENT_SUCCEEDED",
    "PAYMENT_FAILED",
    "PAYMENT_EXPIRED",
    "ZERO_TOTAL",
    "CHILDREN_FINAL",
    "EVENT_CANCELLED",
)
MY_CAUSES = ("EVENT_CANCELLED",)
RELEASE_UNIVERSE = ("ORDER_EXPIRED", "ORDER_FAILED", "EVENT_CANCELLED")
MY_RELEASES = ("EVENT_CANCELLED",)
STRUCTURAL = {
    "VOID",
    "AWAITING_PAYMENT",
    "PAID",
    "EXPIRED",
    "FAILED",
    "COMPLETED",
    "PARTICIPANT",
    "STAFF",
    "SYSTEM",
    "ACTIVE",
    "CONVERTED",
    "RELEASED",
}


def _tokens(definition: str) -> set[str]:
    return set(re.findall(r"'([A-Z][A-Z_]+)'", definition))


def _constraint(cursor, table: str, name: str) -> str:
    cursor.execute(
        "SELECT pg_get_constraintdef(c.oid) FROM pg_constraint c "
        "WHERE c.conrelid = %s::regclass AND c.conname = %s",
        [table, name],
    )
    row = cursor.fetchone()
    if row is None:
        raise RuntimeError(f"registrations.0009: the constraint {name} was not found.")
    return row[0]


def _values(cursor, table: str, name: str, universe: tuple[str, ...]) -> list[str]:
    """The vocabulary values in force, in the universe's order; refuses on a token it does not know."""
    found = _tokens(_constraint(cursor, table, name))
    unknown = found - set(universe) - STRUCTURAL
    if unknown:
        raise RuntimeError(
            f"Refusing registrations.0009: {name} names {sorted(unknown)}; re-base this migration."
        )
    return [value for value in universe if value in found]


def _listed(values) -> str:
    return ", ".join(f"'{v}'" for v in values)


def void_shape_sql(reasons) -> str:
    return (
        f"ALTER TABLE {REGISTRATION} DROP CONSTRAINT registrations_registration_void_shape, "
        "ADD CONSTRAINT registrations_registration_void_shape CHECK ("
        "(state = 'VOID' AND voided_at IS NOT NULL AND void_reason IS NOT NULL "
        f"AND void_reason IN ({_listed(reasons)})) "
        "OR (state <> 'VOID' AND voided_at IS NULL AND void_reason IS NULL))"
    )


def history_sql(causes) -> str:
    failed = ["PAYMENT_FAILED", "PAYMENT_EXPIRED", *(c for c in causes if c == "EVENT_CANCELLED")]
    return (
        f"ALTER TABLE {HISTORY} DROP CONSTRAINT registrations_history_cause_fits, "
        "DROP CONSTRAINT registrations_history_shape, "
        "ADD CONSTRAINT registrations_history_shape CHECK ("
        f"cause IN ({_listed(causes)}) "
        "AND actor_type IN ('PARTICIPANT', 'STAFF', 'SYSTEM') "
        "AND to_state IN ('AWAITING_PAYMENT', 'PAID', 'EXPIRED', 'FAILED', 'COMPLETED') "
        "AND (from_state IS NULL OR from_state IN "
        "('AWAITING_PAYMENT', 'PAID', 'EXPIRED', 'FAILED', 'COMPLETED'))), "
        "ADD CONSTRAINT registrations_history_cause_fits CHECK ("
        "(to_state = 'AWAITING_PAYMENT' AND cause = 'SUBMITTED') "
        "OR (to_state = 'PAID' AND cause IN ('PAYMENT_SUCCEEDED', 'ZERO_TOTAL')) "
        f"OR (to_state = 'FAILED' AND cause IN ({_listed(failed)})) "
        "OR (to_state = 'EXPIRED' AND cause = 'RESERVATION_LAPSED') "
        "OR (to_state = 'COMPLETED' AND cause = 'CHILDREN_FINAL'))"
    )


def reservation_sql(releases) -> str:
    return (
        f"ALTER TABLE {RESERVATION} DROP CONSTRAINT registrations_reservation_shape, "
        "ADD CONSTRAINT registrations_reservation_shape CHECK ("
        "places = 1 AND expires_at > created_at AND ("
        "(state = 'ACTIVE' AND resolved_at IS NULL AND release_reason IS NULL) "
        "OR (state = 'CONVERTED' AND resolved_at IS NOT NULL AND resolved_at < expires_at "
        "AND release_reason IS NULL) "
        "OR (state = 'RELEASED' AND resolved_at IS NOT NULL AND release_reason IS NOT NULL "
        f"AND release_reason IN ({_listed(releases)}))))"
    )


CANCEL_CHECKS = f"""ALTER TABLE {REGISTRATION}
  ADD CONSTRAINT registrations_registration_cancel_shape CHECK (
       (state = 'CANCELLED' AND cancelled_at IS NOT NULL AND cancelled_by_id IS NOT NULL
        AND cancellation_reason IS NOT NULL AND char_length(cancellation_reason) BETWEEN 1 AND 500)
    OR (state <> 'CANCELLED' AND cancelled_at IS NULL AND cancelled_by_id IS NULL
        AND cancellation_reason IS NULL)),
  ADD CONSTRAINT registrations_registration_qr_dead_shape CHECK (
       qr_invalidated_at IS NULL OR qr_token IS NOT NULL)"""
DROP_CANCEL_CHECKS = f"""ALTER TABLE {REGISTRATION} DROP CONSTRAINT registrations_registration_qr_dead_shape,
  DROP CONSTRAINT registrations_registration_cancel_shape"""


def widen_vocabularies(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        void = _values(cursor, REGISTRATION, "registrations_registration_void_shape", VOID_UNIVERSE)
        causes = _values(cursor, HISTORY, "registrations_history_shape", CAUSE_UNIVERSE)
        releases = _values(cursor, RESERVATION, "registrations_reservation_shape", RELEASE_UNIVERSE)
        cursor.execute(void_shape_sql([*void, *(v for v in MY_VOID if v not in void)]))
        cursor.execute(history_sql([*causes, *(c for c in MY_CAUSES if c not in causes)]))
        cursor.execute(reservation_sql([*releases, *(r for r in MY_RELEASES if r not in releases)]))


def narrow_vocabularies(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        void = _values(cursor, REGISTRATION, "registrations_registration_void_shape", VOID_UNIVERSE)
        causes = _values(cursor, HISTORY, "registrations_history_shape", CAUSE_UNIVERSE)
        releases = _values(cursor, RESERVATION, "registrations_reservation_shape", RELEASE_UNIVERSE)
        cursor.execute(void_shape_sql([v for v in void if v not in MY_VOID]))
        cursor.execute(history_sql([c for c in causes if c not in MY_CAUSES]))
        cursor.execute(reservation_sql([r for r in releases if r not in MY_RELEASES]))


# --- Installing and removing the guard
# ---------------------------------------------------------------------------


def _installed_body(cursor) -> str | None:
    cursor.execute("SELECT prosrc FROM pg_proc WHERE proname = %s", [FUNCTION])
    row = cursor.fetchone()
    return None if row is None else row[0]


def _norm(body: str) -> str:
    return " ".join(body.split())


def _create(cursor, body: str) -> None:
    cursor.execute(
        f"CREATE OR REPLACE FUNCTION {FUNCTION}() RETURNS trigger LANGUAGE plpgsql AS $guard$"
        + body
        + "$guard$"
    )


def _comment(cursor, payload: str | None) -> None:
    literal = sql.Literal(payload) if payload is not None else sql.SQL("NULL")
    statement = sql.SQL("COMMENT ON FUNCTION {name}() IS {text}").format(
        name=sql.Identifier(FUNCTION), text=literal
    )
    cursor.execute(statement.as_string(cursor.cursor.connection))


def refuse_unless_predecessor(apps, schema_editor):
    """Never overwrite a text this migration did not expect (4.6e's `refuse_unless_predecessor`,
    generalised)."""
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        body = _installed_body(cursor)
        problem = "it is missing" if body is None else predecessor_problem(body)
        if problem is not None:
            raise RuntimeError(
                f"Refusing registrations.0009: the registration guard is not a text it can edit ({problem}); "
                "re-base this migration's edges onto the text in force."
            )


def install_guard(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        predecessor = _installed_body(cursor)
        successor = add_cancellation(predecessor)
        _create(cursor, successor)
        _comment(cursor, json.dumps({"predecessor": predecessor, "successor": successor}))


def refuse_unless_successor(apps, schema_editor):
    """The reverse restores the predecessor only over this migration's own text."""
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "SELECT obj_description(p.oid, 'pg_proc') FROM pg_proc p WHERE p.proname = %s", [FUNCTION]
        )
        row = cursor.fetchone()
        stored = json.loads(row[0]) if row and row[0] else None
        if stored is None or _norm(_installed_body(cursor)) != _norm(stored["successor"]):
            raise RuntimeError(
                "Refusing to unapply registrations.0009: the guard function was changed after it; "
                "re-base before reversing."
            )
        problem = predecessor_problem(stored["predecessor"])  # the text about to be restored must be sound
        if problem is not None:
            raise RuntimeError(f"Refusing to unapply registrations.0009: the stored predecessor is bad ({problem}).")


def restore_guard(apps, schema_editor):
    """The IMMEDIATE predecessor's exact text, kept in the function's comment when this migration installed
    it."""
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "SELECT obj_description(p.oid, 'pg_proc') FROM pg_proc p WHERE p.proname = %s", [FUNCTION]
        )
        stored = json.loads(cursor.fetchone()[0])
        _create(cursor, stored["predecessor"])
        _comment(cursor, None)


def refuse_reverse_while_cancelled(apps, schema_editor):
    """TD-42: never unapply while cancellation data exists; the tables are locked first."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(f"LOCK TABLE {REGISTRATION}, {HISTORY}, {RESERVATION} IN SHARE MODE")
        cursor.execute(
            f"SELECT EXISTS (SELECT 1 FROM {REGISTRATION} WHERE state = 'CANCELLED' "  # noqa: S608  (fixed names)
            "OR qr_invalidated_at IS NOT NULL OR void_reason = 'EVENT_ENDED') "
            f"OR EXISTS (SELECT 1 FROM {HISTORY} WHERE cause = 'EVENT_CANCELLED') "
            f"OR EXISTS (SELECT 1 FROM {RESERVATION} WHERE release_reason = 'EVENT_CANCELLED')"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply registrations.0009: cancellation data exists (TD-42).")


class Migration(migrations.Migration):
    dependencies = [
        ("registrations", "0006_checked_in"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunPython(refuse_unless_predecessor, migrations.RunPython.noop),
        migrations.AddField(
            model_name="registration", name="cancelled_at", field=models.DateTimeField(null=True)
        ),
        migrations.AddField(
            model_name="registration",
            name="cancelled_by",
            field=models.ForeignKey(
                db_index=False,
                null=True,
                on_delete=models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="registration", name="cancellation_reason", field=models.TextField(null=True)
        ),
        migrations.AddField(
            model_name="registration", name="qr_invalidated_at", field=models.DateTimeField(null=True)
        ),
        migrations.AddIndex(
            model_name="orderlineitem",
            index=models.Index(fields=["event", "order"], name="registrations_lineitem_ev_idx"),
        ),
        migrations.AddIndex(
            model_name="registration",
            index=models.Index(
                condition=models.Q(("state", "CANCELLED")),
                fields=["event", "cancelled_at"],
                name="registrations_reg_cancel_idx",
            ),
        ),
        migrations.RunSQL(sql=CANCEL_CHECKS, reverse_sql=DROP_CANCEL_CHECKS),
        migrations.RunPython(widen_vocabularies, narrow_vocabularies),
        migrations.RunPython(install_guard, restore_guard),
        migrations.RunPython(migrations.RunPython.noop, refuse_unless_successor),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_cancelled),
    ]
