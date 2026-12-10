# Phase 2 — Task 13 Implementation Plan: Audit Reading (DRAFT for CP-0)

**Status:** **Draft, 2026-12-09. Not approved; nothing is implemented.** Prepared by the architect agent during the overnight mission.
**Committee status (2026-12-09, autonomous run; not owner-approved):** P-1 to P-8 were resolved by the specialist committee (`docs/reviews/AUTONOMOUS-EXECUTION-STATUS.md` §3, C-14 as amended in §3.2). See §8. Implementation follows Task 11, because it uses the `VIEW_FULL_AUDIT` capability.
- **Can be implemented** once P-1 to P-8 are answered. None needs a migration, a new error code, an SRS change or a gate change.
- **Recommended start:** after Task 10 is accepted, because the tests use the Task 10 staff roles.

**Labels:** [SRS] SRS v1.4 · [A: id] approved decision · [C] existing convention · [P] proposal needing the owner.

## 1. Scope
- **FR-AUD-4 [SRS]:** Admin can view, filter (actor, participant, action, module, correlation ID, date range) and export the full history.
- **FR-AUD-5 and AT-AUD-04 [SRS]:** staff see their own history. I-15 extends this to every role.
- **Export:** the export is itself audited [A: TB-33].
- **Stays Pending:**
  - AT-AUD-03 needs ledger rows (Phase 4).
  - FR-AUD-6 and AT-AUD-05 belong to Phase 6.
- **Infrastructure scope only:** FR-ANL-21 and FR-ANL-22 / AT-ANL-08.
- **No migration:** the indexes already exist (actor and participant foreign keys, `audit_correlation_idx`, `audit_action_idx`, `audit_module_idx`, `audit_created_at_idx`).

## 2. Endpoints (GET only, standard envelope, `EnvelopePageNumberPagination`)
| Route | Permission | Source |
|---|---|---|
| `GET /api/audit/mine` | signed in | [A: TB-33, I-15] |
| `GET /api/admin/audit?actor=&participant=&action=&module=&correlation_id=&from=&to=` | Admin (`IsAdmin`, SD-35) | [A: TB-33] |
| `GET /api/admin/audit/export` (CSV, same filters, audited) | Admin | [A: TB-33] |

- **Gate:** unchanged (FR-RBAC-14p, I-4, SD-26).
- **Invalid filters** get 400 `VALIDATION_FAILED`.
- **Accounts** are addressed by internal id (I-8).
- **Content negotiation:** a client sending only `Accept: text/csv` would get 406, so the SPA must accept `*/*`.

## 3. Design
- **New code:** `apps/audit/selectors.py`, `serializers.py`, `export.py` and `views.py` (thin), plus `urls.py`, registered before the `/api` catch-all. Queries use `select_related("actor", "participant")`.
- **Export, in one transaction:**
  1. Read the rows.
  2. Record `audit.exported` with the filters and the row count.
  3. Commit.
  4. Respond: `text/csv; charset=utf-8`, attachment, `no-store`, `nosniff`.
- **CSV formula-injection escaping (security-required):** prefix `'` to any cell that starts with `=`, `+`, `-`, `@`, a tab or a carriage return, and quote every field.
- **Not audited:** viewing the list (FR-AUD-1 does not list it).

## 4. Owner decisions needed at CP-0 [P]
| # | Gap | Options | Recommendation |
|---|---|---|---|
| P-1 | What "own history" covers | a) rows where the caller is the actor · b) actor or participant · c) b, with the subject's rows redacted | a (FR-AUD-5's "account for their own work"; b would expose the acting staff's identity, reasons, and the source addresses of failed logins against the account, NFR-PRIV-1) |
| P-2 | What an Admin row shows | a) every FR-AUD-2 column plus `module`, `metadata`, `source_address`; actor `{id, role, permission}`; participant `{id, unique_user_id}`; no names or emails · b) a, plus names | a |
| P-3 | What a `/mine` row shows | everything except `source_address` and `metadata`; participant by Unique User ID only; no internal account ids for participant callers | as stated |
| P-4 | Ordering | list newest first (`-created_at, -id`); export oldest first; page drift accepted (clients may pin `to`) | yes |
| P-5 | Filter rules | `from` inclusive, `to` exclusive; ISO 8601 with offset, or a date taken as an Asia/Kolkata day; `from > to` refused; `actor` accepts an id, `SYSTEM` or `ANONYMOUS`; unknown parameters refused; `/mine` accepts `from`/`to` only | yes |
| P-6 | Export size | a) in memory, capped at 50,000 rows (400 above that), UTF-8 with BOM · b) streamed with no cap · c) an asynchronous file | a now; revisit in Phase 6 |
| P-7 | Traceability | full scope for FR-AUD-4, FR-AUD-5, AT-AUD-04; infrastructure scope only for FR-ANL-21/22 and AT-ANL-08 | yes |
| P-8 | A `target` filter (staff accounts are recorded as targets) | a) defer · b) add now (not in the SRS, unindexed) | a |

## 5. Tests
| File | Cases | IDs |
|---|---|---|
| `tests/audit/test_admin_audit_list.py` | each filter, alone and combined; `SYSTEM`/`ANONYMOUS`; invalid and unknown parameters; date edges and Kolkata dates; ordering ties; stable count across pages; non-Admin 403, anonymous 401; field allowlist (no credential in any row); correction rows | FR-AUD-4, FR-API-7, AT-AUD-02 |
| `tests/audit/test_audit_mine.py` | each role sees only its own rows (P-1); the P-3 allowlist; gate states | AT-AUD-04, FR-AUD-5 |
| `tests/audit/test_audit_export.py` | same rows as the list; exactly one `audit.exported` row, not inside its own file; escaping of every trigger character; the cap; headers; errors in the JSON envelope; non-Admin 403 | FR-AUD-4; FR-ANL-22 (infrastructure) |

## 6. Checkpoints
| Checkpoint | Content |
|---|---|
| CP-0 | owner answers P-1 to P-8 |
| T13-A | selectors and the Admin list |
| T13-B | `/mine` |
| T13-C | export |
| T13-D | traceability, docs and verification; stop for acceptance |

Stop if a migration, a new error code, a gate change or a contract change becomes necessary.

## 7. Risks
- The unfiltered `COUNT(*)` grows with the table; acceptable at festival scale.
- `created_at` is the time the transaction started.
- Task 11 may replace `IsAdmin` with a capability class.
- `config/urls.py` is shared with Tasks 11 and 12.

## 8. Committee resolutions (2026-12-09; supersede §4 where they differ)

- **P-5, amended (committee ruling C-16, 2026-12-09):** a date-only `to` covers the whole Asia/Kolkata day, so its exclusive bound is 00:00 of the next day. A date-time `to` stays exclusive, and a date-only `from` is 00:00 inclusive. When both bounds are date-only, `from` later than `to` is refused, comparing the dates. `+` in an offset must be percent-encoded, or `Z` used.
- **P-1 to P-5, P-7, P-8:** as recommended in §4, except as amended above. P-8 is option (a), defer. The `/mine` rows contain no `metadata` and no `source_address`.
- **P-6 (a), for Phase 2 only:**
  - The cap is a **setting**, not a literal.
  - An over-cap request returns 400 `VALIDATION_FAILED`, names `from` / `to`, and writes no audit row.
  - The export fetches cap + 1 rows in one query; there is no separate COUNT, because of snapshot skew.
- **FR-AUD-4 ("export the full audit history"):** Tested only together with a test proving that adjacent date-range chunks reproduce the unchunked export exactly, with no gaps and no duplicates. Otherwise it stays Partial. Revisit streaming before ledger volume arrives (Phase 4.4).
- **CSV:**
  - Every cell (headers and the metadata JSON included) is escaped against formula injection. Leading whitespace is stripped first, then a cell starting with `= + - @`, TAB, CR, LF or a full-width `＝ ＋ － ＠` is prefixed with `'`.
  - `csv.QUOTE_ALL`, UTF-8 with BOM.
  - Content negotiation is ignored, so `Accept: text/csv` cannot produce a 406 outside the envelope.
- **Export method:** stays `GET` (TB-33 approved). The security auditor recommended `POST` with CSRF, since a cross-site link can make an Admin's browser write an `audit.exported` row; it leaks no data. Recorded as debt.
- **Access:** the views use `HasCapability(VIEW_FULL_AUDIT)` for Admin and `VIEW_OWN_HISTORY` for `/mine` (Task 11).
