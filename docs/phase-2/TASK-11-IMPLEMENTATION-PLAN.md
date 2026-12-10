# Phase 2: Task 11 implementation plan (permission grants)

**Status:**
- Approved internally by the specialist committee on 2026-12-09, during the autonomous run the owner delegated.
- **Not owner-approved.** Decision record: `docs/reviews/AUTONOMOUS-EXECUTION-STATUS.md` §3 (C-1 to C-8 as amended in §3.2).
- Prepared from the architect, security-auditor, database-engineer and integration-engineer reviews, and challenged by the code-reviewer.

**Labels used in this document:**

| Label | Meaning |
|---|---|
| [SRS] | Required by SRS v1.4 |
| [A: id] | An earlier approved decision |
| [C-x] | A committee decision; "prov." marks a provisional one |

## 1. Scope and targets

| Requirement | Target |
|---|---|
| FR-RBAC-3a (catalogue) | Tested |
| FR-RBAC-3b | Grant level only. AT-RBAC-18 and 19 need SideQuest endpoints (Phase 4.8) |
| FR-RBAC-3c | **Partial.** Expiry is built; scope columns arrive in Phase 4.3 / 4.8, and any `scope` sent now is refused |
| FR-RBAC-3d, AT-RBAC-20 | Tested |
| FR-RBAC-8 | Tested |
| FR-RBAC-9, AT-RBAC-11 | Tested |
| FR-RBAC-16, AT-RBAC-10 | **Partial.** Proven against a test-only Proctor probe at `scope="infrastructure"` until Phase 4.8 [A: master plan R11] |
| NFR-SEC-2 (revocation half) | Tested |
| FR-AUD-1 ("permission grants, revocations, expiry") | Tested for this category |

**No migration.** The `PermissionGrant` model, its CHECKs and the `access.permission_granted`, `access.permission_revoked` and `access.permission_expired` audit actions already exist. **No new error code.**

## 2. Rules

**Who may hold each permission** [C-2]:
- `PROCTOR`: SideQuest Manager, Event Coordinator, or Volunteer [SRS FR-RBAC-8].
- `SIDEQUEST_MANAGE` and `SIDEQUEST_REVIEW`: Event Coordinator only [SRS FR-RBAC-3a].
- `EVENT_MANAGE`: never stored [SRS; DB CHECK].
- Every target must be `ACTIVE`. A Volunteer must also have security state `NONE` [A: OD-31].

**Who may grant and revoke** [SRS §15.4a L3273; §2.2.3; §2.2.4 L404; C-2]:
- Admin: every grantable permission.
- SideQuest Manager: `PROCTOR` only.
- Event Coordinator: `PROCTOR` to Volunteers only (prov.).
- Nobody may grant or revoke their own permission (prov.).

**Effective permission** [C-3], read per request by one selector and never cached. A grant counts only if all of these hold:
- it is not revoked;
- `expires_at` is null or after the current time;
- the holder's current role may hold the permission;
- the holder is `ACTIVE`;
- a Volunteer holder has security state `NONE`.

**Role change** [C-3] (`staff_accounts.change_role`): revokes, in the same transaction, every live grant the new role may not hold. Each revocation is audited as `access.permission_revoked` with the role change's correlation id. Sessions already end with the role change [A: Task 10].

**One live grant** per (account, permission) [C-4, prov.]. A duplicate returns 400. Consequence: extending a shift means revoking and re-granting, and the revoke signs the holder out.

**Sessions** [C-1]:
- A revocation deletes all of the target's sessions.
- A grant leaves sessions alone.
- An expiry leaves sessions alone; the grant simply stops counting.

## 3. Endpoints [C-6]

| Route (URL name) | Body | Success | Who |
|---|---|---|---|
| `POST /api/admin/permissions/grant` (`admin-permission-grant`) | `{account_id, permission, expires_at?}` | 201 `{ok, grant}` | Admin, SideQuest Manager, Event Coordinator, per §2 |
| `POST /api/admin/permissions/revoke` (`admin-permission-revoke`) | `{grant_id, reason?}` | 200 `{ok, grant}` | Same |
| `GET /api/admin/accounts/<id>/grants` (`admin-account-grants`) | — | 200 paginated `{ok, count, next, previous, results}` | Admin sees all grants. SideQuest Manager and Event Coordinator see only `PROCTOR` grants on targets within their authority |

**`grant` object:**
`{id, account_id, permission, scope: null, granted_by, granted_at, expires_at, revoked_by, revoked_at, status}`, where `status` is `ACTIVE`, `EXPIRED` or `REVOKED`.

- Timestamps are ISO 8601 with an offset.
- List results are ordered active first, then newest first.

**Errors** (existing codes only):
- 400 `VALIDATION_FAILED`:
  - unknown permission, or `EVENT_MANAGE`;
  - an ineligible target role or state;
  - `expires_at` not in the future;
  - a `scope` field, or any unknown field ("This field is not accepted.");
  - a duplicate live grant (`errors.permission`);
  - revoking a grant that is not live (`errors.grant_id`).
- 403 `FORBIDDEN`: wrong grantor, a target outside the actor's authority, or a self-target.
- 404 `NOT_FOUND`: unknown account, or unknown grant.
- Gate codes as usual.

`GET /api/auth/me` keeps its `permissions` shape, but now uses the selector.

## 4. Locking [C-5]

Grant and revoke each run in one transaction, in this order:
1. Lock the actor and target rows in **ascending primary-key order**: target `FOR UPDATE`, actor `FOR SHARE`.
2. Re-check the actor's state and authority, and the target's role, state and security state.
3. Lock the grant rows `FOR UPDATE`.
4. Insert the grant, or set `revoked_by` / `revoked_at`.
5. Delete the target's sessions (revoke only).
6. Write the audit row.

Grants take no advisory lock; they never change the active-Admin set [A: SD-71].

**Why this order:** locking the target alone lets two staff granting to each other deadlock. Locking the actor `FOR UPDATE` deadlocks with suspend, whose audit insert takes `KEY SHARE` on the actor.

## 5. Expiry sweep [C-7]

- **Task:** `access.record_expired_grants`, run by Celery beat about every 60 s [A: TB-68].
- **Serialisation:** sweepers serialise on a transaction-level advisory lock whose key is distinct from the active-Admin key.
- **Candidates:** unrevoked grants with `expires_at <= now()`, locked `FOR UPDATE SKIP LOCKED`.
- **Re-check:** a **new statement** looks for an existing `access.permission_expired` row (`target_type="permission_grant"`, `target_id=<id>`), so a stale snapshot cannot write a duplicate.
- **What it writes:** one audit row per lapse, actor SYSTEM, `metadata.expires_at`.
- **What it never touches:** sessions and grant columns.

## 6. Audit

Every grant, revoke and expiry row carries:
- target `("permission_grant", id)`;
- `participant` = the holder;
- metadata `{account_id, permission, expires_at}`;
- `actor_role`;
- the revoke reason, when given, in `reason`.

## 7. Capabilities [C-8]

`apps/access/capabilities.py` encodes the Phase 2 rows of §2.4.

| Capability | Who |
|---|---|
| `CREATE_STAFF_ACCOUNT` | Admin |
| `MANAGE_VOLUNTEERS` | Admin and Event Coordinator [A: OD-11] |
| `APPROVE_EXTERNAL` | Admin |
| `GRANT_PROCTOR` | Admin, SideQuest Manager, Event Coordinator |
| `GRANT_ANY` | Admin |
| `ISSUE_CREDENTIALS` | Admin, plus the Event Coordinator's Volunteer setup-link reissue [A: SD-79]; the scope stays in the service |
| `CONFIGURE_PLATFORM` | Admin |
| `VIEW_FULL_AUDIT` | Admin |
| `VIEW_OWN_HISTORY` | All roles |

- `HasCapability` replaces `IsAdmin` and `IsAdminOrEventCoordinator` with **no behaviour change**; a test pins every existing route's access.
- A cell-by-cell test checks the table against §2.4.

## 8. Tests

| File | Covers |
|---|---|
| `tests/access/test_capabilities.py` | The table against §2.4; existing routes unchanged |
| `tests/access/test_grants.py` | Full grantor × permission × target-role matrix; Event Coordinator to a non-Volunteer → 403; self-grant → 403; ineligible target state or security state; `EVENT_MANAGE` refused (API and DB); `scope` refused; duplicate → 400; revoke of a non-live grant → 400; AT-RBAC-20 grants view and its scoping for non-Admins; `/me` uses the selector |
| `tests/access/test_revocation_sessions.py` | AT-RBAC-10 with the probe: allowed, revoke, 401, sign in again, 403; a replayed cookie is refused; the actor's session is kept; a grant keeps sessions |
| `tests/access/test_grant_expiry.py` | AT-RBAC-11: refused exactly at `expires_at == now`, with the session kept; the sweep writes exactly one audit row per lapse and nothing for revoked grants |
| `tests/accounts/test_staff_account_lifecycle.py` (extended) | Role change revokes ineligible grants |
| `tests_committed/test_grant_concurrency.py` | Two managers granting to each other (no deadlock); grant racing a suspend or role change; login racing a revocation; two sweepers |

## 9. Checkpoints

| Checkpoint | Content |
|---|---|
| T11-A | Capabilities and selector |
| T11-B | Grant, revoke and the role-change revocation |
| T11-C | Sweep and concurrency |
| T11-D | Grants view, traceability, verification, review |

**Stop if:**
- a migration, a new error code or a gate change becomes necessary;
- an earlier test would have to be weakened.
