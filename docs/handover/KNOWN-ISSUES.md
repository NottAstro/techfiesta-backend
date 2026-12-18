# Known issues and limitations

Severity: P0 blocks a demonstration, P1 misleads users or breaks a core journey, P2 degraded, P3 polish. **No P0 or P1 is open at hand-over** (the ones found by the integration audit are fixed; see the completion report).

| # | Sev | Area | Issue | Workaround / owner |
|---|---|---|---|---|
| 1 | P2 | Public site | No online registration (Register shows "not open yet" with `VITE_API=1`) | Team A task 1 |
| 2 | P2 | Public site | No screens for top-ups, challenges, predictions, SideQuest, redemptions, announcements, notification preferences, speakers; sponsors are loaded but not rendered | Team A tasks 2, 3, 5 |
| 3 | P2 | Hosting | `frontend/vercel.json` has no `/api` rewrite; a `VITE_API=1` build there receives HTML for `/api/*` | Put the site and API behind one origin, or ship the no-API build; needs OD-04 |
| 4 | P2 | Hosting | No CORS or `CSRF_TRUSTED_ORIGINS`: the API works only same-origin (Vite proxy or reverse proxy) | by design until OD-04 is decided |
| 5 | P2 | Dev | The site and portal share cookie names; opening both on the same host name makes them overwrite each other's session | use `localhost` for the site, `127.0.0.1` for the portal |
| 6 | P2 | Demo data | Only the placeholder campus list from the demo stack exists, so the real campus names are not offered at sign-up | owner supplies the campus list (OD-14) |
| 7 | P3 | Public site | Footer social links and contact email still belong to the previous edition | owner supplies current values |
| 8 | P3 | Public site | No automated tests in `frontend/` | Team A task 6 |
| 9 | P3 | Dev | Celery cannot run natively on Windows; the worker is a Linux container | `docker compose --profile workers up -d worker` |
| 10 | P3 | Dev | Windows can reserve test-lane ports (lanes 3 to 6) | use lanes 0 to 2 |
| 11 | info | Product | 129 SRS requirements remain Partial or Pending, 7 SRS corrections are team-proposed and not issued, payment gateway, team checkout and accommodation intake are intentionally off | see the Phase 4 closure documents |
| 12 | info | Security | The cash-record module and challenge fee and reward logic have not had an independent security review | recommended before go-live |

Security review of Phase 4: [`docs/phase-4/PHASE-4-SECURITY-REVIEW.md`](../phase-4/PHASE-4-SECURITY-REVIEW.md). Go-live blockers: [`docs/phase-4/PHASE-4-GO-LIVE-READINESS.md`](../phase-4/PHASE-4-GO-LIVE-READINESS.md).
