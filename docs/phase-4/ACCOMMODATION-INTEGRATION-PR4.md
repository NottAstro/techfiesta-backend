# Accommodation: integrating PR #4 (Jay Naik) with the 4.13 work (Arindam Gogoi), 11 December 2026

## 1. The two implementations

| Aspect | PR #4 (`feat/hostel-accommodation`, commit `07fb1d6`, Jay Naik) | 4.13 (`wip/4.13-accommodation`, `wip/4.13-portal`; uncommitted; Arindam Gogoi) |
|---|---|---|
| State | Complete and tested. Backend tests in `tests/accommodation/test_requests.py`; CI green | Backend: models, migrations 0001/0002 and services, about 1,460 lines; **no views, URLs or tests yet**. Portal: screens built, 849/849 Vitest |
| Records | `HostelRequest`: one per account | `Settings`, `GenderOption`, `ParticipantGender`, `AccommodationPreference`, `Application`, `Occupant`, `ApplicationPayment` |
| Purpose | A free hostel **request**, reviewed by an Admin (APPROVED / WAITLISTED / REJECTED with a note) | The SRS §12 **paid booking**: groups of 1–4, flat charge per person, capacity with a provisional hold, CONFIRMED only on a verified webhook, no refunds |
| Gender | Hard-coded `MALE` / `FEMALE` | Admin-maintained list (ED-C5, owner pending); stored only with consent semantics (ED-32) |
| Extra data | Room type, arrival window, travel mode and origin, food, roommates text, **medical, accessibility, emergency contact** | FR-ACM-13 only; the extras are escalated (ED-C12) |
| Participant UI | `frontend/src/pages/Accommodation.jsx` (the public site inside this repository) | Not built yet (planned on the website's profile) |
| Admin UI | `admin-portal/src/pages/accommodation/HostelRequests.tsx` ("Hostel requests" tab) | `admin-portal/src/pages/accommodation/{Applications,ApplicationDetail,AccommodationSettings,GenderOptions}.tsx` |
| API | `GET/PUT/DELETE /api/accommodation/request`; `GET /api/admin/accommodation/requests` and `/summary`; `PATCH /api/admin/accommodation/requests/<pk>` | Planned under `/api/accommodation/*` (preference, application, summary) and `/api/admin/accommodation/{settings,gender-options,applications}` |
| Shared names | App label `accommodation`; capability `MANAGE_ACCOMMODATION` | The same |

## 2. The integrated design (team decision under delegated authority; business choice escalated)

1. **One Django app, `accommodation`, one migration chain.**
   - PR #4's `0001_initial` (`HostelRequest`) stays as it is.
   - The 4.13 tables become `0002_*` and `0003_*`, depending on it.
   - No second app and no competing migration graph.
2. **Nothing of either developer's is deleted.**
   - `HostelRequest`, its API, its site page and its Admin tab stay exactly as written.
   - The 4.13 settings, gender list, preference, paid applications and their screens are added beside them.
3. **One shared capability, `MANAGE_ACCOMMODATION`** (both already use the name), and one Accommodation section in the Admin Portal. "Hostel requests" (PR #4) and "Applications", "Settings" and "Gender options" (4.13) are sub-pages. No duplicate navigation item.
4. **No two live intake flows at once:** an Admin setting chooses the participant intake (`CLOSED`, `REQUESTS` or `BOOKING`).
   - **Default `CLOSED`** (ED-34, owner ACC-1 on 11 December 16:44). The owner's intended flow is the paid `BOOKING`, and no mode launches without approval (ED-C15).
   - `REQUESTS` (PR #4's free hostel request) is preserved and selectable. It is not the approved participant experience.
   - The participant API answers only the active mode. The other mode's records stay readable by Admin.
5. **Gender.**
   - Until the owner supplies the values (ED-C5), the 4.13 gender list is seeded with nothing.
   - PR #4's hard-coded values stay in its own flow, flagged for the owner.
   - When the list is supplied, both flows read it; that follow-up is recorded.
6. **Robustness fixes owed to PR #4's code** (no behaviour change), done on the integration branch with tests and credited in the commit message:
   - NUL-safe text and search inputs (TD-42; today a NUL gives a 500);
   - festival-period bounds on the dates;
   - a required reason on an Admin decision (SD-93 pattern).

## 3. Owner decisions (Category C)

- **ACC-1 — DECIDED by the owner (11 December 16:44):** the intended workflow is the **paid booking**. Both flows are built behind `intake_mode`, which defaults to `CLOSED`. Opening needs approval (ED-34, ED-C15).
- **ACC-2 — DECIDED by the owner (11 December 16:44):** **medical information, accessibility requirements and an emergency contact are REQUIRED** in the booking. Built per ED-33:
  - structured, required, per occupant;
  - a separate purgeable table, Admin-only, with every read audited;
  - a purpose disclosure on the form and configurable retention.

  **Still pending:** the institutional privacy approval and the retention period (ED-C14). BOOKING cannot open without them.
- **ACC-3 — DECIDED by the owner (11 December 16:44):** gender is **mandatory**, from the Admin-maintained list. The booking flow does not hard-code values. The institution still supplies the list (ED-C5); until then BOOKING cannot open. PR #4's `MALE`/`FEMALE` stays in its own flow, and harmonising it is a follow-up.
- **ACC-4: which public site is canonical** (Category C, because it is a repository ownership decision). Compared on 11 December 16:50:
  - **The fork `leo-leo-691/techfiesta-ui` @ `5dc19fa`:**
    - The **deployed** site (`deploy-gcp/deploy.sh` `FRONTEND_SHA`).
    - Has the live catalogue (`catalogue.js`), the terms and privacy page with consent links (`NOTICE_VERSION` matches the backend's `CONSENT_NOTICE_VERSION`), and campus "Other" (`campusOther`, SD-119). Its `auth.js` is 207 lines against 178.
    - No accommodation page.
  - **In-repo `frontend/` (PR #4):** the same 13 pages, but **without** those four integrations, so its signup would fail the backend's consent and campus contract. It has Jay's `Accommodation.jsx`.
  - **Recommendation:** the fork is canonical.
    - Port Jay's `Accommodation.jsx` into the fork with attribution in the commit message, extended to the BOOKING flow and the ED-33 fields.
    - Leave `frontend/` in this repository unchanged until the owner decides whether to retire it. Nothing is deleted.

## 3a. File-level collision map (checked 11 December, 16:30, on `a373f4f` and the uncommitted 4.13 worktrees)

| Path or registry | PR #4 (Jay Naik) | 4.13 (Arindam Gogoi) | Resolution |
|---|---|---|---|
| `apps/accommodation/apps.py` | 7 lines | 17 lines (it also wires the payable and the sweep) | Keep PR #4's config class. Add the 4.13 `ready()` wiring to it |
| `apps/accommodation/models.py` | `HostelRequest` | 7 models | One file: `HostelRequest` unchanged, with the 4.13 models after it |
| `migrations/0001_initial.py` | `HostelRequest` | 4.13 tables | PR #4's `0001` is kept as written. The 4.13 `0001` becomes `0002_booking` and its `0002_composite_keys` becomes `0003`, each depending on the previous one |
| `urls.py` / `views.py` | 6 routes | Not written yet | PR #4's routes stay at their paths. The 4.13 routes go under different paths (`accommodation/application*`, `admin/accommodation/{settings,gender-options,applications}`). No path is shared |
| Other backend modules | — | `configuration`, `genders`, `submission`, `preference`, `locks`, `validation`, `wording`, `refs`, `types`, `texts`, `errors`, `clock`, `emails` | Added as they are. No name clash |
| `festival` migration | None | `0006_accommodation_limits` | Renumbered after the 4.12a (`0006`) and 4.5 migrations |
| Capabilities | `REQUEST_ACCOMMODATION` (Participant), `MANAGE_ACCOMMODATION` (Admin) | `APPLY_ACCOMMODATION` (Participant), `MANAGE_ACCOMMODATION` (Admin) | One `MANAGE_ACCOMMODATION`, defined identically on both sides. **Both participant capabilities are kept**, each gating its own intake flow, so the intake-mode switch can never let one flow's permission open the other |
| Audit actions | `requested`, `updated`, `withdrawn`, `decided` | `submitted`, `submission_refused`, `gender_*`, `payment_*`, `paid`, `confirmed`, `rejected`, `expired`, `settings_changed`, `gender_option_*` | No overlap; both sets are kept. `accommodation.decided` joins the reason-required set (robustness fix 3, §2.6) |
| `INSTALLED_APPS` | `apps.accommodation` | `apps.accommodation` | Once |
| Beat schedule | None | `accommodation-expire-holds` | Added |
| Portal `api/accommodation.ts` | 95 lines (requests) | 166 lines (applications, settings, gender options) | One module: PR #4's functions and types unchanged, with the 4.13 ones after them. Names are checked for clashes at integration |
| Portal pages | `HostelRequests.tsx` | `Applications`, `ApplicationDetail`, `AccommodationSettings`, `GenderOptions` (plus 849/849 Vitest) | All kept |
| Portal route `/accommodation` | `HostelRequests` | `Applications` | **The same path, a real conflict.** `/accommodation` becomes the section landing page with sub-navigation: `/accommodation/requests` (PR #4), `/accommodation/applications` and `/:ref`, `/accommodation/settings`, `/accommodation/gender-options` (4.13). PR #4's page is unchanged; only its path moves |
| Portal navigation | "Hostel requests" | "Accommodation" | One item, "Accommodation" (§2.3) |
| Participant site | `frontend/src/pages/Accommodation.jsx` | Not built | Kept. The fork's equivalent waits for ACC-4 |

**Valid functionality kept from each:**
- **PR #4:** the whole free-request flow (model, 6 endpoints, Admin review with a note, summary counts, site page, Admin tab) and its tests.
- **4.13:** the SRS §12 booking design (settings, gender list, preference, the capacity hold with its lock and trigger, ED-32 gender handling) and its portal screens.

**Not accepted as is, from either side:**
- **PR #4:** the three robustness gaps in §2.6, and the health and emergency-contact fields (pending ACC-2).
- **4.13:** its claim on `/accommodation` and its standalone `0001` migration.

## 4. Order of work

1. Merge PR #4 into `main` (after its suite and checks).
2. Commit 4.12a.
3. Integrate the security commit `ca97788`.
4. Merge `origin/main` into `phase-4/business-modules`, resolving the Paradox theme against `0035daf` and the shared registries.
5. Rebase the 4.13 work onto PR #4's app as `0002+` (§2) on `wip/4.13-accommodation`.
6. Build the mode switch and the views and tests.
7. Integrate.
