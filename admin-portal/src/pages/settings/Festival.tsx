import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { getFestivalConfig, patchFestivalConfig, FESTIVAL_TEXT_KEYS } from '../../api/festival'
import type { FestivalConfig, FestivalConfigResponse, FestivalTextKey, SocialLink } from '../../api/festival'
import { ApiError } from '../../api/errors'
import { Field } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { Toast } from '../../components/Toast'
import { useApiForm } from '../../hooks/useApiForm'
import { ConflictNotice, differingKeys, FestivalLoader, SettingsPageShell } from './festivalShared'
import { useDelayedToast } from '../../hooks/useDelayedToast'

// Plan 4.1 section 11.1: Festival screen. Sends only changed keys plus `version` and `reason`.

const TEXT_LABELS: Record<FestivalTextKey, string> = {
  festival_name: 'Name',
  edition: 'Edition',
  theme: 'Theme',
  tagline: 'Tagline',
  former_name: 'Former name',
  host: 'Host',
  city: 'City',
  contact_email: 'Contact email',
}
const MAX_LINKS = 12
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/

/** Number of days the dates derive: both dates set and end >= start, else 0 (end requires start, DP-3). */
export function dayCount(start: string, end: string): number {
  if (!ISO_DATE.test(start) || !ISO_DATE.test(end)) return 0
  const ms = Date.parse(`${end}T00:00:00Z`) - Date.parse(`${start}T00:00:00Z`)
  if (!Number.isFinite(ms) || ms < 0) return 0
  return Math.round(ms / 86_400_000) + 1
}

interface LinkRow extends SocialLink {
  key: number
}
interface FormState {
  start: string
  end: string
  provisional: boolean
  text: Record<FestivalTextKey, string>
  links: LinkRow[]
}

let linkKey = 0
const fromConfig = (c: FestivalConfig): FormState => ({
  start: c.festival_start_date ?? '',
  end: c.festival_end_date ?? '',
  provisional: c.provisional_timings,
  text: Object.fromEntries(FESTIVAL_TEXT_KEYS.map((k) => [k, c[k] ?? ''])) as Record<FestivalTextKey, string>,
  links: c.social_links.map((l) => ({ ...l, key: ++linkKey })),
})

const plain = (l: LinkRow[]) => JSON.stringify(l.map(({ label, url }) => ({ label, url })))
function rebase(cur: FormState, old: FormState, fresh: FormState): FormState {
  return {
    start: cur.start === old.start ? fresh.start : cur.start,
    end: cur.end === old.end ? fresh.end : cur.end,
    provisional: cur.provisional === old.provisional ? fresh.provisional : cur.provisional,
    text: Object.fromEntries(FESTIVAL_TEXT_KEYS.map((k) => [k, cur.text[k] === old.text[k] ? fresh.text[k] : cur.text[k]])) as Record<FestivalTextKey, string>,
    links: plain(cur.links) === plain(old.links) ? fresh.links : cur.links,
  }
}

const INPUTS = [
  'festival_start_date',
  'festival_end_date',
  'provisional_timings',
  ...FESTIVAL_TEXT_KEYS,
  'social_links',
  ...Array.from({ length: MAX_LINKS }, (_, i) => [`social_links[${i}].label`, `social_links[${i}].url`]).flat(),
  'reason',
  'version',
]

export function Festival() {
  return (
    <SettingsPageShell title="Festival">
      <FestivalLoader>{(loaded) => <FestivalForm initial={loaded} />}</FestivalLoader>
    </SettingsPageShell>
  )
}

function FestivalForm({ initial }: { initial: FestivalConfigResponse }) {
  const [base, setBase] = useState(initial)
  const [f, setF] = useState(() => fromConfig(initial.config))
  const [reason, setReason] = useState('')
  const [local, setLocal] = useState<Record<string, string>>({})
  const [conflict, setConflict] = useState<{ n: number; keys: string[] } | null>(null)
  const [toast, notify] = useDelayedToast()
  const form = useApiForm(INPUTS)
  const sent = useRef(0)

  const nullable = (v: string) => (v.trim() === '' ? null : v.trim())

  function collect() {
    const c = base.config
    const changes: Partial<FestivalConfig> = {}
    const errors: Record<string, string> = {}
    if (nullable(f.start) !== c.festival_start_date) changes.festival_start_date = nullable(f.start)
    if (nullable(f.end) !== c.festival_end_date) changes.festival_end_date = nullable(f.end)
    if (f.provisional !== c.provisional_timings) changes.provisional_timings = f.provisional
    for (const k of FESTIVAL_TEXT_KEYS) {
      const v = nullable(f.text[k])
      if (v !== c[k]) changes[k] = v
    }
    const links = f.links.map((l) => ({ label: l.label.trim(), url: l.url.trim() }))
    links.forEach((l, i) => {
      if (l.label === '') errors[`social_links[${i}].label`] = 'Enter a label.'
      if (!l.url.toLowerCase().startsWith('https://')) errors[`social_links[${i}].url`] = 'Enter an https:// address.'
    })
    if (JSON.stringify(links) !== JSON.stringify(c.social_links)) changes.social_links = links
    if (reason.trim() === '') errors.reason = 'A reason is required.'
    return { changes, errors }
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    setConflict(null)
    const { changes, errors } = collect()
    if (Object.keys(errors).length === 0 && Object.keys(changes).length === 0) {
      form.clearErrors()
      setLocal({})
      form.setFormError('Change at least one field.')
      return
    }
    setLocal(errors)
    if (Object.keys(errors).length > 0) {
      form.clearErrors()
      window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
      return
    }
    let saved: FestivalConfigResponse | null = null
    const ok = await form.run(async () => {
      try {
        saved = await patchFestivalConfig(base.version, reason.trim(), changes)
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          // Reload the current values and say which fields someone else changed; the user's edits are kept.
          try {
            const fresh = await getFestivalConfig()
            sent.current += 1
            setConflict({ n: sent.current, keys: differingKeys(base.config, fresh.config) })
            setBase(fresh)
            // Fields the user did not edit adopt the fresh values; edited ones are kept.
            setF((cur) => rebase(cur, fromConfig(base.config), fromConfig(fresh.config)))
          } catch {
            /* the 409 message below still shows */
          }
        }
        throw error
      }
    })
    if (ok && saved !== null) {
      const next: FestivalConfigResponse = saved
      setBase(next)
      setF(fromConfig(next.config))
      setReason('')
      notify(`Festival saved. Now at version ${next.version}.`)
    }
  }

  const errorOf = (key: string) => local[key] ?? form.fieldErrors[key]
  const setText = (k: FestivalTextKey, v: string) => setF((s) => ({ ...s, text: { ...s.text, [k]: v } }))
  const setLink = (key: number, patch: Partial<SocialLink>) => setF((s) => ({ ...s, links: s.links.map((l) => (l.key === key ? { ...l, ...patch } : l)) }))
  const move = (i: number, d: -1 | 1) =>
    setF((s) => {
      const links = [...s.links]
      const [item] = links.splice(i, 1)
      links.splice(i + d, 0, item as LinkRow)
      return { ...s, links }
    })

  // Day-count preview (DP-7, plan 11.1): what a date change does before it is saved.
  const oldCount = base.days.length
  const newCount = dayCount(f.start, f.end)
  const datesChanged = nullable(f.start) !== base.config.festival_start_date || nullable(f.end) !== base.config.festival_end_date
  let notice = ''
  if (datesChanged && newCount < oldCount) {
    const removed = base.days.slice(newCount)
    notice = `Saving removes ${removed.length === 1 ? 'day' : 'days'} ${removed.map((d) => d.day).join(', ')} and ${removed.length === 1 ? 'its label' : 'their labels'}. Days that have schedule slots cannot be removed.`
  } else if (datesChanged && oldCount > 0 && newCount === oldCount) {
    notice = 'Scheduled slots move with their day numbers.'
  }

  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <p>Version {base.version}. Only the fields you change are sent, together with the reason.</p>
      <fieldset>
        <legend>Dates</legend>
        <Field id="festival-start" label="Start date" type="date" value={f.start} onChange={(v) => setF((s) => ({ ...s, start: v }))} error={errorOf('festival_start_date')} hint="Format YYYY-MM-DD. The festival may last at most 31 days." />
        <Field id="festival-end" label="End date" type="date" value={f.end} onChange={(v) => setF((s) => ({ ...s, end: v }))} error={errorOf('festival_end_date')} hint="Needs a start date and must not be before it." />
        <p>
          <button type="button" className="button-secondary" onClick={() => setF((s) => ({ ...s, start: '', end: '' }))}>
            Clear dates
          </button>
        </p>
        <div role="status">{notice}</div>
        <div className="field">
          <label htmlFor="festival-provisional">
            <input id="festival-provisional" type="checkbox" checked={f.provisional} onChange={(e) => setF((s) => ({ ...s, provisional: e.target.checked }))} aria-invalid={errorOf('provisional_timings') ? true : undefined} aria-describedby={errorOf('provisional_timings') ? 'festival-provisional-error' : undefined} /> Timings are provisional
          </label>
          {errorOf('provisional_timings') && (
            <p id="festival-provisional-error" className="field-error">
              {errorOf('provisional_timings')}
            </p>
          )}
        </div>
      </fieldset>
      <fieldset>
        <legend>Information</legend>
        {FESTIVAL_TEXT_KEYS.map((k) => (
          <Field key={k} id={`festival-${k}`} label={TEXT_LABELS[k]} type={k === 'contact_email' ? 'email' : 'text'} value={f.text[k]} onChange={(v) => setText(k, v)} error={errorOf(k)} autoComplete="off" hint={k === 'contact_email' ? undefined : 'Leave empty for none.'} />
        ))}
      </fieldset>
      <fieldset>
        <legend>Social links</legend>
        <p className="hint">Up to {MAX_LINKS} links. Addresses must start with https://.</p>
        {errorOf('social_links') && <p className="field-error">{errorOf('social_links')}</p>}
        {f.links.length === 0 && <p>No social links.</p>}
        {f.links.map((l, i) => (
          <div key={l.key} role="group" aria-label={`Social link ${i + 1}`} className="field-group">
            <Field id={`link-${l.key}-label`} label={`Link ${i + 1} label`} value={l.label} onChange={(v) => setLink(l.key, { label: v })} error={errorOf(`social_links[${i}].label`)} autoComplete="off" />
            <Field id={`link-${l.key}-url`} label={`Link ${i + 1} address`} type="url" value={l.url} onChange={(v) => setLink(l.key, { url: v })} error={errorOf(`social_links[${i}].url`)} autoComplete="off" />
            <button type="button" className="button-secondary" disabled={i === 0} onClick={() => move(i, -1)}>
              Move link {i + 1} up
            </button>{' '}
            <button type="button" className="button-secondary" disabled={i === f.links.length - 1} onClick={() => move(i, 1)}>
              Move link {i + 1} down
            </button>{' '}
            <button type="button" className="button-secondary" onClick={() => setF((s) => ({ ...s, links: s.links.filter((x) => x.key !== l.key) }))}>
              Remove link {i + 1}
            </button>
          </div>
        ))}
        <p>
          <button type="button" className="button-secondary" disabled={f.links.length >= MAX_LINKS} onClick={() => setF((s) => ({ ...s, links: [...s.links, { key: ++linkKey, label: '', url: '' }] }))}>
            Add link
          </button>
        </p>
      </fieldset>
      <ReasonField id="festival-reason" value={reason} onChange={setReason} error={errorOf('reason')} lead="Required. It is recorded in the audit log." />
      {conflict && <ConflictNotice key={conflict.n} keys={conflict.keys} />}
      {!conflict && <FormError message={form.formError ?? form.fieldErrors.version ?? null} />}
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <Toast message={toast} />
      <p>
        <button type="submit" disabled={form.disabled}>
          Save festival
        </button>
      </p>
    </form>
  )
}
