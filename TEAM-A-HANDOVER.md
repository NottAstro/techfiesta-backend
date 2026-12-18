# Team A handover: TechFiesta'27 full-stack baseline

**Audience:** Team A (the public-site team). You can clone `main`, run the whole stack on one machine with synthetic data, and carry on building the public site against a real backend.

> Status of the figures below is recorded in [`docs/handover/COMPLETION-REPORT.md`](docs/handover/COMPLETION-REPORT.md). Read that file for exact test counts and commit hashes.

## 1. What is in this repository

| Folder | What | Local address |
|---|---|---|
| `backend/` | Django 5 + DRF API on PostgreSQL 17, Redis 7, Celery | http://127.0.0.1:8000 |
| `admin-portal/` | Staff Admin Portal (React, TypeScript, Vite) | http://127.0.0.1:5173 |
| `frontend/` | **Your public festival site** (React, Vite, three.js) | http://localhost:5174 |
| `scripts/` | Test and demo tooling (`test-isolated.sh`, demo seeds, runtime walk) | |
| `docs/` | SRS v1.4, API conventions, per-slice records, decisions | |

SRS v1.4 (`docs/TECHFIESTA26-ADMIN-PORTAL-SRS.md`) is the authority and is unchanged. Corrections proposed since are collected in `docs/SRS-v1.5-ERRATA-DRAFT.md` and `docs/phase-4/PHASE-4-SRS-V1.5-ERRATA-REVIEW.md`; **no v1.5 has been issued**.

## 2. Which branch to clone

```bash
git clone https://github.com/leo-leo-691/techfiesta-backend.git
cd techfiesta-backend          # default branch: main
```

`main` is the verified integration baseline. Create your own branch from it (`git switch -c team-a/<topic>`). Do not push to `main` directly.

## 3. Run it in about five minutes

Prerequisites: Docker Desktop running, Git Bash (Windows) or any POSIX shell, Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 20+.

```bash
# Terminal 1: disposable database, Redis, worker, backend, demo accounts and demo content
bash scripts/test-isolated.sh serve
#   prints: serve: demo accounts and password in .test-runs/<run>/demo-credentials.txt

# Terminal 2: Admin Portal
cd admin-portal && npm ci && npm run dev          # http://127.0.0.1:5173

# Terminal 3: your public site, connected to the backend
cd frontend && npm ci
echo "VITE_API=1" > .env.development.local        # git-ignored
npm run dev                                       # http://localhost:5174
```

Stop with `touch .test-runs/<run>/stop`. Use **`localhost`** for the public site and **`127.0.0.1`** for the portal: cookies are not port-scoped, so a different host name keeps staff and participant sessions apart.

Full instructions, ports and troubleshooting: [`docs/handover/RUNNING.md`](docs/handover/RUNNING.md). Demo accounts and script: [`docs/handover/DEMO.md`](docs/handover/DEMO.md).

## 4. What is complete and verified

- Backend feature slices 4.1 to 4.15 and the Admin Portal: see [`docs/phase-4/PHASE-4-CLOSURE-REPORT.md`](docs/phase-4/PHASE-4-CLOSURE-REPORT.md).
- Public site wired to the real backend for: sign-up (NMIMS and external, with email code), sign-in, sign-out, password reset and change, profile update, coin balance and history, the event catalogue, festival info, FAQ, sponsors data, the schedule built from event slots.
- The Admin Portal: every screen is connected to a real API route. An audit of about 208 call sites found no path or method mismatch.
- Account states (unverified, awaiting approval, rejected, staff) are handled on the public site.

## 5. What is NOT complete (be honest with users and the owner)

1. **Online registration on the public site is not built.** With `VITE_API=1` the Register page shows "Registration isn't open yet". Backend endpoints exist (`POST /api/registrations/validate`, `POST /api/registrations` with an `Idempotency-Key`, `/api/orders`) but there is **no payment gateway** and team checkout is switched off. See Team A tasks below.
2. **Payments are excluded.** No provider is chosen; the fake gateway is for automated tests only. Do not add one.
3. **Accommodation intake is closed** (`intake_mode = CLOSED`). The public page shows a "not open yet" card. The Admin Portal's cash-record and booking screens work on synthetic data only.
4. **Team registration is off** (`TEAM_CHECKOUT_ENABLED = False`).
5. Participant screens for top-ups, challenges, predictions, SideQuest, redemptions, notifications preferences and announcements have backend endpoints but **no public-site screens yet**.
6. 129 SRS requirements are still Partial or Pending in the traceability matrix (93 Partial, 36 Pending), most awaiting owner or external decisions. See [`docs/phase-4/PHASE-4-OWNER-FRIENDLY-129-REQUIREMENTS.md`](docs/phase-4/PHASE-4-OWNER-FRIENDLY-129-REQUIREMENTS.md).
7. Not ready for go-live. See [`docs/phase-4/PHASE-4-GO-LIVE-READINESS.md`](docs/phase-4/PHASE-4-GO-LIVE-READINESS.md).

## 6. Team A tasks, in suggested order

1. Build the registration flow on the real API: event picker, `POST /api/registrations/validate`, `POST /api/registrations` (send `Idempotency-Key`), show the returned order and registration states, and show "payment not available yet" while no provider exists.
2. Participant dashboard screens: my registrations (`GET /api/registrations`), invitations, announcements (`GET /api/announcements`), notification preferences.
3. Render sponsors (`/api/sponsors` is already loaded into `LIVE.sponsors` but not shown) and speakers (`/api/speakers`).
4. Teams and invitations UI, once the owner enables team checkout.
5. Top-ups, challenges, predictions, SideQuest, redemption screens against the endpoints in SRS section 15.4.
6. A test setup for `frontend/` (it has none) and a deployment rewrite for `/api` (see Known issues).
7. Replace the old edition's social links and email in `frontend/src/data/fest.js` once the owner supplies the current ones.

Contract details: [`docs/api/CONVENTIONS.md`](docs/api/CONVENTIONS.md) and [`docs/handover/API-AND-RBAC.md`](docs/handover/API-AND-RBAC.md).

## 7. Owner-approval tasks (not engineering)

- Payment provider choice and activation; enabling team checkout; opening accommodation intake.
- Production hosting, domain, cookie and CORS layout (OD-04), email provider (OD-02), media storage (OD-03).
- Issuing SRS v1.5 errata; accepting the 129 exceptions; retention and refund policy confirmations.
- Any production deployment or production database action.

## 8. What must stay disabled

| Control | Required state |
|---|---|
| `TEAM_CHECKOUT_ENABLED` (`backend/apps/registrations/features.py`) | `False` |
| Accommodation intake mode | `CLOSED` |
| `TF_PAYMENT_PROVIDER` | `none` (`fake` only inside the automated walk; refused in production) |
| `TF_PRIVACY_PURGE_ENABLED` | unset / `false` |
| Real participant data, real credentials | never in a demo or development stack |

## 9. Rules for contributing

- Synthetic data only. Never commit `.env`, passwords or real participant data.
- Do not weaken authentication, authorisation or privacy to make a demo work.
- Run the gates in [`docs/handover/RUNNING.md`](docs/handover/RUNNING.md#testing) before opening a pull request.
- Known problems and workarounds: [`docs/handover/KNOWN-ISSUES.md`](docs/handover/KNOWN-ISSUES.md).
