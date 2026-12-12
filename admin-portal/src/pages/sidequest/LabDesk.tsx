import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router'
import { ApiError } from '../../api/errors'
import { checkIn, finishAttempt, keyFrom, listSessions, lookup, newKey, startAttempt, listTerminals } from '../../api/sidequest'
import type { AttemptView, Card } from '../../api/sidequest'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { useLoad } from '../../hooks/useLoad'
import { limitName, useAction } from './shared'

// Slice 4.8a (plan A.8): the lab desk, mobile first (360 px). A session picker, a lookup by SAP ID or Unique User
// ID (manual entry is always available, FR-API-31b; the camera button arrives with the QR check-in, CP-Q), the
// FR-SQ-14 card with a refusal banner, check-in, then terminal, tier and handle and a Start button. A refusal
// names its reason or the limit and never a name (SQ-8). Every value shown comes from the server.

export function LabDesk() {
  return <NavGate path="/sidequest">{() => <Desk />}</NavGate>
}

function Desk() {
  const sessions = useLoad(listSessions, [])
  const [session, setSession] = useState('')
  return (
    <>
      <PageHeading>Lab desk</PageHeading>
      {sessions.state.kind === 'loading' && <Loading />}
      {sessions.state.kind === 'error' && <ErrorState message={sessions.state.message} onRetry={() => sessions.reload({ quiet: false })} />}
      {sessions.state.kind === 'ready' && sessions.state.data.length === 0 && (
        <Empty>No lab session is open for you. Ask an Admin for a Proctor grant for the session.</Empty>
      )}
      {sessions.state.kind === 'ready' && sessions.state.data.length > 0 && (
        <>
          <SelectField
            id="sq-session"
            label="Lab session"
            value={session}
            onChange={setSession}
            options={[{ value: '', label: 'Choose a session' }, ...sessions.state.data.map((s) => ({ value: s.ref, label: `${s.label} (day ${s.day_number})` }))]}
          />
          {session !== '' && <Check session={session} />}
          {session !== '' && (
            <p>
              <Link to={`/sidequest/board/${session}`} className="tap-link">
                Open the terminal board
              </Link>
            </p>
          )}
        </>
      )}
    </>
  )
}

function Check({ session }: { session: string }) {
  const [text, setText] = useState('')
  const [card, setCard] = useState<Card | null>(null)
  const [checkinRef, setCheckinRef] = useState<string | null>(null)
  const [banner, setBanner] = useState<string | null>(null)
  const find = useAction()

  function refusal(error: unknown): string {
    if (error instanceof ApiError && error.status === 409) return error.message
    if (error instanceof ApiError && error.status === 429) return 'Too many lookups. Wait a moment and try again.'
    return error instanceof ApiError ? error.message : 'Something went wrong. Try again.'
  }

  async function submit(event: FormEvent, doCheckIn: boolean) {
    event.preventDefault()
    setBanner(null)
    setCard(null)
    setCheckinRef(null)
    const key = keyFrom(text)
    const ok = await find.run(async () => {
      try {
        if (doCheckIn) {
          const done = await checkIn(session, key)
          setCard(done.card)
          setCheckinRef(done.checkin.ref)
        } else {
          setCard((await lookup(session, key)).card)
        }
      } catch (error) {
        setBanner(refusal(error))
        throw error
      }
    })
    if (!ok) return
  }

  return (
    <>
      <form aria-label="Find a participant" onSubmit={(e) => void submit(e, false)}>
        <Field id="sq-key" label="SAP ID or Unique User ID" value={text} onChange={setText} autoComplete="off" hint="Type it in. One participant at a time." />
        <button type="submit" disabled={find.busy || text.trim() === ''}>
          Look up
        </button>{' '}
        <button type="button" disabled={find.busy || text.trim() === ''} onClick={(e) => void submit(e as unknown as FormEvent, true)}>
          Check in
        </button>
      </form>
      {banner !== null && (
        <p role="alert" className="form-error">
          Refused: {banner}
        </p>
      )}
      {card !== null && <CardView card={card} />}
      {card !== null && checkinRef !== null && <StartForm card={card} checkin={checkinRef} />}
    </>
  )
}

function CardView({ card }: { card: Card }) {
  return (
    <section aria-label="Participant">
      <h2>{card.name}</h2>
      <dl>
        <dt>Unique User ID</dt>
        <dd>{card.unique_user_id}</dd>
        {card.sap_id !== null && (
          <>
            <dt>SAP ID</dt>
            <dd>{card.sap_id}</dd>
          </>
        )}
        <dt>Registration</dt>
        <dd>{card.registration.state}</dd>
        <dt>Eligibility</dt>
        <dd>{card.eligibility.eligible ? 'Eligible' : 'Not eligible'}</dd>
        <dt>Attempts used today</dt>
        <dd>{card.attempts.used_today}</dd>
        <dt>Attempts remaining</dt>
        <dd>{card.attempts.remaining === null ? 'Not known today' : card.attempts.remaining}</dd>
        <dt>Lab</dt>
        <dd>{card.lab_open ? 'Open now' : 'Closed now'}</dd>
        <dt>Review</dt>
        <dd>
          {card.restrictions.under_review_attempts} under review, {card.restrictions.flagged_attempts} flagged
        </dd>
      </dl>
      {card.attempts.limit_reached && <p role="alert" className="form-error">Limit reached: {limitName(card.attempts.limit)}.</p>}
      <ul aria-label="Tiers">
        {card.tiers.map((t) => (
          <li key={t.code}>
            {t.label}: {t.attempted_today ? 'attempted today' : 'not attempted today'}
            {t.remaining !== null ? `, ${t.remaining} left` : ''}
          </li>
        ))}
      </ul>
    </section>
  )
}

function StartForm({ card, checkin }: { card: Card; checkin: string }) {
  const terminals = useLoad(() => listTerminals().catch(() => []), [])
  const [terminal, setTerminal] = useState('')
  const [tier, setTier] = useState('')
  const [handle, setHandle] = useState(card.external_handle ?? '')
  const [started, setStarted] = useState<AttemptView | null>(null)
  const [key] = useState(newKey)
  const start = useAction()
  const finish = useAction()
  const blocked = card.attempts.limit_reached
  const choices = terminals.state.kind === 'ready' ? terminals.state.data.filter((t) => t.status === 'AVAILABLE' && !t.occupied) : []

  async function submit(event: FormEvent) {
    event.preventDefault()
    await start.run(async () => {
      const body: { checkin: string; terminal: string; tier: string; external_handle?: string } = { checkin, terminal, tier }
      if (handle.trim() !== '') body.external_handle = handle.trim()
      setStarted((await startAttempt(body, key)).attempt)
    })
  }

  if (started !== null) {
    return (
      <section aria-label="Attempt">
        <p role="status">
          Attempt {started.ref} is {started.state === 'STARTED' ? 'in progress' : 'finished'} on {started.terminal}.
        </p>
        {started.state === 'STARTED' && (
          <button type="button" disabled={finish.busy} onClick={() => void finish.run(async () => setStarted((await finishAttempt(started.ref)).attempt))}>
            Mark finished
          </button>
        )}
        <FormError message={finish.error} />
      </section>
    )
  }
  return (
    <form aria-label="Start an attempt" onSubmit={(e) => void submit(e)}>
      <SelectField
        id="sq-terminal"
        label="Terminal"
        value={terminal}
        onChange={setTerminal}
        options={[{ value: '', label: 'Choose a terminal' }, ...choices.map((t) => ({ value: t.code, label: t.code }))]}
      />
      <SelectField
        id="sq-tier"
        label="Tier"
        value={tier}
        onChange={setTier}
        options={[{ value: '', label: 'Choose a tier' }, ...card.tiers.map((t) => ({ value: t.code, label: t.label }))]}
      />
      <Field id="sq-handle" label="External platform handle" value={handle} onChange={setHandle} autoComplete="off" hint="Filled from the participant's saved handle; change it only if it is wrong." />
      <FormError message={start.error} />
      <button type="submit" disabled={start.busy || blocked || terminal === '' || tier === ''}>
        Start
      </button>
    </form>
  )
}
