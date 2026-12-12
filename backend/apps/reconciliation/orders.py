# ruff: noqa: E501, S608  (long documentation lines and fixed SQL text)
"""Order-level checks (FR-ANL-16a, one query per row of the SRS table, batched over order ids).

The six checks run in the caller's snapshot, 500 orders per batch, the way `registrations.verify` does. Row 1
reuses `registrations.verify`'s own query text (imported, never copied). Each finding is `(check, order ref)`
plus the order's state and total; the subject key is `ORDER:<check>:<OR-ref>` (RC-3).

Rows 2 and 5 (a child not marked paid; a child paid with no paid parent) can only arise through 4.6b1's PAID
path. They are built and run now, and find nothing until that path exists (AT-PAY-24, AT-REG-22)."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from django.db import connection

from apps.registrations import verify as registrations_verify

from .types import BATCH, ORDER_CHECKS

# Row 1 is the first query of `registrations.verify`; the label proves it is the right one.
_TOTAL_LABEL = "total differs from the line items"
assert registrations_verify._ORDER_QUERIES[0][0] == _TOTAL_LABEL  # noqa: S101, SLF001
TOTAL_MISMATCH_SQL = registrations_verify._ORDER_QUERIES[0][1]  # noqa: SLF001

# Each query returns (order ref, extra) for one batch of order ids (`o.id = ANY(%s)`).
_QUERIES: dict[str, str] = {
    "TOTAL_MISMATCH": TOTAL_MISMATCH_SQL.replace("SELECT o.ref FROM", "SELECT o.ref, NULL FROM", 1),
    "CHILD_NOT_PAID": (
        "SELECT o.ref, NULL FROM registrations_registrationorder o "
        "WHERE o.id = ANY(%s) AND o.state IN ('PAID', 'COMPLETED') AND EXISTS ("
        "SELECT 1 FROM registrations_registration r WHERE r.order_id = o.id AND NOT r.is_paid "
        "AND r.state NOT IN ('CANCELLED', 'VOID'))"
    ),
    "ACTIVE_RESERVATION_ON_CLOSED": (
        "SELECT o.ref, NULL FROM registrations_registrationorder o "
        "WHERE o.id = ANY(%s) AND o.state IN ('EXPIRED', 'FAILED') AND EXISTS ("
        "SELECT 1 FROM registrations_capacityreservation c WHERE c.order_id = o.id AND c.state = 'ACTIVE')"
    ),
    "NO_CONVERTED_RESERVATION": (
        "SELECT o.ref, NULL FROM registrations_registrationorder o "
        "WHERE o.id = ANY(%s) AND o.state IN ('PAID', 'COMPLETED') AND NOT EXISTS ("
        "SELECT 1 FROM registrations_capacityreservation c WHERE c.order_id = o.id AND c.state = 'CONVERTED')"
    ),
    "CHILD_PAID_NO_PAID_ORDER": (
        "SELECT DISTINCT o.ref, NULL FROM registrations_registrationorder o "
        "JOIN registrations_registration r ON r.order_id = o.id "
        "WHERE o.id = ANY(%s) AND r.is_paid AND o.state NOT IN ('PAID', 'COMPLETED')"
    ),
    "GATEWAY_AMOUNT_MISMATCH": (
        "SELECT DISTINCT o.ref, p.amount_paise FROM registrations_registrationorder o "
        "JOIN registrations_orderpayment l ON l.order_id = o.id "
        "JOIN payments_payment p ON p.id = l.payment_id "
        "WHERE o.id = ANY(%s) AND p.state = 'SUCCESS' AND p.amount_paise <> o.total_amount"
    ),
}
assert tuple(_QUERIES) == ORDER_CHECKS  # noqa: S101

LABELS = {
    "TOTAL_MISMATCH": "The order total differs from the sum of its line items.",
    "CHILD_NOT_PAID": "The order is paid, but a registration under it was never marked paid.",
    "ACTIVE_RESERVATION_ON_CLOSED": "The order expired or failed, but a reservation is still active.",
    "NO_CONVERTED_RESERVATION": "The order is paid, but no reservation was converted.",
    "CHILD_PAID_NO_PAID_ORDER": "A registration is marked paid, but its order is not paid.",
    "GATEWAY_AMOUNT_MISMATCH": "The gateway amount differs from the order total.",
}


@dataclass(frozen=True)
class Finding:
    check: str
    order: str
    state: str
    total_paise: int
    gateway_amount_paise: int | None

    @property
    def subject_key(self) -> str:
        return f"ORDER:{self.check}:{self.order}"

    def as_dict(self) -> dict:
        return {
            "check": self.check,
            "order": self.order,
            "order_state": self.state,
            "total_paise": self.total_paise,
            "gateway_amount_paise": self.gateway_amount_paise,
            "subject_key": self.subject_key,
            "label": LABELS[self.check],
        }


def _batches(ids: list[int]) -> Iterator[list[int]]:
    for start in range(0, len(ids), BATCH):
        yield ids[start : start + BATCH]


def findings(*, check: str | None = None) -> list[Finding]:
    """Every order-level discrepancy, in (check, order ref) order. One query for the ids, six per batch of 500
    orders and one for the flagged orders' own columns: a count that does not grow with the discrepancies."""
    wanted = [name for name in ORDER_CHECKS if check is None or name == check]
    hits: list[tuple[str, str, int | None]] = []
    with connection.cursor() as cursor:
        cursor.execute("SELECT id FROM registrations_registrationorder ORDER BY id")
        ids = [row[0] for row in cursor.fetchall()]
        for batch in _batches(ids):
            for name in wanted:
                cursor.execute(_QUERIES[name], [batch])
                hits.extend((name, row[0], row[1]) for row in cursor.fetchall())
        if not hits:
            return []
        refs = sorted({ref for _, ref, _ in hits})
        cursor.execute(
            "SELECT ref, state, total_amount FROM registrations_registrationorder WHERE ref = ANY(%s)", [refs]
        )
        own = {ref: (state, total) for ref, state, total in cursor.fetchall()}
    order = {name: index for index, name in enumerate(ORDER_CHECKS)}
    found = [Finding(name, ref, own[ref][0], own[ref][1], amount) for name, ref, amount in hits]
    return sorted(found, key=lambda f: (order[f.check], f.order))


def awaiting_payment_refs(limit: int = 50) -> tuple[int, list[str]]:
    """(count, first refs) of the orders still AWAITING_PAYMENT (O-1)."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FROM registrations_registrationorder WHERE state = 'AWAITING_PAYMENT'"
        )
        count = cursor.fetchone()[0]
        cursor.execute(
            "SELECT ref FROM registrations_registrationorder WHERE state = 'AWAITING_PAYMENT' "
            "ORDER BY id LIMIT %s",
            [limit],
        )
        return count, [row[0] for row in cursor.fetchall()]
