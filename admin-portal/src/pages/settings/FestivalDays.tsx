import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { getFestivalConfig, patchFestivalConfig } from '../../api/festival'
import type { FestivalConfigResponse } from '../../api/festival'
import { ApiError } from '../../api/errors'
import { Field } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { Toast } from '../../components/Toast'
import { useApiForm } from '../../hooks/useApiForm'
import { ConflictNotice, FestivalLoader, SettingsPageShell } from './festivalShared'
import { Link } from 'react-router'
import { useDelayedToast } from '../../hooks/useDelayedToast'

// Plan 4.1 section 11.1: Festival days. Sends the full `day_labels` list (one entry per derived day).

const MAX_DAYS = 31
const INPUTS = ['day_labels', ...Array.from({ length: MAX_DAYS }, (_, i) => `day_labels[${i}]`), 'reason', 'version']

export function FestivalDays() {
  return (
    <SettingsPageShell title="Festival days">
      <FestivalLoader>{(loaded) => <DaysForm initial={loaded} />}</FestivalLoader>
    </SettingsPageShell>
  )
}

const toText = (r: FestivalConfigResponse) => r.days.map((d) => d.label ?? '')

function DaysForm({ initial }: { initial: FestivalConfigResponse }) {
  const [base, setBase] = useState(initial)
  const [labels, setLabels] = useState(() => toText(initial))
  const [reason, setReason] = useState('')
  const [local, setLocal] = useState<Record<string, string>>({})
  const [conflict, setConflict] = useState<{ n: number; keys: string[] } | null>(null)
  const [toast, notify] = useDelayedToast()
  const form = useApiForm(INPUTS)
  const count = useRef(0)

  if (base.days.length === 0) {
    return (
      <p>
        There are no festival days. Set the dates first, on the <Link to="/settings/festival">Festival</Link> screen.
      </p>
    )
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    setConflict(null)
    const errors: Record<string, string> = {}
    const next = labels.map((l) => (l.trim() === '' ? null : l.trim()))
    if (reason.trim() === '') errors.reason = 'A reason is required.'
    if (JSON.stringify(next) === JSON.stringify(base.config.day_labels)) {
      form.clearErrors()
      setLocal(errors)
      if (Object.keys(errors).length === 0) form.setFormError('Change at least one label.')
      else window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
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
        saved = await patchFestivalConfig(base.version, reason.trim(), { day_labels: next })
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          try {
            const fresh = await getFestivalConfig()
            count.current += 1
            const changed = JSON.stringify(fresh.config.day_labels) !== JSON.stringify(base.config.day_labels) || fresh.days.length !== base.days.length
            setConflict({ n: count.current, keys: changed ? ['day_labels'] : [] })
            setBase(fresh)
            // The day count may have changed: edited labels are kept, others adopt the fresh values.
            setLabels((cur) => fresh.days.map((d, i) => (cur[i] === (base.days[i]?.label ?? '') ? (d.label ?? '') : (cur[i] ?? ''))))
          } catch {
            /* the 409 message still shows */
          }
        }
        throw error
      }
    })
    if (ok && saved !== null) {
      const done: FestivalConfigResponse = saved
      setBase(done)
      setLabels(toText(done))
      setReason('')
      notify(`Day labels saved. Now at version ${done.version}.`)
    }
  }

  const errorOf = (key: string) => local[key] ?? form.fieldErrors[key]

  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <p>
        Version {base.version}. The dates come from the <Link to="/settings/festival">Festival</Link> screen. Leave a label empty for none.
      </p>
      {errorOf('day_labels') && (
        <p role="alert" className="field-error">
          {errorOf('day_labels')}
        </p>
      )}
      <ol>
        {base.days.map((d, i) => (
          <li key={d.day}>
            <Field
              id={`day-label-${d.day}`}
              label={`Day ${d.day} label (${d.date})`}
              value={labels[i] ?? ''}
              onChange={(v) => setLabels((l) => l.map((x, j) => (j === i ? v : x)))}
              error={errorOf(`day_labels[${i}]`)}
              autoComplete="off"
              hint="Up to 40 characters."
            />
          </li>
        ))}
      </ol>
      <ReasonField id="days-reason" value={reason} onChange={setReason} error={errorOf('reason')} lead="Required. It is recorded in the audit log." />
      {conflict && <ConflictNotice key={conflict.n} keys={conflict.keys} />}
      {!conflict && <FormError message={form.formError ?? form.fieldErrors.version ?? null} />}
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <Toast message={toast} />
      <p>
        <button type="submit" disabled={form.disabled}>
          Save day labels
        </button>
      </p>
    </form>
  )
}
