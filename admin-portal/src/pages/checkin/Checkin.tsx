import { useEffect, useRef, useState } from 'react'
import { keyCheckin, listCheckinEvents, lookup, manualCheckin, scanPayload, KEY_REASONS } from '../../api/checkin'
import type { Card, CheckinEvent, KeyReason, ScanResult } from '../../api/checkin'
import { can } from '../../auth/capabilities'
import { SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { ScanOrEnter } from '../../components/scanner/ScanOrEnter'
import type { ScanSource } from '../../components/scanner/ScanOrEnter'
import { ErrorState, Loading } from '../../components/states/States'
import { useApiForm } from '../../hooks/useApiForm'
import { loadMessage } from '../events/eventShared'

// Slice 4.6e plan section 11: the check-in desk (FR-API-31a, FR-API-31b). Mobile first. A camera value goes to
// `scan`; a typed ID goes to `lookup`, shows the card, then "Check in" (a key reason, every role) or "Manual
// check-in" (a reason, Admin and Coordinator). The QR payload is a request value only: never kept in state,
// never logged, never shown. The chosen event is kept in the page only: the portal keeps nothing in web storage (A-5). Hiding a control is a convenience; the backend enforces every rule.

export const REASON_WORDS: Record<string, string> = {
  UNPAID: 'Not paid yet',
  AWAITING_TEAM_CONFIRMATION: 'The team is not confirmed yet',
  CANCELLED: 'Registration cancelled',
  VOID: 'Registration void',
  WRONG_EVENT: 'This QR code is for another event',
  QR_INVALID: 'This QR code is not valid',
  NOT_REGISTERED: 'Not registered for this event',
  ACCOUNT_RESTRICTED: 'The account is restricted',
  ROSTER_NOT_LOCKED: "The team's roster is not locked yet",
}
export const KEY_REASON_LABELS: Record<KeyReason, string> = {
  CAMERA_UNAVAILABLE: 'The camera is not available',
  QR_UNREADABLE: 'The QR code cannot be read',
  NO_QR_PRESENTED: 'No QR code was shown',
}

export function Checkin() {
  return <NavGate path="/checkin">{(role) => <Desk mayManual={can(role, 'RECORD_MANUAL_CHECKIN')} />}</NavGate>
}

type Load = { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; events: CheckinEvent[] }

function Desk({ mayManual }: { mayManual: boolean }) {
  const [load, setLoad] = useState<Load>({ kind: 'loading' })
  const [eventId, setEventId] = useState<string>('')
  const [result, setResult] = useState<ScanResult | null>(null)
  const [pending, setPending] = useState<Card | null>(null)
  const form = useApiForm(['payload', 'key', 'key_reason', 'registration', 'reason', 'event_id'])
  const resultRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let cancelled = false
    listCheckinEvents()
      .then((r) => {
        if (cancelled) return
        setLoad({ kind: 'ready', events: r.results })
        setEventId((current) => (r.results.some((e) => String(e.event_id) === current) ? current : r.results[0] ? String(r.results[0].event_id) : ''))
      })
      .catch((error: unknown) => !cancelled && setLoad({ kind: 'error', message: loadMessage(error).message }))
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    if (result !== null) resultRef.current?.focus()
  }, [result])

  if (load.kind === 'loading') return <Loading />
  if (load.kind === 'error') return <ErrorState message={load.message} />
  const id = Number(eventId)

  function reset() {
    setResult(null)
    setPending(null)
    form.clearErrors()
  }

  async function onValue(value: string, source: ScanSource) {
    reset()
    if (!id) return
    await form.run(async () => {
      if (source === 'camera') {
        setResult(await scanPayload(id, value)) // the payload leaves this function with the request
      } else {
        const found = await lookup(id, value)
        if (found.card === null) setResult(found)
        else setPending(found.card)
      }
    })
  }

  async function checkIn(registration: string, keyReason: KeyReason) {
    const ok = await form.run(async () => setResult(await keyCheckin(id, registration, keyReason)))
    if (ok) setPending(null)
  }
  async function manual(registration: string, reason: string) {
    const ok = await form.run(async () => setResult(await manualCheckin(id, registration, reason)))
    if (ok) setPending(null)
  }

  return (
    <>
      <PageHeading>Check-in</PageHeading>
      {load.events.length === 0 ? (
        <p>You have no event open for check-in.</p>
      ) : (
        <>
          <SelectField
            id="checkin-event"
            label="Event"
            value={eventId}
            onChange={(v) => {
              setEventId(v)
              reset()
            }}
            options={load.events.map((e) => ({ value: String(e.event_id), label: e.title }))}
          />
          <ScanOrEnter onValue={(v, s) => void onValue(v, s)} />
          <FormError message={form.formError} />
          <RetryAfter message={form.retry.message} wait={form.retry.wait} />
          {pending !== null && (
            <Pending card={pending} mayManual={mayManual} busy={form.disabled} errors={form.fieldErrors} onKey={checkIn} onManual={manual} onCancel={reset} />
          )}
          {result !== null && <ResultPanel result={result} panelRef={resultRef} onNext={reset} />}
        </>
      )}
    </>
  )
}

export function CardView({ card }: { card: Card }) {
  return (
    <dl>
      <dt>Name</dt>
      <dd>{card.name}</dd>
      <dt>Unique User ID</dt>
      <dd>{card.unique_user_id ?? 'None'}</dd>
      <dt>Event</dt>
      <dd>{card.event.title}</dd>
      <dt>Registration</dt>
      <dd>
        {card.registration.ref} ({card.registration.state})
      </dd>
      {card.account_flag !== null && (
        <>
          <dt>Account</dt>
          <dd className="badge badge-warn">{card.account_flag}</dd>
        </>
      )}
      {card.team !== null && (
        <>
          <dt>Team</dt>
          <dd>
            {card.team.name}: {card.team.members.map((m) => `${m.name} (${m.unique_user_id ?? 'no ID'})`).join(', ')}
          </dd>
        </>
      )}
    </dl>
  )
}

function ResultPanel({ result, panelRef, onNext }: { result: ScanResult; panelRef: React.RefObject<HTMLDivElement | null>; onNext: () => void }) {
  const refused = result.outcome === 'REFUSED' || result.outcome === null
  const headline =
    result.outcome === 'CHECKED_IN'
      ? 'Checked in'
      : result.outcome === 'ALREADY_CHECKED_IN'
        ? 'Already checked in'
        : (REASON_WORDS[result.reason ?? ''] ?? 'Refused')
  const tone = result.outcome === 'CHECKED_IN' ? 'ok' : result.outcome === 'ALREADY_CHECKED_IN' ? 'warn' : 'bad'
  const was = result.card?.attendance
  return (
    <div ref={panelRef} tabIndex={-1} role={refused ? 'alert' : 'status'} className={`checkin-result checkin-${tone}`}>
      <h2>{headline}</h2>
      {result.card !== null && <CardView card={result.card} />}
      {was ? (
        <p>
          First checked in {new Date(was.attended_at).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })} by {was.staff_name} ({was.method}).
        </p>
      ) : null}
      <button type="button" onClick={onNext}>
        Scan next
      </button>
    </div>
  )
}

function Pending({
  card,
  mayManual,
  busy,
  errors,
  onKey,
  onManual,
  onCancel,
}: {
  card: Card
  mayManual: boolean
  busy: boolean
  errors: Record<string, string>
  onKey: (registration: string, reason: KeyReason) => void
  onManual: (registration: string, reason: string) => void
  onCancel: () => void
}) {
  const [keyReason, setKeyReason] = useState<KeyReason>('CAMERA_UNAVAILABLE')
  const [reason, setReason] = useState('')
  const ref = card.registration.ref
  return (
    <section aria-label="Participant">
      <h2>Participant</h2>
      <CardView card={card} />
      <SelectField
        id="key-reason"
        label="Why was the QR code not scanned?"
        value={keyReason}
        onChange={(v) => setKeyReason(v as KeyReason)}
        options={KEY_REASONS.map((r) => ({ value: r, label: KEY_REASON_LABELS[r] }))}
        error={errors.key_reason}
      />
      <button type="button" disabled={busy} onClick={() => onKey(ref, keyReason)}>
        Check in
      </button>{' '}
      <button type="button" onClick={onCancel}>
        Cancel
      </button>
      {mayManual && (
        <>
          <h3>Manual check-in</h3>
          <ReasonField id="manual-reason" label="Reason for a manual check-in" value={reason} onChange={setReason} error={errors.reason} lead="Required." />
          <button type="button" disabled={busy} onClick={() => onManual(ref, reason)}>
            Manual check-in
          </button>
        </>
      )}
    </section>
  )
}

