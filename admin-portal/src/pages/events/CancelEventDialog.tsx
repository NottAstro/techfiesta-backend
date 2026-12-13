import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { cancelEvent, getEventCancellation, previewEventCancellation } from '../../api/events'
import type { CancelCounts, CancellationProgress, EventRecord } from '../../api/events'
import { ApiError } from '../../api/errors'
import { Dialog } from '../../components/Dialog'
import { Field } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { Loading } from '../../components/states/States'
import { useApiForm } from '../../hooks/useApiForm'

// Slice 4.6d1 (plan 4.6d section 14; ED-10): cancel an event. The dialog runs the dry run and shows what the
// cancellation will touch, asks for the reason (the participants see it) and the event's own slug typed back,
// and posts exactly {reason, confirm, expected_version}. The button stays off until the slug matches; the
// server checks it again. After the marker commits, the banner below polls the progress read until the
// cascade is finished and lists the units that cannot proceed.

const POLL_MS = 5000
const STATE_ORDER = ['PENDING_TEAM_CONFIRMATION', 'CONFIRMED', 'CHECKED_IN']
const STATE_TEXT: Record<string, string> = { PENDING_TEAM_CONFIRMATION: 'awaiting team confirmation', CONFIRMED: 'confirmed', CHECKED_IN: 'checked in' }

export function CancelEventDialog({ event, open, onClose, onCancelled }: { event: EventRecord; open: boolean; onClose: () => void; onCancelled: (progress: CancellationProgress) => void }) {
  return (
    <Dialog open={open} title={`Cancel ${event.title}`} onClose={onClose} dismissOnBackdrop={false}>
      {open && <CancelForm event={event} onClose={onClose} onCancelled={onCancelled} />}
    </Dialog>
  )
}

type Preview = { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; counts: CancelCounts }

function CancelForm({ event, onClose, onCancelled }: { event: EventRecord; onClose: () => void; onCancelled: (progress: CancellationProgress) => void }) {
  const form = useApiForm(['reason', 'confirm', 'expected_version'])
  const [preview, setPreview] = useState<Preview>({ kind: 'loading' })
  const [reason, setReason] = useState('')
  const [typed, setTyped] = useState('')
  const [local, setLocal] = useState('')

  useEffect(() => {
    let cancelled = false
    previewEventCancellation(event.id)
      .then((r) => !cancelled && setPreview({ kind: 'ready', counts: r.counts }))
      .catch((error: unknown) => !cancelled && setPreview({ kind: 'error', message: error instanceof ApiError ? error.message : 'The counts could not be loaded.' }))
    return () => {
      cancelled = true
    }
  }, [event.id])

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (reason.trim() === '') {
      setLocal('A reason is required.')
      return
    }
    setLocal('')
    let progress: CancellationProgress | null = null
    const ok = await form.run(async () => {
      progress = await cancelEvent(event.id, { reason: reason.trim(), confirm: typed, expected_version: event.version })
    })
    if (ok && progress !== null) onCancelled(progress)
  }

  const matches = typed === event.slug
  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <p>
        Cancelling is permanent. The event can never be reopened, no new registration is accepted, its prediction markets are voided and every stake is returned. Registrations are cancelled and their Base Coins reversed. Nothing is refunded.
      </p>
      {preview.kind === 'loading' && <Loading />}
      {preview.kind === 'error' && <p role="alert">{preview.message}</p>}
      {preview.kind === 'ready' && <Counts counts={preview.counts} />}
      <ReasonField id="cancel-event-reason" value={reason} onChange={setReason} error={local || form.fieldErrors.reason} lead="The participants see this reason. No personal or health data." />
      <Field id="cancel-event-confirm" label={`Type the event's slug (${event.slug}) to confirm`} value={typed} onChange={setTyped} error={form.fieldErrors.confirm} autoComplete="off" />
      <FormError message={form.formError ?? form.fieldErrors.expected_version ?? null} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" className="button-danger" disabled={form.disabled || !matches}>
          Cancel event
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onClose}>
          Keep event
        </button>
      </p>
    </form>
  )
}

function Counts({ counts }: { counts: CancelCounts }) {
  const states = STATE_ORDER.filter((s) => (counts.registrations[s] ?? 0) > 0)
  return (
    <section aria-label="What this will affect">
      <h3>What this will affect</h3>
      <ul>
        <li>
          Registrations to cancel: {states.length === 0 ? 'none' : states.map((s) => `${counts.registrations[s]} ${STATE_TEXT[s]}`).join(', ')} ({counts.participants} participants)
        </li>
        <li>Unpaid orders to close: {counts.open_orders}</li>
        <li>Base Coins to reverse: {counts.coins_to_reverse} (participants who may not have enough left: {counts.expected_shortfall_participants})</li>
        <li>
          Prediction markets to void: {counts.markets.open + counts.markets.closed} ({counts.markets.active_stakes} active stakes returned)
        </li>
        {counts.teams > 0 && <li>Teams: {counts.teams}</li>}
        {counts.dependent_events.length > 0 && <li>Events that need this one first: {counts.dependent_events.join(', ')}</li>}
      </ul>
    </section>
  )
}

/** The progress banner of a cancelled event: polls until the cascade is complete, listing blocked units. */
export function CancellationBanner({ event, initial }: { event: EventRecord; initial?: CancellationProgress | null }) {
  const [progress, setProgress] = useState<CancellationProgress | null>(initial ?? null)
  const [failed, setFailed] = useState(false)
  const done = progress?.completed_at != null

  useEffect(() => {
    if (done) return
    let stopped = false
    const load = () =>
      getEventCancellation(event.id)
        .then((p) => {
          if (stopped) return
          setFailed(false)
          if (p !== null) setProgress(p)
        })
        .catch(() => !stopped && setFailed(true))
    void load()
    const timer = window.setInterval(() => void load(), POLL_MS)
    return () => {
      stopped = true
      window.clearInterval(timer)
    }
  }, [event.id, done])

  if (progress === null) return failed ? <p role="alert">The cancellation progress could not be loaded.</p> : <Loading />
  return (
    <div role="status" className="notice" aria-label="Cancellation progress">
      <p>
        <strong>This event was cancelled</strong> by {progress.cancelled_by}. Reason: {progress.reason}
      </p>
      {done ? (
        <p>Every registration and unpaid order has been ended.</p>
      ) : (
        <p>
          In progress: {progress.remaining.registrations} registrations and {progress.remaining.open_orders} unpaid orders remain.
        </p>
      )}
      {progress.blocked.length > 0 && (
        <>
          <p>These could not be completed yet and will be retried:</p>
          <ul>
            {progress.blocked.map((b) => (
              <li key={b.ref}>
                {b.ref}: {b.message}
              </li>
            ))}
          </ul>
        </>
      )}
      {failed && <p role="alert">The latest progress could not be loaded. Retrying.</p>}
    </div>
  )
}
