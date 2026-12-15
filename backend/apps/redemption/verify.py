"""Recompute the redemption stock and the redemption-hold-entry triangle from their records (4.12a plan RD-23,
adoption L-7; SRS section 18.2). The counters on an item and an allocation are caches of the append-only
movements, so the movements are the truth: `problems()` trusts no counter.

* each item's and allocation's four counters equal the sums of their movements' effects;
* each item's `reserved` equals its PENDING redemptions;
* each redemption has exactly one RESERVE movement, and at most one resolution that matches its state (a
  DISPENSE for CONFIRMED, a RETURN for CANCELLED and EXPIRED, none for PENDING);
* the redemption, its hold row and its ledger entries agree: the hold's entry and source, its state, and the
  type of each resolution entry;
* no redemption hold exists without a redemption row (an orphan the releaser could never release).

Messages name internal ids only (no reference, code, key or personal value).
"""

from __future__ import annotations

from django.db import connection

from apps.core.db.snapshot import read_snapshot


def _rows(sql: str, params=()) -> list[tuple]:
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchall()


def problems() -> list[str]:
    found: list[str] = []
    with read_snapshot():
        found += _counter_problems()
        found += _redemption_problems()
        found += _orphan_holds()
        found += _operator_problems()
    return found


def _counter_problems() -> list[str]:
    out: list[str] = []
    for table, key, label in (
        ("redemption_inventoryitem", "item_id", "item"),
        ("redemption_allocation", "allocation_id", "allocation"),
    ):
        rows = _rows(
            f"""
            SELECT t.id, t.stock_total, t.stock_remaining, t.reserved, t.dispensed,
                   COALESCE(SUM(m.d_total), 0), COALESCE(SUM(m.d_remaining), 0),
                   COALESCE(SUM(m.d_reserved), 0), COALESCE(SUM(m.d_dispensed), 0)
              FROM {table} t
              LEFT JOIN redemption_stockmovement m ON m.{key} = t.id
             GROUP BY t.id
            HAVING (t.stock_total, t.stock_remaining, t.reserved, t.dispensed)
                IS DISTINCT FROM (COALESCE(SUM(m.d_total), 0), COALESCE(SUM(m.d_remaining), 0),
                                  COALESCE(SUM(m.d_reserved), 0), COALESCE(SUM(m.d_dispensed), 0))
            """  # noqa: S608  (fixed table and column names)
        )
        out += [f"{label} {row[0]}: the counters differ from its stock movements" for row in rows]
    for (pk,) in _rows(
        """
        SELECT i.id FROM redemption_inventoryitem i
         WHERE i.reserved <> (SELECT count(*) FROM redemption_redemption r
                               WHERE r.item_id = i.id AND r.state = 'PENDING')
        """
    ):
        out.append(f"item {pk}: reserved units differ from its PENDING redemptions")
    return out


_RESOLUTION = {"CONFIRMED": "DISPENSE", "CANCELLED": "RETURN", "EXPIRED": "RETURN"}


def _redemption_problems() -> list[str]:
    out: list[str] = []
    for pk, state, reserves, resolutions, resolution_kind in _rows(
        """
        SELECT r.id, r.state,
               count(*) FILTER (WHERE m.kind = 'RESERVE'),
               count(*) FILTER (WHERE m.kind IN ('RETURN', 'DISPENSE')),
               max(m.kind) FILTER (WHERE m.kind IN ('RETURN', 'DISPENSE'))
          FROM redemption_redemption r
          LEFT JOIN redemption_stockmovement m ON m.redemption_id = r.id
         GROUP BY r.id
        """
    ):
        want = _RESOLUTION.get(state)
        if reserves != 1:
            out.append(f"redemption {pk}: {reserves} RESERVE movements (expected 1)")
        if (want is None and resolutions) or (
            want is not None and (resolutions != 1 or resolution_kind != want)
        ):
            out.append(f"redemption {pk}: its resolution movement does not match state {state}")
    for row in _rows(
        """
        SELECT r.id, r.state, h.state, h.kind, h.hold_entry_id = r.hold_entry_id, h.source_type, h.source_id
        = r.ref,
               h.resolution_entry_id, r.debit_entry_id, r.return_entry_id,
               (SELECT type FROM ledger_ledgerentry WHERE id = r.debit_entry_id),
               (SELECT type FROM ledger_ledgerentry WHERE id = r.settlement_entry_id),
               (SELECT type FROM ledger_ledgerentry WHERE id = r.return_entry_id),
               (SELECT type FROM ledger_ledgerentry WHERE id = r.hold_entry_id)
          FROM redemption_redemption r JOIN ledger_hold h ON h.id = r.hold_id
        """
    ):
        (pk, state, hold_state, kind, same_entry, source_type, same_source, resolution) = row[:8]
        debit, ret = row[8], row[9]
        debit_type, settle_type, return_type, hold_type = row[10:14]
        if kind != "REDEMPTION" or not same_entry or source_type != "redemption" or not same_source:
            out.append(f"redemption {pk}: its hold row is not the hold of this redemption")
        if hold_type != "REDEMPTION_HOLD":
            out.append(f"redemption {pk}: its hold entry is not a REDEMPTION_HOLD")
        expected_hold = {"PENDING": "ACTIVE", "CONFIRMED": "SETTLED"}.get(state, "RELEASED")
        if hold_state != expected_hold:
            out.append(f"redemption {pk}: state {state} but the hold is {hold_state}")
        if state == "CONFIRMED" and not (
            resolution == debit and debit_type == "REDEMPTION_DEBIT" and settle_type == "VENDOR_SETTLEMENT"
        ):
            out.append(f"redemption {pk}: its debit or settlement entry is not the hold's resolution")
        if state in ("CANCELLED", "EXPIRED") and not (
            resolution == ret and return_type == "REDEMPTION_RETURN"
        ):
            out.append(f"redemption {pk}: its return entry is not the hold's resolution")
    return out


def _orphan_holds() -> list[str]:
    return [
        f"hold {pk}: a redemption hold with no redemption row (the releaser cannot release it)"
        for (pk,) in _rows(
            """
            SELECT h.id FROM ledger_hold h
             WHERE h.source_type = 'redemption'
               AND NOT EXISTS (SELECT 1 FROM redemption_redemption r WHERE r.hold_id = h.id)
            """
        )
    ]


def _operator_problems() -> list[str]:
    out: list[str] = []
    # Check 6: every live operator row's account has role VOLUNTEER.
    for (pk,) in _rows(
        """
        SELECT o.id FROM redemption_stalloperator o
        JOIN accounts_account a ON a.id = o.account_id
         WHERE o.ended_at IS NULL AND a.role <> 'VOLUNTEER'
        """
    ):
        out.append(f"operator {pk}: live assignment belongs to a non-VOLUNTEER account")
    # Check 7: no live operator account is any stall's Vendor account.
    for (pk,) in _rows(
        """
        SELECT o.id FROM redemption_stalloperator o
        JOIN redemption_vendor v ON v.account_id = o.account_id
         WHERE o.ended_at IS NULL
        """
    ):
        out.append(f"operator {pk}: live assignment account owns a vendor stall")
    # Check 8: CONFIRMED operator_account is the stall Vendor or had a live assignment at confirmed_at.
    for (pk,) in _rows(
        """
        SELECT r.id FROM redemption_redemption r
        JOIN redemption_vendor v ON v.id = r.vendor_id
         WHERE r.state = 'CONFIRMED'
           AND r.operator_account_id IS NOT NULL
           AND r.operator_account_id <> v.account_id
           AND NOT EXISTS (
               SELECT 1 FROM redemption_stalloperator o
                WHERE o.vendor_id = r.vendor_id
                  AND o.account_id = r.operator_account_id
                  AND o.assigned_at <= r.confirmed_at
                  AND (o.ended_at IS NULL OR r.confirmed_at <= o.ended_at)
           )
        """
    ):
        out.append(f"redemption {pk}: operator_account had no live assignment at confirmed_at")
    return out
