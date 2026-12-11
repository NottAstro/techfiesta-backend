import { useState } from 'react'
import type { FormEvent } from 'react'
import { getAccommodationSettings, patchAccommodationSettings } from '../../api/accommodation'
import type { AccommodationSettings as Settings, OpenBlocker, SettingsChanges } from '../../api/accommodation'
import { ApiError } from '../../api/errors'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { Toast } from '../../components/Toast'
import { useApiForm } from '../../hooks/useApiForm'
import { toIstIso } from '../permissions/Grants'
import { istLocal, rupees, toPaise } from '../events/eventShared'
import { ConflictNotice } from '../settings/festivalShared'
import { AccommodationShell, LoadView, useAccommodationLoad, useDelayedToast } from './shared'

// FR-ACM-10, 11 (and plan section 14, "Settings tab"). Every change carries the settings version and a reason.
// Validation here is a hint only: the server decides.

export const BLOCKER_TEXT: Record<OpenBlocker, string> = {
  NO_GENDER_OPTIONS: 'Add at least one gender option: the values come from the hostel office.',
  CHARGE_UNSET: 'Set the charge per person.',
  NIGHTS_UNSET: 'Set the first and last night.',
}

const WHOLE = /^\d+$/
const INPUTS = ['open', 'charge_per_person_paise', 'first_night', 'last_night', 'opens_at', 'closes_at', 'capacity', 'nmims_eligible', 'instructions', 'review_required', 'reason', 'version']

interface Draft {
  open: boolean
  charge: string
  firstNight: string
  lastNight: string
  opensAt: string
  closesAt: string
  capacity: string
  eligibility: 'external' | 'everyone'
  review: boolean
  instructions: string
}

const draftOf = (s: Settings): Draft => ({
  open: s.open,
  charge: s.charge_per_person_paise === null ? '' : rupees(s.charge_per_person_paise),
  firstNight: s.first_night ?? '',
  lastNight: s.last_night ?? '',
  opensAt: istLocal(s.opens_at),
  closesAt: istLocal(s.closes_at),
  capacity: s.capacity === null ? '' : String(s.capacity),
  eligibility: s.nmims_eligible ? 'everyone' : 'external',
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
  const [conflict, setConflict] = useState(false)
  const [toast, notify] = useDelayedToast()
  const form = useApiForm(INPUTS)
  const set = <K extends keyof Draft>(key: K, value: Draft[K]) => setD((s) => ({ ...s, [key]: value }))

  const turningOn = d.open && !base.open
  const blocked = base.open_blockers.length > 0 && !base.open

  /** The keys that differ from what was loaded, in the API's vocabulary; `errors` collects hints. */
  function changes(errors: Record<string, string>): SettingsChanges {
    const c: SettingsChanges = {}
    if (d.open !== base.open) c.open = d.open
    if (d.charge.trim() === '') {
      if (base.charge_per_person_paise !== null) errors.charge_per_person_paise = 'Enter the charge per person in whole rupees.'
    } else {
      const paise = toPaise(d.charge)
      if (paise === null || paise % 100 !== 0 || paise < 100) errors.charge_per_person_paise = 'Enter a whole number of rupees, at least 1.'
      else if (paise !== base.charge_per_person_paise) c.charge_per_person_paise = paise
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
    if (d.capacity.trim() === '') {
      if (base.capacity !== null) c.capacity = null
    } else if (!WHOLE.test(d.capacity.trim())) errors.capacity = 'Enter a whole number of places, or leave empty for no limit.'
    else if (Number(d.capacity.trim()) !== base.capacity) c.capacity = Number(d.capacity.trim())
    if ((d.eligibility === 'everyone') !== base.nmims_eligible) c.nmims_eligible = d.eligibility === 'everyone'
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
    setConflict(false)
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
    const ok = await form.run(async () => {
      try {
        saved = await patchAccommodationSettings({ version: base.version, reason: reason.trim(), ...c })
      } catch (error) {
        if (error instanceof ApiError && error.errors.version !== undefined) {
          stale = true
          // Keep the admin's edits; show the current values as the new baseline.
          setBase(await getAccommodationSettings())
        }
        throw error
      }
    })
    if (stale) setConflict(true)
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
      <form ref={form.formRef} onSubmit={onSubmit} noValidate>
        {conflict && <ConflictNotice keys={[]} />}
        <fieldset>
          <legend>Opening</legend>
          <div className="field">
            <label htmlFor="acm-open">
              <input
                id="acm-open"
                type="checkbox"
                checked={d.open}
                disabled={blocked && !d.open}
                aria-invalid={errorOf('open') ? true : undefined}
                aria-describedby={[errorOf('open') ? 'acm-open-error' : '', blocked ? 'acm-open-hint' : ''].filter(Boolean).join(' ') || undefined}
                onChange={(e) => set('open', e.target.checked)}
              />{' '}
              Applications are open
            </label>
            {blocked && (
              <ul id="acm-open-hint" className="hint">
                {base.open_blockers.map((b) => (
                  <li key={b}>{BLOCKER_TEXT[b] ?? b}</li>
                ))}
              </ul>
            )}
            {turningOn && <p className="hint">Opening makes the application form available to participants.</p>}
            {errorOf('open') && (
              <p id="acm-open-error" className="field-error">
                {errorOf('open')}
              </p>
            )}
          </div>
          <Field id="acm-opens-at" label="Applications open at" type="datetime-local" value={d.opensAt} onChange={(v) => set('opensAt', v)} error={errorOf('opens_at')} hint="Indian Standard Time (UTC+05:30). Leave empty for no start time." />
          <Field id="acm-closes-at" label="Applications close at" type="datetime-local" value={d.closesAt} onChange={(v) => set('closesAt', v)} error={errorOf('closes_at')} hint="Indian Standard Time (UTC+05:30). Leave empty for no end time." />
        </fieldset>
        <fieldset>
          <legend>Charge and stay</legend>
          <Field id="acm-charge" label="Charge per person (rupees)" value={d.charge} onChange={(v) => set('charge', v)} error={errorOf('charge_per_person_paise')} autoComplete="off" inputMode="numeric" hint="A flat charge in whole rupees for the covered nights, per person." />
          <Field id="acm-first-night" label="First covered night" type="date" value={d.firstNight} onChange={(v) => set('firstNight', v)} error={errorOf('first_night')} />
          <Field id="acm-last-night" label="Last covered night" type="date" value={d.lastNight} onChange={(v) => set('lastNight', v)} error={errorOf('last_night')} hint="At most 31 nights, set against the festival dates." />
          <Field id="acm-capacity" label="Capacity (places)" value={d.capacity} onChange={(v) => set('capacity', v)} error={errorOf('capacity')} autoComplete="off" inputMode="numeric" hint={`Leave empty for no limit. It cannot be set below the ${base.places_held} places held.`} />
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
              { value: 'everyone', label: 'Everyone (NMIMS students too)' },
            ]}
          />
          <div className="field">
            <label htmlFor="acm-review">
              <input id="acm-review" type="checkbox" checked={d.review} onChange={(e) => set('review', e.target.checked)} /> Admin review required before an application is confirmed
            </label>
            <p className="hint">Off: a verified payment confirms the application at once.</p>
          </div>
          <Field id="acm-instructions" label="Form instructions" multiline rows={5} value={d.instructions} onChange={(v) => set('instructions', v)} error={errorOf('instructions')} hint="Shown to participants on the application form. Up to 4000 characters." />
        </fieldset>
        <ReasonField id="acm-reason" value={reason} onChange={setReason} error={errorOf('reason')} lead="Required. It is recorded in the audit log." />
        <FormError message={form.formError ?? (conflict ? null : (form.fieldErrors.version ?? null))} />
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
