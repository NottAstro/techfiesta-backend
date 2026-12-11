# Running the site with the real backend

The site works in two modes:

- **No backend (default, what Vercel builds):** built-in events, FAQ and preview accounts stored in the browser.
- **Backend mode (`VITE_API=1`):** sign-up, sign-in, profile, coins, events, schedule dates, campuses and FAQ come
  from the Techfiesta backend (`techfiesta-backend`, Django). Avatars and saved events stay in the browser.

## Local setup

1. Start Docker Desktop.
2. In `techfiesta-backend/backend`: `uv sync` (first time only).
3. In `techfiesta-backend`: `bash scripts/test-isolated.sh serve`
   (a throwaway database with demo data and one demo account per role; the password is in
   `.test-runs/<run>/demo-credentials.txt`; sign-up email codes appear in `.test-runs/<run>/worker.log`).
4. In this folder, create `.env.development.local` containing `VITE_API=1`, then `npm run dev`
   (Vite forwards `/api` to `http://127.0.0.1:8000`).
5. Admin Portal: in `techfiesta-backend/admin-portal`, `npm run dev`, open http://127.0.0.1:5173.

## What maps to what

| Site | Backend |
|---|---|
| Sign up (NMIMS) | `POST /api/auth/signup/nmims` then the emailed code `POST /api/auth/otp/verify` |
| Sign up (other college, "Other" campus) | `POST /api/auth/signup/external` with the ID card, then the code; an Admin approves it |
| Sign in / out, session | `/api/auth/login`, `/api/auth/logout`, `GET /api/auth/me` |
| Forgot password | `/api/auth/password/reset/request`, `/verify`, `/complete` |
| Profile details, password | `PATCH /api/auth/profile`, `POST /api/auth/password/change` |
| Profile → Coins tab | `GET /api/coins/balance`, `GET /api/coins/history` |
| Events, event pages, schedule | `GET /api/events` (each event borrows a paradox artwork from the gallery) |
| Campuses, dates | `GET /api/fest` |
| FAQ and the help assistant | `GET /api/faq` |
| Register page | Shows "Registration isn't open yet" until an event has registration open (registration itself is not built in the backend yet) |
