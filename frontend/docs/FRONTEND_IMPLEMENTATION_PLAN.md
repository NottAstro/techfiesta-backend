# Techfiesta '26 — Frontend Implementation Plan

**Purpose:** hand-over of what the frontend currently implements, so the backend and the SRS can be aligned to it.
**Version:** 1.0 · **Date:** 4 Dec 2026 · **Prepared by:** Jay Naik (frontend)
**Repository:** https://github.com/Jay-Naik2526/techfiesta-ui (branch `main`)

> **Reading guide.** Sections 1–8 describe what **exists today** and are taken from the code. Section 9 is a list of **gaps the backend has to fill**, and Section 10 is a **proposed** API contract. The proposal is a suggestion to react to, not something the frontend already calls: **the frontend currently makes zero network requests.**

---

## 1. Product summary

| | |
|---|---|
| Product | Public website for **Techfiesta '26**, the inter-NMIMS technical festival (formerly *Ambiora*) |
| Theme | **Paradox** — every event is presented as a named paradox |
| Host / venue | NMIMS Shirpur Campus, Shirpur, Maharashtra |
| Audience | Students from all NMIMS campuses, plus sponsors and partner clubs |
| Contact email | ambiora2026@gmail.com |
| Status | Pre-registration. **Event dates are not announced** (shown as "TBA"); timings are carried over from the last edition and flagged "provisional" |
| Format | Single-page application, entirely client-side, with a persistent 3D (WebGL) background |

**Primary user goals the site supports:** discover the events → check timings → register (with a team) → ask questions → (sponsors) get in touch.

---

## 2. Technology and architecture

| Layer | Choice |
|---|---|
| Build / dev server | Vite 5 |
| UI | React 18, React Router 6 (client-side routing) |
| 3D | three.js 0.169 — **one persistent canvas** for the whole site (`src/world/`) |
| Animation / scroll | GSAP 3 (+ ScrollTrigger), Lenis smooth scroll |
| Styling | Plain CSS files in `src/styles/` (no CSS framework) |
| Fonts | Google Fonts: Instrument Serif, Familjen Grotesk (the only third-party request) |
| Hosting | Static files. `vercel.json` rewrites every path to `index.html` so deep links work |
| Environment variables | None |
| API calls | **None** |

**How it fits together**

- `src/App.jsx` — router and shell (loader, nav, menu, tab bar, assistant, footer).
- `src/data/` — all editable content (events, festival info, FAQ). See Section 5.
- `src/pages/` — one file per route.
- `src/world/` — the 3D scene. It is decorative and independent of the data layer, except that it reads `EVENTS` to hang one painting per event.
- Page changes use an animated transition, with scroll position restored on Back.

---

## 3. Sitemap and routes

| Route | Page | What it does | Data source today | Backend relevance |
|---|---|---|---|---|
| `/` | Home | Scrolling 3D journey: intro → events in a pinned panel → headline stats → "plan your visit" → countdown | `events.js`, `fest.js` | Reads events; countdown reads festival start date |
| `/events` | Events | Grid of all events; filter by category and day; text search | `events.js` | Event list, filters are client-side |
| `/events/:slug` | Event detail | Description, "about the paradox", schedule slot(s), team size, eligibility, organiser, previous/next, **Add to calendar (.ics)** | `events.js` | Event detail by slug |
| `/schedule` | Schedule | Day 1 / 2 / 3 tabs; timeline or list view; 10:00–18:00 axis | `events.js` | Slots per event |
| `/register` | Registration | 4-step form (Section 6.1) | Local only | **Main backend integration** |
| `/about` | About | Story of the rename, organising clubs, team note | Hard-coded in page | Static content |
| `/sponsors` | Sponsors & partners | Three partnership tiers, logo wall (8 empty slots), "ask for the deck" | Hard-coded in page | Optional: sponsor list, enquiry form |
| `/contact` | Contact & FAQ | FAQ accordion, email, socials, address, "start an email" form | `faq.js`, `fest.js` | Optional: enquiry endpoint |
| `*` | Not found | 404 page | — | — |

**Global UI (every page):** top nav (Exhibits, Schedule, About, Contact, Register), full-screen menu with all 7 pages, mobile bottom tab bar (Home, Exhibits, Schedule, Register, Help), sound toggle, theme switch, and the "Have a question?" assistant (Section 6.3).

Deep links used by the frontend and worth preserving in the backend/URL scheme:
`/events/<slug>` · `/events?day=<1|2|3>` (filter) ·  · `/register?event=<slug>` (pre-selects an event) · .

---

## 4. Events (current content)

The frontend holds **11 exhibits**. Event numbers (`Nº 01–11`) are assigned by array order in code, not stored.

| Nº | Slug | Title | Category | Organiser | Day · time | Team size | Eligibility |
|---|---|---|---|---|---|---|---|
| 01 | `treasure-hunt` | Treasure Hunt | Competition | Techfiesta | D1 11:00–13:00 | not set | — |
| 02 | `pitch-your-own-app` | Pitch Your Own App | Competition | ADC Club | D1 13:30–17:00 | not set | — |
| 03 | `cinetech` | CineTech | Competition | Raw Vision Media | D1 13:30 onwards | not set | — |
| 04 | `deep-fake-hisence` | Deep Fake Hisence | Competition | Coding Club | D1 14:00–17:00 | not set | — |
| 05 | `tower-of-stability` | Tower of Stability | Competition | Atrangi Club | D1 14:00–16:00 | not set | — |
| 06 | `code-vyuh-26` | Code Vyuh 26 (24-hour hackathon) | Hackathon | GDG on Campus | D2 10:00 onwards (24 h) | not set | — |
| 07 | `tech-arena` | Tech Arena | Gaming | Techfiesta | D2 10:00–17:00 | 1–5 | — |
| 08 | `code-relay` | Code Relay | Competition | Coding Club | D2 14:00–17:00 | not set | — |
| 09 | `drone-o-mania` | Drone-O-Mania | Competition | UAS NMIMS Club | D2 16:00 onwards | not set | — |
| 10 | `robotics` | Robotics Workshop & Robo Competition | Workshop | Avinya Club | D2 10:00–17:00 (workshop) and D3 10:00 onwards (competition) | not set | — |
| 11 | `aspire-quest` | Aspire Quest | Competition | Techfiesta | D3 10:00–12:00 | not set | **Third-year students only** |

**Tech Arena** contains five separately-capped tournaments:

| Game | Format | Cap |
|---|---|---|
| Valorant | Team of 5 | 15 teams |
| BGMI | Squad of 4 | 20 teams |
| F1 | Solo | none stated |
| FIFA — Singles | 1v1 | 32 players |
| FIFA — Doubles | Team of 2 | 20 teams |

**Categories:** Competition, Hackathon, Gaming, Workshop.
**Seven organising clubs:** ADC Club, Raw Vision Media, Coding Club, Atrangi Club, GDG on Campus, UAS NMIMS Club, Avinya Club.

Each event record also carries presentation fields (`pdx` — the paradox name, `koan` — one-line hook, `desc`, `about`, `art` — which illustration to draw). These are editorial, but they are part of the event payload the pages render.

**Note for the SRS — two different counts:** the site shows **11 exhibits** (listing pages) but the home page headline says **"15 events"**. The 15 appears to count Tech Arena's five tournaments individually (10 other events + 5 games). Both numbers are hard-coded; the SRS should define what an "event" is for registration and capacity purposes.

---

## 5. Data the frontend uses

All content is in three files plus two pages. This is the list of what a backend/CMS would replace.

| Content | Location | Shape |
|---|---|---|
| Events | `src/data/events.js` | see below |
| Festival info | `src/data/fest.js` | see below |
| FAQ (10 Q&As) | `src/data/faq.js` | `{ q, a, k }` — `k` = search keywords |
| Sponsor tiers (3) + 8 logo slots | `src/pages/Sponsors.jsx` | hard-coded |
| About text, organising clubs | `src/pages/About.jsx` | hard-coded |
| Illustrations per event | `src/data/art.js` | generated SVG, keyed by `art` |

**Event object**

```
slug         string, unique, used in URLs
title        string          short?       string (used in tight spaces)
pdx          string          (paradox name)        koan  string
category     "Competition" | "Hackathon" | "Gaming" | "Workshop"
by           string (organising club)
art          string (illustration key)
slots        [{ day: 1|2|3, start: "HH:MM", end: "HH:MM" | null, note?: string, label?: string }]
team         [min, max] | null            (null = not announced)
eligibility? string
games?       [{ name, note, cap: string | null }]     (Tech Arena only)
desc         string          about  string
```
`end: null` means "onwards" (open-ended). A single event can have several slots (Robotics has two).

**Festival object (`FEST`)**

```
name, edition, theme, formerly, tagline, host, city, email
start        ISO datetime | null   → null = dates not announced; the countdown turns itself on when set
dates        { 1, 2, 3 }  day labels, null = "Date TBA"
provisional  boolean       → shows "provisional" on the schedule
socials      [{ label, href }]  (Instagram, LinkedIn, X)
campuses     ["Mumbai","Navi Mumbai","Shirpur","Indore","Bengaluru","Hyderabad","Chandigarh","Other"]
```

---

## 6. Features and flows

### 6.1 Registration (`/register`) — front-end complete, **submits nothing**

Four steps with a progress bar; every step validates before "Next". Browser-side only.

**Step 1 — Events**
- Choose one or more events (checkboxes). `?event=<slug>` pre-selects one.
- If **Tech Arena** is chosen, at least one of its five games must be chosen.
- *Rule:* at least one event is required.

**Step 2 — You (the person registering)**

| Field | Required | Rule enforced today |
|---|---|---|
| Full name | yes | at least 2 characters |
| Email | yes | simple pattern `x@y.zz` |
| Mobile | yes | Indian mobile: last 10 digits must start with 6–9 |
| NMIMS campus | yes | one of the 8 campuses in `FEST.campuses` |
| Programme | no | free text (e.g. "B.Tech CSE") |
| Year | yes | 1st, 2nd, 3rd, 4th, 5th year, or Postgraduate |

- *Rule:* if **Aspire Quest** is selected, year must be **3rd year**.

**Step 3 — Team**
- Only the **team leader registers** for everyone.
- Optional team name; becomes **required** as soon as a teammate is added.
- Teammates: name required, email optional.
- Max teammates = (largest team size among the selected events) − 1. Events with no team size set count as **4**. This is a front-end heuristic; the real per-event limits must come from the backend.

**Step 4 — Review** and submit.

**What "submit" does today:** nothing is sent. The page generates a pass ID in the browser (format `TF26-` + 4 random characters) and shows a pass with name, campus, year, events and team. A visible line says it is a preview build.

**What is stored in the browser:** the in-progress form is saved to `localStorage` under `tf-register-draft` (including name, email, phone and teammates) and removed after the pass is shown. The SRS should treat this as personal data handled on the device.

**Not implemented (backend needed):** duplicate-registration check, clash detection between events, capacity limits (e.g. Tech Arena caps), fees/payment, confirmation email/SMS, server-issued pass ID, edit/cancel, verification of NMIMS membership or year.

### 6.2 Browsing and schedule
- **Exhibits:** filter by category (All + 4) and by day (All / 1 / 2 / 3), free-text search, grid or index view. All filtering is in the browser over the full event list.
- **Schedule:** per-day timeline on a fixed 10:00–18:00 axis (open-ended events run to the end of the axis) or a list view. Shows "provisional" while `FEST.provisional` is true.
- **Add to calendar:** generates an `.ics` file in the browser per event; disabled while day dates are not set.

### 6.3 "Have a question?" assistant
A floating chat panel that answers from the FAQ using **keyword matching** — it is not an AI or a server feature. If nothing matches it points to the contact email. On phones the Help tab links to the Contact page instead.

### 6.4 Contact and sponsors
- Contact form (name, topic: General / Events / Registration / Sponsorship / Volunteering, message) **opens the visitor's own email app** with a pre-filled message. Nothing is posted anywhere.
- Sponsor page's "Ask for the deck" and "Talk to us" are `mailto:` links. Tier names and benefits are a placeholder structure for the team to finalise; **no real sponsor is listed**.

### 6.5 Experience layer (for context)
Not data-dependent, but it constrains hosting and testing:
- **One visual world:** the home page runs a 3D scene (the Penrose stair, then a walk through the events as paintings). It loads only on the home page and sleeps on every other page, which use a plain backdrop.
- **Silent:** the site has no sound and no entry screen. A short progress bar shows on the first visit to the home page, then it opens by itself.
- Events open on their own page (`/events/<slug>`) in a new tab, straight to content.
- Respects the browser's *reduced motion* setting; a plain fallback is used if WebGL is unavailable.

---

## 7. Non-functional characteristics (as built)

| Area | Current state |
|---|---|
| Responsive | Desktop and phone layouts (breakpoint 900 px); phone gets a bottom tab bar. Checked in a 375×812 view; **not tested on physical phones** |
| Performance | Heavy: WebGL scene plus a ray-traced black-hole theme. Phones render at lower resolution and effects; the renderer also lowers its resolution automatically if frames run long. Needs a decent GPU for the best experience |
| Accessibility | Semantic headings, labelled form fields with error messages, keyboard navigation in the events panel (↑ ↓), reduced-motion support, focus-visible styles. **No formal accessibility audit has been done** |
| Browser support | Modern evergreen browsers with WebGL 2. Not tested on older browsers |
| SEO / sharing | Client-rendered SPA: one static `<title>` and description, no per-page titles, no social-preview images, no server rendering. Event pages are not individually indexable today |
| Internationalisation | English only; Indian date/phone conventions |
| Privacy | No analytics, cookies or trackers. The only browser storage key is `tf-register-draft` (the in-progress registration form) |
| Security | No authentication, no secrets, no backend calls in the client |
| Third-party requests | Google Fonts only |

---

## 8. Build, run and deploy

```
npm install
npm run dev        # development server on :5173
npm run build      # outputs dist/ (static files, ~1 MB JavaScript, ~300 KB gzipped)
npm run preview    # serve the production build locally
```
Deploy `dist/` to any static host; the host must serve `index.html` for unknown paths (Vercel config included). There are no environment variables today. A temporary public preview link exists for review.

---

## 9. What the backend must provide (gaps)

Ordered by importance. **Needed to launch registration:**

1. **Registration submission** — accept the registration payload (Section 10), validate it, store it, return a server-issued registration/pass ID.
2. **Business rules on the server** — the same validations the form does (year for Aspire Quest, Tech Arena game selection, team size limits per event), plus the ones the form cannot do: duplicates, clashes between selected events, capacity caps.
3. **Event data source** — either keep the content files as the source of truth (rebuild to publish changes) or expose events/festival info through an API so organisers can edit without a deploy. The frontend change is small either way (Section 10).
4. **Confirmation** — email (and optionally SMS) after registration.
5. **Festival dates** — set `start` and `dates` once announced; the countdown, schedule labels and calendar export switch on automatically.

**Likely needed soon after:**

6. Payment, if fees apply (FAQ currently says "fees, if any, are announced with registration").
7. Admin/organiser tools: view/export registrations per event, edit events, close registration.
8. Enquiry endpoint to replace the `mailto:` contact and sponsor forms.
9. Sponsor/partner list feeding the logo wall.
10. Registration look-up/edit/cancel by the participant.

**Open questions for the SRS** (the frontend assumes an answer to each; they are not decided):

- What counts as an "event" for registration and capacity — the 11 exhibits, or 15 including each Tech Arena tournament?
- Team size limits for the nine events that currently have none set; does a teammate need their own account/registration or just a name?
- Is registration per event (separate capacity and confirmation) or one registration covering several events (as the form is today)?
- Are clashes between events blocked, warned, or ignored?
- Who is eligible and how is it verified — NMIMS email domain, ID upload, or trust?
- Is a college ID/SAP ID collected? (The form does not ask for one.)
- Fees, refunds, and accepted payment methods.
- Data retention and consent wording for the personal data collected.

---

## 10. Proposed API contract (suggestion — not implemented)

Base path `/api`. JSON. This mirrors the shapes the frontend already uses so integration is a small change.

**`GET /api/fest`** → the Festival object from Section 5 (dates may be null).

**`GET /api/events`** → array of Event objects (Section 5). *Optional:* `GET /api/events/:slug`.
Add server-owned fields if the SRS needs them: `capacity`, `registrationOpen`, `fee`.

**`POST /api/registrations`**

```json
{
  "events": ["tech-arena", "code-relay"],
  "games": ["Valorant"],
  "name": "string",
  "email": "string",
  "phone": "9876543210",
  "campus": "Shirpur",
  "program": "B.Tech CSE",
  "year": "3rd year",
  "team": "The Tortoises",
  "members": [{ "name": "string", "email": "string (optional)" }]
}
```

Success `201`:
```json
{ "id": "TF26-XXXX", "status": "confirmed" }
```

Errors `400/409/422` should return per-field messages the form can show, using the same keys as the payload (`events`, `games`, `name`, `email`, `phone`, `campus`, `year`, `team`, `members[i].name`) plus a general `message`. Distinguish at least: validation failure, duplicate registration, event full, events clash, registration closed.

**`POST /api/contact`** *(optional)* → `{ name, topic, message, email? }`. Note the current form has **no email field** (it relies on the visitor's mail app); the SRS should add one if this becomes a real endpoint.

**Frontend work once the API exists** (small): replace the three data imports with fetches (loading and error states are not built today); replace the local pass generation in `Register.jsx` with the `POST` and show server errors; keep the form's own validation as a first line of defence.

---

## 11. Known limitations

- Registration, contact and sponsor forms **do not send data**.
- Content (events, dates, FAQ, sponsor tiers, about text) is hard-coded; changing it needs a rebuild and deploy.
- Headline numbers on the home page (3 days, 15 events, 7 clubs, 24 hours) are hard-coded and not computed from the data.
- Event dates are unannounced; timings are provisional.
- No per-page SEO or social-share previews.
- Performance and appearance were checked on a desktop browser and a phone-sized window, **not on physical phones** or older devices.
- No automated tests. No formal accessibility audit.
- The site depends on WebGL for its 3D background; without it a plain fallback appears.
