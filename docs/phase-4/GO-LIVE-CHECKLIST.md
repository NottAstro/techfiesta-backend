# Go-live checklist (Phase 4)

Written 18 December 2026; checked against the code at `3c53d95`. Nothing here has been done in any deployment. Nothing here authorises a deploy, live payments, team checkout, real accommodation intake or a purge. Decisions: `docs/AI_DECISION_REGISTER.md`.

## 1. Challenges

- [ ] An Admin sets `challenges_live_since` (Settings screen). It cannot be set in the past (5 minutes of tolerance). While it is unset **no challenge is assigned at all**, and an approval made before the marker never earns one.

## 2. Accommodation (intake stays CLOSED until all of this is done and the owner authorises opening)

- [ ] An Admin sets the number of places for **boys** and for **girls**. A gender with no limit accepts nobody, and BOOKING cannot open while an offered option has no limit.
- [ ] An Admin chooses the eligible campuses and switches NMIMS eligibility on. With none chosen, no NMIMS student is eligible; external participants are.
- [ ] Set the other BOOKING blockers: privacy approval reference (not yet supplied), welfare retention days, covered nights, application window.
- [ ] Switch staff review on (`review_required`), off by default. The handover records "F4: staff review on"; confirm that this is what F4 meant.
- [ ] **Warden telephone number: there is no field for it.** No setting, page or email holds one, and the approved emergency procedure wording ("call the warden, then the student's emergency contact. For an ambulance, call 108.") is not in the application. Hand both to applicants and staff outside the portal, or have the field built first.
- [ ] Agree who downloads the warden export and the emergency sheet; downloaded copies are deleted by hand (the portal cannot).
- [ ] The older `REQUESTS` intake mode is not counted against the gender limits and is not in the emergency sheet. Use `BOOKING`.

## 3. Retention and purge

- [ ] Set `personal_data_retention_days` (platform settings) to **180 or more**.
- [ ] Set `welfare_retention_days` (accommodation settings) to **180 or more**.
- [ ] The application refuses a new value under 180 for either. There is no database check, so confirm that no value already stored is under 180.
- [ ] Arrange the 180-day log period at the hosting level; the application deletes no logs by age.
- [ ] Production purge stays **off** (`TF_PRIVACY_PURGE_ENABLED` unset, the default) until the owner approves it.
- [ ] When a purge is approved: after the run is created (the export), a **second active Admin**, not the one who starts it, records the institutional purge approval for that run. The other gates also apply (festival ended, reconciliation closed, retention passed, no hold, welfare retention passed, the SD-92 no-hold statement). See `4.15b-SLICE-RECORD.md`.

## 4. Email templates

- [ ] Review any Admin-edited **accommodation confirmed** and **accommodation application received** templates. `{{ amount }}` is no longer a placeholder there: a saved version that uses it fails validation, the built-in text is sent instead and a warning is logged. Edit and save it again.
- [ ] A saved version of those templates, or of **registration confirmed**, that is still valid is sent as saved, so it lacks the bring-your-ID message unless the Admin adds it.
- [ ] Registration payment and top-up templates keep their amount placeholders; no change needed.

## 5. Team A's site

- [ ] Remove the accommodation payment step, the quote call (`/api/accommodation/quote` no longer exists) and every price.
- [ ] Stop sending `expected_total_paise` (now refused as an unknown field).
- [ ] Follow the rest of `4.13d-FREE-ACCOMMODATION-RECORD.md` section 6 (notice version 3, terms, entry notice, fee notice, per-gender "full").

## 6. Stays off

- [ ] Live payments: `TF_PAYMENT_PROVIDER` unset (`none` by default; `fake` is refused in production). No gateway is chosen.
- [ ] Team checkout: `TEAM_CHECKOUT_ENABLED = False` (a code constant in `registrations/features.py`). Do not change it.
- [ ] Production purge: off (section 3).
- [ ] Top-up stock guard: off while no margin is set. Setting one is a business choice.
