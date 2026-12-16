import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router'
import { getEvent, putSchedule } from '../../api/events'
import type { EventRecord, EventSlot } from '../../api/events'
import { getFestDays } from '../../api/festival'
import type { PublicFestDay } from '../../api/festival'
import { ApiError } from '../../api/errors'
import { can } from '../../auth/capabilities'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { ErrorState, Loading } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { useApiForm } from '../../hooks/useApiForm'
import { ConflictNotice } from '../settings/festivalShared'
import { EventScreen, isFrozen, isLiveOrLater, loadMessage, NO_COORDINATOR_SCHEDULE } from './eventShared'
import type { EventContext } from './eventShared'
import { useDelayedToast } from '../../hooks/useDelayedToast'

// Plan 4.3 section 13, "Event: Schedule": one editable list (cards on a phone), one `PUT` with `version`.
// A slot's end may be empty, which means "onwards". From LIVE the list is read-only for a Coordinator
// (SD-106 (4)). A server error `slots[i].day` is shown against its row.

const MAX_SLOTS = 50
const TIME = /^([01]\d|2[0-3]):[0-5]\d$/
const SLOT_FIELDS = ['day', 'start', 'end', 'venue', 'note'] as const
const INPUTS = [
  'slots',
  'reason',
  'version',
  ...Array.from({ length: MAX_SLOTS }, (_, i) => SLOT_FIELDS.map((f) => `slots[${i}].${f}`)).flat(),
]

interface Row {
  key: number
  id?: number
  day: string
  start: string
  end: string
  venue: string
  note: string
}

let rowKey = 0
const toRows = (slots: EventSlot[]): Row[] =>
  slots.map((s) => ({ key: ++rowKey, id: s.id, day: String(s.day), start: s.start, end: s.end ?? '', venue: s.venue ?? '', note: s.note ?? '' }))
const plain = (rows: Row[]) => JSON.stringify(rows.map((r) => [r.id ?? null, r.day, r.start, r.end, r.venue, r.note]))

export const dayLabel = (d: PublicFestDay) => `Day ${d.day}: ${d.date}${d.label ? ` (${d.label})` : ''}`

export function EventSchedule() {
  return <EventScreen section="Schedule">{(ctx) => <ScheduleLoader ctx={ctx} />}</EventScreen>
}

type DaysLoad = { kind: 'loading' } | { kind: 'error'; message: string; noAccess: boolean } | { kind: 'ready'; days: PublicFestDay[] }

function ScheduleLoader({ ctx }: { ctx: EventContext }) {
  const [load, setLoad] = useState<DaysLoad>({ kind: 'loading' })
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let cancelled = false
    setLoad({ kind: 'loading' })
    getFestDays()
      .then((days) => !cancelled && setLoad({ kind: 'ready', days }))
      .catch((error: unknown) => !cancelled && setLoad({ kind: 'error', ...loadMessage(error) }))
    return () => {
      cancelled = true
    }
  }, [attempt])
  if (load.kind === 'loading') return <Loading />
  if (load.kind === 'error') return <ErrorState message={load.message} onRetry={load.noAccess ? undefined : () => setAttempt((n) => n + 1)} />
  return <ScheduleEditor ctx={ctx} days={load.days} />
}

function ScheduleEditor({ ctx, days }: { ctx: EventContext; days: PublicFestDay[] }) {
  const { role, setEvent } = ctx
  const admin = can(role, 'MANAGE_EVENTS')
  const [base, setBase] = useState<EventRecord>(ctx.event)
  const [rows, setRows] = useState(() => toRows(ctx.event.slots))
  const [reason, setReason] = useState('')
  const [local, setLocal] = useState<Record<string, string>>({})
  const [conflict, setConflict] = useState<number | null>(null)
  const [toast, notify] = useDelayedToast()
  const form = useApiForm(INPUTS)
  const sent = useRef(0)

  // Who may edit: an Admin until the event is finalised; a Coordinator only before LIVE (O-2, SD-106 (4)).
  // Archived events refuse every edit. The server decides regardless.
  const archived = base.archived_at !== null
  let note = ''
  if (archived) note = 'This event is archived, so its schedule cannot be changed.'
  else if (isFrozen(base.state)) note = 'Every edit is frozen once an event is finalised.'
  else if (!admin && isLiveOrLater(base.state)) note = NO_COORDINATOR_SCHEDULE
  else if (!can(role, 'EDIT_EVENT_SCHEDULE')) note = 'You may not change this schedule.'
  const readOnly = note !== ''

  const errorOf = (k: string) => local[k] ?? form.fieldErrors[k]
  const patch = (key: number, p: Partial<Row>) => setRows((rs) => rs.map((r) => (r.key === key ? { ...r, ...p } : r)))

  function collect() {
    const errors: Record<string, string> = {}
    const slots = rows.map((r, i) => {
      if (r.day === '') errors[`slots[${i}].day`] = 'Choose a day.'
      if (!TIME.test(r.start)) errors[`slots[${i}].start`] = 'Enter a start time (HH:MM, 24-hour).'
      if (r.end !== '' && !TIME.test(r.end)) errors[`slots[${i}].end`] = 'Enter an end time (HH:MM, 24-hour), or leave it empty for onwards.'
      else if (r.end !== '' && TIME.test(r.start) && r.end <= r.start) errors[`slots[${i}].end`] = 'The end must be later than the start. Enter an overnight session as two slots.'
      return {
        ...(r.id !== undefined ? { id: r.id } : {}),
        day: Number(r.day),
        start: r.start,
        end: r.end === '' ? null : r.end,
        venue: r.venue.trim() === '' ? null : r.venue.trim(),
        note: r.note.trim() === '' ? null : r.note.trim(),
      }
    })
    return { slots, errors }
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    setConflict(null)
    const { slots, errors } = collect()
    if (Object.keys(errors).length === 0 && plain(rows) === plain(toRows(base.slots))) {
      form.clearErrors()
      setLocal({})
      form.setFormError('Change at least one slot.')
      return
    }
    setLocal(errors)
    if (Object.keys(errors).length > 0) {
      form.clearErrors()
      window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
      return
    }
    const body = { version: base.version, ...(reason.trim() === '' ? {} : { reason: reason.trim() }), slots }
    await form.run(async () => {
      try {
        const next = await putSchedule(base.id, body)
        setBase(next)
        setEvent(next)
        setRows(toRows(next.slots))
        setReason('')
        notify(`Schedule saved. Now at version ${next.version}.`)
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          // Reload the current version; the user's rows are kept so the save can be repeated.
          try {
            const fresh = await getEvent(base.id)
            sent.current += 1
            setConflict(sent.current)
            setBase(fresh)
            setEvent(fresh)
          } catch {
            /* the 409 message below still shows */
          }
        }
        throw error
      }
    })
  }

  const dayOptions = (current: string) => [
    { value: '', label: 'Choose a day' },
    ...days.map((d) => ({ value: String(d.day), label: dayLabel(d) })),
    ...(current !== '' && !days.some((d) => String(d.day) === current) ? [{ value: current, label: `Day ${current} (no longer exists)` }] : []),
  ]

  if (readOnly) {
    return (
      <>
        <p role="note">{note}</p>
        {base.slots.length === 0 && <p>No slots.</p>}
        {base.slots.length > 0 && (
          <ul aria-label="Schedule slots">
            {base.slots.map((s) => (
              <li key={s.id}>
                {`Day ${s.day}, ${s.date}: ${s.start} to ${s.end ?? 'onwards'}`}
                {s.venue ? `, ${s.venue}` : ''}
                {s.note ? ` (${s.note})` : ''}
              </li>
            ))}
          </ul>
        )}
      </>
    )
  }

  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <p>
        Version {base.version}. Times are local wall-clock times. A slot cannot cross midnight: enter an overnight session as two slots.
      </p>
      {days.length === 0 && (
        <p role="note">
          Set the festival dates first.{admin && <> <Link to="/settings/festival">Open the Festival settings</Link>.</>}
        </p>
      )}
      {errorOf('slots') && (
        <p role="alert" className="field-error">
          {errorOf('slots')}
        </p>
      )}
      {rows.length === 0 && <p>No slots yet.</p>}
      {rows.map((r, i) => (
        <fieldset key={r.key} className="field-group">
          <legend>Slot {i + 1}</legend>
          <SelectField id={`slot-${r.key}-day`} label={`Slot ${i + 1} day`} value={r.day} onChange={(v) => patch(r.key, { day: v })} options={dayOptions(r.day)} error={errorOf(`slots[${i}].day`)} />
          <Field id={`slot-${r.key}-start`} label={`Slot ${i + 1} start`} type="time" value={r.start} onChange={(v) => patch(r.key, { start: v })} error={errorOf(`slots[${i}].start`)} />
          <Field
            id={`slot-${r.key}-end`}
            label={`Slot ${i + 1} end`}
            type="time"
            value={r.end}
            onChange={(v) => patch(r.key, { end: v })}
            error={errorOf(`slots[${i}].end`)}
            hint={r.end === '' ? 'Shown as “onwards”. Leave empty for an open end.' : undefined}
          />
          <Field id={`slot-${r.key}-venue`} label={`Slot ${i + 1} venue`} value={r.venue} onChange={(v) => patch(r.key, { venue: v })} error={errorOf(`slots[${i}].venue`)} autoComplete="off" />
          <Field id={`slot-${r.key}-note`} label={`Slot ${i + 1} note`} value={r.note} onChange={(v) => patch(r.key, { note: v })} error={errorOf(`slots[${i}].note`)} autoComplete="off" />
          <button type="button" className="button-secondary" onClick={() => setRows((rs) => rs.filter((x) => x.key !== r.key))}>
            Remove slot {i + 1}
          </button>
        </fieldset>
      ))}
      <p>
        <button type="button" className="button-secondary" disabled={rows.length >= MAX_SLOTS || days.length === 0} onClick={() => setRows((rs) => [...rs, { key: ++rowKey, day: '', start: '', end: '', venue: '', note: '' }])}>
          Add slot
        </button>
      </p>
      <ReasonField id="schedule-reason" label="Reason (optional)" value={reason} onChange={setReason} error={errorOf('reason')} lead="Optional. It is recorded in the audit log." />
      {conflict !== null && <ConflictNotice key={conflict} keys={[]} labels={{}} />}
      {conflict === null && <FormError message={form.formError ?? form.fieldErrors.version ?? null} />}
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <Toast message={toast} />
      <p>
        <button type="submit" disabled={form.disabled}>
          Save schedule
        </button>
      </p>
    </form>
  )
}
