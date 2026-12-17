import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { getRegistration, listEventRegistrations, REGISTRATION_STATES } from '../../api/registrations'
import type { RegistrationEventSummary, StaffRegistrationDetail, StaffRegistrationRow } from '../../api/registrations'
import { ApiError } from '../../api/errors'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { Dialog } from '../../components/Dialog'
import { Field, SelectField } from '../../components/Field'
import { Pagination } from '../../components/Pagination'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { EventScreen, loadMessage } from './eventShared'

// Slice 4.6a2 (plan section 22; ED-35, ED-C16): an event's registrations, read only. An Admin sees every event;
// an Event Coordinator only the events it is assigned to (the server answers 403 for any other, and its
// message is shown). The participant appears by name and Unique User ID only.

const PAGE_SIZE = 25
const STATE_TEXT: Record<string, string> = {
  PENDING_PAYMENT: 'Pending payment',
  PENDING_TEAM_CONFIRMATION: 'Pending team confirmation',
  CONFIRMED: 'Confirmed',
  CHECKED_IN: 'Checked in',
  CANCELLED: 'Cancelled',
  VOID: 'Void',
}
const stateText = (s: string) => STATE_TEXT[s] ?? s
const when = (iso: string | null) => (iso === null ? '—' : formatInstant(iso))

export function EventRegistrations() {
  return <EventScreen section="Registrations">{(ctx) => <Body eventId={ctx.event.id} />}</EventScreen>
}

type Load =
  | { kind: 'loading' }
  | { kind: 'error'; message: string; noAccess: boolean }
  | { kind: 'ready'; rows: StaffRegistrationRow[]; count: number; event: RegistrationEventSummary }

function Body({ eventId }: { eventId: number }) {
  const [state, setState] = useState('')
  const [q, setQ] = useState('')
  const [appliedQ, setAppliedQ] = useState('')
  const [page, setPage] = useState(1)
  const [load, setLoad] = useState<Load>({ kind: 'loading' })
  const [pending, setPending] = useState(false)
  const [reload, setReload] = useState(0)
  const [open, setOpen] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    setPending(true)
    listEventRegistrations(eventId, { state, q: appliedQ, page, page_size: PAGE_SIZE })
      .then((r) => {
        if (cancelled) return
        setPending(false)
        setLoad({ kind: 'ready', rows: r.results, count: r.count, event: r.event })
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setPending(false)
        if (error instanceof ApiError && error.code === 'NOT_FOUND' && page > 1) return setPage(1)
        setLoad({ kind: 'error', ...loadMessage(error) })
      })
    return () => {
      cancelled = true
    }
  }, [eventId, state, appliedQ, page, reload])

  function onSearch(e: FormEvent) {
    e.preventDefault()
    setPage(1)
    setAppliedQ(q.trim())
  }

  return (
    <>
      {load.kind === 'ready' && (
        <p>
          Taken {load.event.places_taken}, reserved {load.event.places_reserved}, remaining{' '}
          {load.event.places_remaining === null ? 'no limit' : load.event.places_remaining}
          {load.event.capacity_limit === null ? '' : ` (capacity ${load.event.capacity_limit})`}.
        </p>
      )}
      <form role="search" onSubmit={onSearch} noValidate>
        <Field id="registrations-q" label="Search by name or Unique User ID" type="search" value={q} onChange={setQ} autoComplete="off" />
        <button type="submit">Search</button>
      </form>
      <SelectField
        id="registrations-state"
        label="State"
        value={state}
        onChange={(v) => {
          setPage(1)
          setState(v)
        }}
        options={[{ value: '', label: 'All states' }, ...REGISTRATION_STATES.map((s) => ({ value: s, label: stateText(s) }))]}
      />
      {load.kind === 'loading' && <Loading />}
      {load.kind === 'error' && <ErrorState message={load.message} onRetry={load.noAccess ? undefined : () => setReload((n) => n + 1)} />}
      {load.kind === 'ready' && (
        <>
          {load.rows.length === 0 ? (
            <Empty>No registrations to show.</Empty>
          ) : (
            <DataTable<StaffRegistrationRow>
              caption="Registrations"
              rows={load.rows}
              rowKey={(r) => r.registration_id}
              busy={pending}
              columns={[
                { header: 'Participant', cell: (r) => r.participant.name },
                { header: 'Unique User ID', cell: (r) => r.participant.unique_user_id ?? '—' },
                { header: 'State', cell: (r) => stateText(r.state) },
                { header: 'Option', cell: (r) => r.option ?? '—' },
                { header: 'Registered', cell: (r) => when(r.created_at) },
                {
                  header: 'Details',
                  cell: (r) => (
                    <button type="button" className="button-secondary" aria-label={`Details for ${r.participant.name}`} onClick={() => setOpen(r.registration_id)}>
                      Details
                    </button>
                  ),
                },
              ]}
            />
          )}
          <Pagination page={page} pageSize={PAGE_SIZE} count={load.count} busy={pending} onPage={setPage} />
        </>
      )}
      <Dialog open={open !== null} title="Registration" onClose={() => setOpen(null)}>
        {open !== null && <Detail refId={open} />}
      </Dialog>
    </>
  )
}

type DetailLoad = { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; detail: StaffRegistrationDetail }

function Detail({ refId }: { refId: string }) {
  const [load, setLoad] = useState<DetailLoad>({ kind: 'loading' })
  useEffect(() => {
    let cancelled = false
    getRegistration(refId)
      .then((detail) => !cancelled && setLoad({ kind: 'ready', detail }))
      .catch((error: unknown) => !cancelled && setLoad({ kind: 'error', message: loadMessage(error).message }))
    return () => {
      cancelled = true
    }
  }, [refId])
  if (load.kind === 'loading') return <Loading />
  if (load.kind === 'error') return <ErrorState message={load.message} />
  const d = load.detail
  return (
    <dl>
      <dt>Participant</dt>
      <dd>
        {d.participant.name} ({d.participant.unique_user_id ?? 'no Unique User ID'})
      </dd>
      <dt>Reference</dt>
      <dd>{d.registration_id}</dd>
      <dt>Event</dt>
      <dd>{d.event.title}</dd>
      <dt>State</dt>
      <dd>
        {stateText(d.state)}
        {d.void_reason !== null && ` (${d.void_reason})`}
      </dd>
      <dt>Option</dt>
      <dd>{d.option ?? '—'}</dd>
      <dt>Fee (paise)</dt>
      <dd>{d.fee_amount}</dd>
      <dt>Registered</dt>
      <dd>{when(d.created_at)}</dd>
      <dt>Paid</dt>
      <dd>{d.is_paid ? when(d.paid_at) : 'Not paid'}</dd>
      <dt>Order</dt>
      <dd>
        {d.order.state}
      </dd>
      <dt>Payment</dt>
      <dd>{d.order.payment === null ? 'None started' : [d.order.payment.payment_id, d.order.payment.state].filter(Boolean).join(', ')}</dd>
      <dt>Order history</dt>
      <dd>
        <ol>
          {d.order.state_history.map((h) => (
            <li key={h.to}>
              {h.from ?? 'Start'} to {h.to}, {when(h.at)}
            </li>
          ))}
        </ol>
      </dd>
    </dl>
  )
}
