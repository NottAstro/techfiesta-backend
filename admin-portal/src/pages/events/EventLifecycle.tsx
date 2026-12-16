import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router'
import { archiveEvent, EVENT_STATES, getBlockers, getEvent, restoreEvent, transitionEvent } from '../../api/events'
import type { Blocker, EventRecord, EventState } from '../../api/events'
import { ApiError } from '../../api/errors'
import { Dialog } from '../../components/Dialog'
import { CancelEventDialog, CancellationBanner } from './CancelEventDialog'
import type { CancellationProgress } from '../../api/events'
import { FormError } from '../../components/FormError'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { ErrorState, Loading } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { useApiForm } from '../../hooks/useApiForm'
import { EventScreen, fieldIdFor, loadMessage, STATE_LABELS } from './eventShared'
import type { EventContext } from './eventShared'
import { useDelayedToast } from '../../hooks/useDelayedToast'

// Plan 4.3 section 13, "Event: Lifecycle" (Admin). Only the moves of plan 5.2 that 4.3 builds are offered.
// Every move, archive and restore needs a reason (SD-106 (6)). The server decides what is allowed and what
// is ready (5.3): its readiness errors are listed with links to the fields to fix.

interface Move {
  to: EventState
  label: string
  back: boolean
}

const MOVES: Partial<Record<EventState, Move[]>> = {
  DRAFT: [{ to: 'PUBLISHED', label: 'Publish', back: false }],
  PUBLISHED: [{ to: 'REGISTRATION_OPEN', label: 'Open registration', back: false }],
  REGISTRATION_OPEN: [
    { to: 'REGISTRATION_CLOSED', label: 'Close registration', back: false },
    { to: 'PUBLISHED', label: 'Back to Published', back: true },
  ],
  REGISTRATION_CLOSED: [
    { to: 'LIVE', label: 'Go live', back: false },
    { to: 'REGISTRATION_OPEN', label: 'Reopen registration', back: true },
  ],
}

type Action = { kind: 'move'; move: Move } | { kind: 'archive' } | { kind: 'restore' }

/** Keys the dialog shows itself; every other error key is a readiness failure. */
const OWN_KEYS = ['reason', 'to', 'expected_state', 'version']

const FIELD_LABELS: Record<string, string> = {
  title: 'Title', slug: 'Slug', category_id: 'Category', category: 'Category', exhibit_id: 'Exhibit', exhibit: 'Exhibit',
  registration_opens_at: 'Registration opens', registration_closes_at: 'Registration closes', roster_lock_at: 'Roster lock',
  option_required: 'Option required', options: 'Options', 'eligibility.campus_ids': 'Campuses', 'eligibility.participant_types': 'Participant types',
  'eligibility.prior_event_ids': 'Prerequisite events', capacity_limit: 'Capacity', event: 'Event',
}
const labelFor = (key: string) => FIELD_LABELS[key] ?? key

export function EventLifecycle() {
  return (
    <EventScreen section="Lifecycle" adminOnly>
      {(ctx) => <LifecycleBody ctx={ctx} />}
    </EventScreen>
  )
}

function LifecycleBody({ ctx }: { ctx: EventContext }) {
  const { event, setEvent } = ctx
  const [action, setAction] = useState<Action | null>(null)
  const [problems, setProblems] = useState<Array<[string, string]>>([])
  const [notice, setNotice] = useState('')
  const [toast, notify] = useDelayedToast()
  const [cancelOpen, setCancelOpen] = useState(false)
  const [started, setStarted] = useState<CancellationProgress | null>(null)
  const noticeRef = useRef<HTMLDivElement>(null)

  const moves = event.archived_at === null && event.cancelled_at === null ? (MOVES[event.state] ?? []) : []
  const canArchive = event.archived_at === null && (event.state === 'DRAFT' || event.state === 'PUBLISHED')
  const canRestore = event.archived_at !== null
  const cancelled = event.cancelled_at !== null || started !== null
  // Slice 4.6d1 (ED-10): an event can be cancelled from Published up to Live, never once it is cancelled.
  const canCancel = !cancelled && event.archived_at === null && ['PUBLISHED', 'REGISTRATION_OPEN', 'REGISTRATION_CLOSED', 'LIVE'].includes(event.state)

  useEffect(() => {
    if (problems.length > 0 || notice !== '') noticeRef.current?.focus()
  }, [problems, notice])

  function done(message: string, next: EventRecord) {
    setAction(null)
    setProblems([])
    setNotice('')
    setEvent(next)
    notify(message)
  }

  /** A refusal that needs the page, not the dialog: close the dialog and show it where the links are. */
  async function failed(error: ApiError) {
    setAction(null)
    if (error.status === 409) {
      setProblems([])
      setNotice(error.errors.expected_state ?? error.errors.version ?? error.message)
      try {
        setEvent(await getEvent(event.id)) // show the state the event is really in
      } catch {
        /* the notice still shows */
      }
      return
    }
    setNotice('')
    setProblems(Object.entries(error.errors).filter(([key]) => !OWN_KEYS.includes(key)))
  }

  return (
    <>
      <ol className="stepper" aria-label="Event state">
        {EVENT_STATES.map((s) => (
          <li key={s} aria-current={s === event.state ? 'step' : undefined}>
            {STATE_LABELS[s]}
            {s === event.state ? ' (current)' : ''}
          </li>
        ))}
      </ol>
      {cancelled && <CancellationBanner event={event} initial={started} />}
      {event.archived_at !== null && <p role="note">This event is archived. Restore it to move it or edit it.</p>}
      {(problems.length > 0 || notice !== '') && (
        <div role="alert" className="form-error" ref={noticeRef} tabIndex={-1}>
          {notice !== '' && <p>{notice}</p>}
          {problems.length > 0 && (
            <>
              <p>The event is not ready. Fix these, then try again.</p>
              <ul>
                {problems.map(([key, message]) => (
                  <li key={key}>
                    {key === 'event' ? (
                      <>
                        {labelFor(key)}: {message}
                      </>
                    ) : (
                      <Link to={`/events/${event.id}`} state={{ focus: fieldIdFor(key) }}>
                        {labelFor(key)}
                      </Link>
                    )}
                    {key !== 'event' && <>: {message}</>}
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}
      <p>
        {moves.map((m) => (
          <span key={m.to}>
            <button type="button" className={m.back ? 'button-secondary' : undefined} onClick={() => setAction({ kind: 'move', move: m })}>
              {m.label}
            </button>{' '}
          </span>
        ))}
        {canArchive && (
          <button type="button" className="button-secondary" onClick={() => setAction({ kind: 'archive' })}>
            Archive event
          </button>
        )}
        {canCancel && (
          <button type="button" className="button-danger" onClick={() => setCancelOpen(true)}>
            Cancel event
          </button>
        )}
        {canRestore && (
          <button type="button" className="button-secondary" onClick={() => setAction({ kind: 'restore' })}>
            Restore event
          </button>
        )}
      </p>
      {moves.length === 0 && event.archived_at === null && !cancelled && (
        <p>
          {event.state === 'LIVE' ? (
            <>
              No further lifecycle transitions are available here. <Link to={`/events/${event.id}/results`}>Submit results</Link> when ready.
            </>
          ) : (
            <>
              Results, finalisation and settlement are managed on <Link to={`/events/${event.id}/results`}>Results</Link>.
            </>
          )}
        </p>
      )}
      <Toast message={toast} />
      <CancelEventDialog
        event={event}
        open={cancelOpen}
        onClose={() => setCancelOpen(false)}
        onCancelled={(progress) => {
          setCancelOpen(false)
          setStarted(progress)
          void getEvent(event.id).then(setEvent).catch(() => undefined)
        }}
      />
      <Dialog open={action !== null} title={action === null ? '' : actionTitle(action, event)} onClose={() => setAction(null)}>
        {action !== null && <ReasonForm key={action.kind === 'move' ? action.move.to : action.kind} action={action} event={event} onCancel={() => setAction(null)} onDone={done} onFailed={failed} />}
      </Dialog>
      <Blockers id={event.id} />
    </>
  )
}

function actionTitle(action: Action, event: EventRecord): string {
  if (action.kind === 'archive') return `Archive ${event.title}`
  if (action.kind === 'restore') return `Restore ${event.title}`
  return `${action.move.label}: ${event.title}`
}

function ReasonForm({ action, event, onCancel, onDone, onFailed }: { action: Action; event: EventRecord; onCancel: () => void; onDone: (message: string, next: EventRecord) => void; onFailed: (error: ApiError) => Promise<void> }) {
  const form = useApiForm(['reason', 'to', 'expected_state'])
  const [reason, setReason] = useState('')
  const [local, setLocal] = useState('')

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (reason.trim() === '') {
      setLocal('A reason is required.')
      form.clearErrors()
      window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
      return
    }
    setLocal('')
    const why = reason.trim()
    let result: { message: string; next: EventRecord } | null = null
    const ok = await form.run(async () => {
      try {
        if (action.kind === 'move') {
          const next = await transitionEvent(event.id, { to: action.move.to, expected_state: event.state, reason: why })
          result = { message: `Event moved to ${STATE_LABELS[next.state]}.`, next }
        } else if (action.kind === 'archive') {
          result = { message: 'Event archived.', next: await archiveEvent(event.id, { version: event.version, reason: why }) }
        } else {
          result = { message: 'Event restored.', next: await restoreEvent(event.id, { version: event.version, reason: why }) }
        }
      } catch (error) {
        if (error instanceof ApiError && (error.status === 409 || Object.keys(error.errors).some((k) => !['reason', 'to', 'expected_state', 'version'].includes(k)))) void onFailed(error)
        throw error
      }
    })
    const r = result as { message: string; next: EventRecord } | null
    if (ok && r !== null) onDone(r.message, r.next)
  }

  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      {action.kind === 'move' && (
        <p>
          {event.title} is {STATE_LABELS[event.state]} and will become {STATE_LABELS[action.move.to]}.
        </p>
      )}
      {action.kind === 'archive' && <p>An archived event is hidden and refuses every edit until it is restored. Nothing is deleted.</p>}
      {action.kind === 'restore' && <p>The event comes back in the state it was archived in.</p>}
      <ReasonField id="lifecycle-reason" value={reason} onChange={setReason} error={local || form.fieldErrors.reason} lead="Required. It is recorded in the audit log." />
      <FormError message={form.formError ?? form.fieldErrors.to ?? form.fieldErrors.expected_state ?? form.fieldErrors.version ?? null} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>
          {action.kind === 'move' ? action.move.label : action.kind === 'archive' ? 'Archive' : 'Restore'}
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onCancel}>
          Cancel
        </button>
      </p>
    </form>
  )
}

type BlockerLoad = { kind: 'loading' } | { kind: 'error'; message: string; noAccess: boolean } | { kind: 'ready'; target: string; blockers: Blocker[] }

/** FR-CFG-17: what would block finalisation. Empty until later slices register their providers. */
function Blockers({ id }: { id: number }) {
  const [load, setLoad] = useState<BlockerLoad>({ kind: 'loading' })
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let cancelled = false
    setLoad({ kind: 'loading' })
    getBlockers(id)
      .then((r) => !cancelled && setLoad({ kind: 'ready', ...r }))
      .catch((error: unknown) => !cancelled && setLoad({ kind: 'error', ...loadMessage(error) }))
    return () => {
      cancelled = true
    }
  }, [id, attempt])
  return (
    <section aria-labelledby="blockers-heading">
      <h3 id="blockers-heading">Blockers</h3>
      {load.kind === 'loading' && <Loading />}
      {load.kind === 'error' && <ErrorState message={load.message} onRetry={load.noAccess ? undefined : () => setAttempt((n) => n + 1)} />}
      {load.kind === 'ready' && load.blockers.length === 0 && <p>Nothing blocks finalisation.</p>}
      {load.kind === 'ready' && load.blockers.length > 0 && (
        <ul>
          {load.blockers.map((b) => (
            <li key={b.kind}>
              {b.message} ({b.count}){b.refs.length > 0 ? `: ${b.refs.join(', ')}` : ''}{' '}
              {b.link !== null && b.link.startsWith('/') && !b.link.startsWith('//') && <Link to={b.link}>Resolve</Link>}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
