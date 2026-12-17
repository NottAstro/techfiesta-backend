import { useState } from 'react'
import type { FormEvent } from 'react'
import { getAccommodationSettings, patchAccommodationSettings } from '../../api/accommodation'
import type { AccommodationSettings as Settings, BookingBlocker, IntakeMode, SettingsChanges } from '../../api/accommodation'
import { ApiError } from '../../api/errors'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { Toast } from '../../components/Toast'
import { useApiForm } from '../../hooks/useApiForm'
import { toIstIso } from '../permissions/Grants'
import { istLocal } from '../events/eventShared'
import { ConflictNotice } from '../settings/festivalShared'
import { AccommodationShell, errorMessage, LoadView, useAccommodationLoad } from './shared'
import { useDelayedToast } from '../../hooks/useDelayedToast'

// FR-ACM-10, 11 (and plan section 14, "Settings tab"). Every change carries the settings version and a reason.
// Validation here is a hint only: the server decides.

/** The launch-readiness list (ED-33, ED-C5, FR-ACM-10): every condition BOOKING needs, in the order shown. */
export const READINESS: ReadonlyArray<{ code: BookingBlocker; ready: string; missing: string }> = [
  { code: 'NO_GENDER_OPTIONS', ready: 'Gender options are set.', missing: 'Add at least one gender option: the values come from the hostel office.' },
  { code: 'PRIVACY_APPROVAL_UNSET', ready: 'The privacy approval reference is recorded.', missing: 'Record the institution’s privacy approval reference.' },
  { code: 'RETENTION_UNSET', ready: 'The welfare retention period is set.', missing: 'Set how many days welfare information is kept.' },
  { code: 'NIGHTS_UNSET', ready: 'The covered nights are set.', missing: 'Set the first and last covered night.' },
  { code: 'WINDOW_UNSET', ready: 'The application window is set.', missing: 'Set when applications open and close.' },
  { code: 'CAPACITY_UNSET', ready: 'Every offered gender has a capacity.', missing: 'Set the number of people for each gender on the Gender options page.' },
]

/** REQUESTS mode needs only the welfare gate (CADO-06): the privacy approval and the retention period. */
const REQUESTS_READINESS = READINESS.filter((r) => r.code === 'PRIVACY_APPROVAL_UNSET' || r.code === 'RETENTION_UNSET')

const INTAKE_OPTIONS: ReadonlyArray<{ value: IntakeMode; label: string }> = [
  { value: 'CLOSED', label: 'Closed: participants cannot apply' },
  { value: 'REQUESTS', label: 'Hostel requests: the free request flow' },
  { value: 'BOOKING', label: 'Booking: accommodation applications' },
]

const WHOLE = /^\d+$/
const INPUTS = ['intake_mode', 'privacy_approval_ref', 'welfare_retention_days', 'first_night', 'last_night', 'opens_at', 'closes_at', 'nmims_eligible', 'eligible_campus_ids', 'instructions', 'review_required', 'reason', 'version']

interface Draft {
  intake: IntakeMode
  privacy: string
  retention: string
  firstNight: string
  lastNight: string
  opensAt: string
  closesAt: string
  eligibility: 'external' | 'everyone'
  campuses: number[]
  review: boolean
  instructions: string
}

const draftOf = (s: Settings): Draft => ({
  intake: s.intake_mode,
  privacy: s.privacy_approval_ref,
  retention: s.welfare_retention_days === null ? '' : String(s.welfare_retention_days),
  firstNight: s.first_night ?? '',
  lastNight: s.last_night ?? '',
  opensAt: istLocal(s.opens_at),
  closesAt: istLocal(s.closes_at),
  eligibility: s.nmims_eligible ? 'everyone' : 'external',
  campuses: [...s.eligible_campus_ids].sort((a, b) => a - b),
  review: s.review_required,
  instructions: s.instructions,
})

export function AccommodationSettings() {
  return (
    <AccommodationShell title="Accommodation settings">
      <SettingsLoader />
    </AccommodationShell>
  )
}

function SettingsLoader() {
  const { load, reload } = useAccommodationLoad(getAccommodationSettings, [])
  return <LoadView load={load} reload={reload}>{(settings) => <SettingsForm initial={settings} />}</LoadView>
}

function SettingsForm({ initial }: { initial: Settings }) {
  const [base, setBase] = useState(initial)
  const [d, setD] = useState<Draft>(() => draftOf(initial))
  const [reason, setReason] = useState('')
  const [local, setLocal] = useState<Record<string, string>>({})
  const [conflict, setConflict] = useState<null | { reloaded: boolean; problem: string }>(null)
  const [toast, notify] = useDelayedToast()
  const form = useApiForm(INPUTS)
  const set = <K extends keyof Draft>(key: K, value: Draft[K]) => setD((s) => ({ ...s, [key]: value }))

  const missing = new Set<BookingBlocker>(base.booking_blockers)
  const requestsMissing = new Set<BookingBlocker>(base.requests_blockers ?? [])
  const bookingBlocked = d.intake === 'BOOKING' && base.intake_mode !== 'BOOKING' && missing.size > 0

  /** The keys that differ from what was loaded, in the API's vocabulary; `errors` collects hints. */
  function changes(errors: Record<string, string>): SettingsChanges {
    const c: SettingsChanges = {}
    if (d.intake !== base.intake_mode) {
      c.intake_mode = d.intake
    }
    if (d.privacy.trim() !== base.privacy_approval_ref) c.privacy_approval_ref = d.privacy.trim()
    if (d.retention.trim() === '') {
      if (base.welfare_retention_days !== null) c.welfare_retention_days = null
    } else if (d.retention.trim() !== String(base.welfare_retention_days ?? '')) {
      if (!WHOLE.test(d.retention.trim()) || Number(d.retention.trim()) < 180) errors.welfare_retention_days = 'Enter a whole number of days, at least 180.'
      else c.welfare_retention_days = Number(d.retention.trim())
    }
    if (d.firstNight !== (base.first_night ?? '')) c.first_night = d.firstNight === '' ? null : d.firstNight
    if (d.lastNight !== (base.last_night ?? '')) c.last_night = d.lastNight === '' ? null : d.lastNight
    if ((d.firstNight === '') !== (d.lastNight === '')) errors.first_night = 'Set both the first and the last night, or neither.'
    for (const [key, text, was] of [['opens_at', d.opensAt, base.opens_at], ['closes_at', d.closesAt, base.closes_at]] as const) {
      if (text === istLocal(was)) continue
      if (text === '') c[key] = null
      else {
        const iso = toIstIso(text)
        if (iso === null) errors[key] = 'Enter a valid date and time.'
        else c[key] = iso
      }
    }
    if ((d.eligibility === 'everyone') !== base.nmims_eligible) c.nmims_eligible = d.eligibility === 'everyone'
    if (d.campuses.join() !== draftOf(base).campuses.join()) c.eligible_campus_ids = d.campuses
    if (d.review !== base.review_required) c.review_required = d.review
    if (d.instructions !== base.instructions) c.instructions = d.instructions
    return c
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    const errors: Record<string, string> = {}
    const c = changes(errors)
    if (reason.trim() === '') errors.reason = 'A reason is required.'
    setLocal(errors)
    setConflict(null)
    if (Object.keys(errors).length > 0) {
      form.clearErrors()
      window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
      return
    }
    if (Object.keys(c).length === 0) {
      form.clearErrors()
      form.setFormError('Change at least one setting before saving.')
      return
    }
    let saved: Settings | null = null
    let stale = false
    let reloadProblem: string | null = null
    const ok = await form.run(async () => {
      try {
        saved = await patchAccommodationSettings({ version: base.version, reason: reason.trim(), ...c })
      } catch (error) {
        if (error instanceof ApiError && error.errors.version !== undefined) {
          stale = true
          // Keep the admin's edits; show the current values as the new baseline.
          try {
            setBase(await getAccommodationSettings())
          } catch (reloadError) {
            reloadProblem = errorMessage(reloadError).message
          }
        }
        throw error
      }
    })
    if (stale) setConflict({ reloaded: reloadProblem === null, problem: reloadProblem ?? '' })
    if (ok && saved !== null) {
      setBase(saved)
      setD(draftOf(saved))
      setReason('')
      notify('Accommodation settings saved.')
    }
  }

  const errorOf = (k: string) => local[k] ?? form.fieldErrors[k]
  return (
    <>
      <p>
        {base.places_held} {base.places_held === 1 ? 'place is' : 'places are'} held right now.
      </p>
      <section aria-labelledby="acm-readiness-title">
        <h2 id="acm-readiness-title">Launch readiness for booking</h2>
        <ul id="acm-readiness">
          {READINESS.map((item) => (
            <li key={item.code}>
              {missing.has(item.code) ? `Not ready: ${item.missing}` : `Ready: ${item.ready}`}
            </li>
          ))}
        </ul>
      </section>
      <section aria-labelledby="acm-requests-readiness-title">
        <h2 id="acm-requests-readiness-title">Launch readiness for hostel requests</h2>
        <ul>
          {REQUESTS_READINESS.map((item) => (
            <li key={item.code}>{requestsMissing.has(item.code) ? `Not ready: ${item.missing}` : `Ready: ${item.ready}`}</li>
          ))}
        </ul>
      </section>
      <form ref={form.formRef} onSubmit={onSubmit} noValidate>
        {conflict?.reloaded && <ConflictNotice keys={[]} />}
        {conflict !== null && !conflict.reloaded && (
          <p role="alert" className="form-error">
            Changed by someone else. Your edits are kept, but the current values could not be loaded: {conflict.problem} Reload the page before saving again.
          </p>
        )}
        <fieldset>
          <legend>Intake</legend>
          <SelectField
            id="acm-intake"
            label="Participant intake"
            value={d.intake}
            onChange={(v) => set('intake', v as IntakeMode)}
            error={errorOf('intake_mode')}
            options={INTAKE_OPTIONS}
          />
          {bookingBlocked && <p className="hint">Booking cannot open until every item in the launch readiness list is ready. The server checks this when you save.</p>}
          <p className="hint">Changing the intake needs a reason and is recorded in the audit log. Only the chosen intake is offered to participants.</p>
          <Field id="acm-opens-at" label="Applications open at" type="datetime-local" value={d.opensAt} onChange={(v) => set('opensAt', v)} error={errorOf('opens_at')} hint="Indian Standard Time (UTC+05:30). Leave empty for no start time." />
          <Field id="acm-closes-at" label="Applications close at" type="datetime-local" value={d.closesAt} onChange={(v) => set('closesAt', v)} error={errorOf('closes_at')} hint="Indian Standard Time (UTC+05:30). Leave empty for no end time." />
        </fieldset>
        <fieldset>
          <legend>Stay</legend>
          <p className="hint">The portal takes no accommodation payment and computes no amount. External participants pay the warden in cash, and the warden decides the fee.</p>
          <Field id="acm-first-night" label="First covered night" type="date" value={d.firstNight} onChange={(v) => set('firstNight', v)} error={errorOf('first_night')} />
          <Field id="acm-last-night" label="Last covered night" type="date" value={d.lastNight} onChange={(v) => set('lastNight', v)} error={errorOf('last_night')} hint="At most 31 nights, set against the festival dates." />
        </fieldset>
        <fieldset>
          <legend>Welfare information</legend>
          <Field id="acm-privacy" label="Privacy approval reference" value={d.privacy} onChange={(v) => set('privacy', v)} error={errorOf('privacy_approval_ref')} autoComplete="off" hint="The institution's approval for collecting medical, accessibility and emergency contact details, for example a memo number. Booking cannot open without it." />
          <Field id="acm-retention" label="Welfare retention (days)" value={d.retention} onChange={(v) => set('retention', v)} error={errorOf('welfare_retention_days')} autoComplete="off" inputMode="numeric" hint="Days after the last covered night before welfare information is deleted. At least 180." />
        </fieldset>
        <fieldset>
          <legend>Who may apply and how</legend>
          <SelectField
            id="acm-eligibility"
            label="Eligibility"
            value={d.eligibility}
            onChange={(v) => set('eligibility', v as Draft['eligibility'])}
            error={errorOf('nmims_eligible')}
            options={[
              { value: 'external', label: 'External participants only' },
              { value: 'everyone', label: 'External participants and students of the chosen campuses' },
            ]}
          />
          <fieldset aria-describedby="acm-campuses-hint">
            <legend>Eligible university campuses</legend>
            {base.campuses.length === 0 && <p>No campus is set up.</p>}
            {base.campuses.map((campus) => (
              <div className="field" key={campus.id}>
                <label htmlFor={`acm-campus-${campus.id}`}>
                  <input
                    id={`acm-campus-${campus.id}`}
                    type="checkbox"
                    checked={d.campuses.includes(campus.id)}
                    onChange={(e) => set('campuses', (e.target.checked ? [...d.campuses, campus.id] : d.campuses.filter((id) => id !== campus.id)).sort((a, b) => a - b))}
                  />{' '}
                  {campus.name}
                  {campus.is_active ? '' : ' (not in use)'}
                </label>
              </div>
            ))}
            <p id="acm-campuses-hint" className="hint">
              Students of these campuses may apply and stay free. Choose the other campuses, not the host campus.
            </p>
            {errorOf('eligible_campus_ids') && <p className="field-error">{errorOf('eligible_campus_ids')}</p>}
          </fieldset>
          <div className="field">
            <label htmlFor="acm-review">
              <input id="acm-review" type="checkbox" checked={d.review} onChange={(e) => set('review', e.target.checked)} /> Admin review required before an application is confirmed
            </label>
            <p className="hint">Off: an application is confirmed as soon as it is sent.</p>
          </div>
          <Field id="acm-instructions" label="Form instructions" multiline rows={5} value={d.instructions} onChange={(v) => set('instructions', v)} error={errorOf('instructions')} hint="Shown to participants on the application form. Up to 4000 characters." />
        </fieldset>
        <ReasonField id="acm-reason" value={reason} onChange={setReason} error={errorOf('reason')} lead="Required. It is recorded in the audit log." />
        <FormError message={form.formError ?? (conflict !== null ? null : (form.fieldErrors.version ?? null))} />
        <RetryAfter message={form.retry.message} wait={form.retry.wait} />
        <p>
          <button type="submit" disabled={form.disabled}>
            Save settings
          </button>
        </p>
      </form>
      <Toast message={toast} />
    </>
  )
}
