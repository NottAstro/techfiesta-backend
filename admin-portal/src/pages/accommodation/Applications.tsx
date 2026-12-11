import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router'
import { APPLICATION_STATES, getAccommodationSettings, listApplications } from '../../api/accommodation'
import type { ApplicationPage, ApplicationQuery, CapacitySummary } from '../../api/accommodation'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { Field, SelectField } from '../../components/Field'
import { Pagination } from '../../components/Pagination'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { AccommodationShell, errorMessage, money, stateLabel } from './shared'

// FR-ACM-9, 15, 16: the Admin list. A person's gender is not a column here: it is shown on the detail page only.

const PAGE_SIZE = 25

export const PAYMENT_STATES = [
  { value: '', label: 'Any payment state' },
  { value: 'NONE', label: 'No payment started' },
  { value: 'INITIATED', label: 'Payment started' },
  { value: 'PENDING', label: 'Payment pending' },
  { value: 'SUCCESS', label: 'Payment received' },
  { value: 'FAILED', label: 'Payment failed' },
  { value: 'EXPIRED', label: 'Payment expired' },
  { value: 'CANCELLED', label: 'Payment cancelled' },
] as const

type Load = { kind: 'loading' } | { kind: 'error'; message: string; noAccess: boolean } | { kind: 'ready'; data: ApplicationPage }

export function Applications() {
  return (
    <AccommodationShell title="Booking applications">
      <ApplicationList />
    </AccommodationShell>
  )
}

function ApplicationList() {
  const [draft, setDraft] = useState({ q: '', state: '', payment_state: '' })
  const [applied, setApplied] = useState({ q: '', state: '', payment_state: '' })
  const [page, setPage] = useState(1)
  const [load, setLoad] = useState<Load>({ kind: 'loading' })
  const [pending, setPending] = useState(false)
  const [quiet, setQuiet] = useState(false)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let cancelled = false
    if (!quiet) setLoad({ kind: 'loading' })
    setPending(true)
    const query: ApplicationQuery = { page, page_size: PAGE_SIZE, q: applied.q, state: applied.state, payment_state: applied.payment_state }
    listApplications(query)
      .then((data) => {
        if (cancelled) return
        setPending(false)
        setLoad({ kind: 'ready', data })
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setPending(false)
        setLoad({ kind: 'error', ...errorMessage(error) })
      })
    return () => {
      cancelled = true
    }
    // `quiet` only says how to show a reload; it must not trigger one.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [page, applied, attempt])

  function onSearch(event: FormEvent) {
    event.preventDefault()
    setQuiet(false)
    setPage(1)
    setApplied({ q: draft.q.trim(), state: draft.state, payment_state: draft.payment_state })
  }

  return (
    <>
      <Capacity summary={load.kind === 'ready' ? load.data.capacity : undefined} listed={load.kind === 'ready'} />
      <form onSubmit={onSearch} role="search" aria-label="Find applications">
        <Field id="acm-search" label="Search" value={draft.q} onChange={(v) => setDraft((s) => ({ ...s, q: v }))} autoComplete="off" hint="Name, Unique User ID, email or booking reference." />
        <SelectField
          id="acm-state"
          label="Application state"
          value={draft.state}
          onChange={(v) => setDraft((s) => ({ ...s, state: v }))}
          options={[{ value: '', label: 'Any state' }, ...APPLICATION_STATES.map((s) => ({ value: s, label: stateLabel(s) }))]}
        />
        <SelectField id="acm-payment-state" label="Payment state" value={draft.payment_state} onChange={(v) => setDraft((s) => ({ ...s, payment_state: v }))} options={PAYMENT_STATES} />
        <p>
          <button type="submit">Search</button>
        </p>
      </form>
      {load.kind === 'loading' && <Loading />}
      {load.kind === 'error' && <ErrorState message={load.message} onRetry={load.noAccess ? undefined : () => { setQuiet(false); setAttempt((n) => n + 1) }} />}
      {load.kind === 'ready' && (
        <>
          {load.data.results.length === 0 ? (
            <Empty>No applications match.</Empty>
          ) : (
            <DataTable
              caption="Accommodation applications"
              rows={load.data.results}
              rowKey={(r) => r.ref}
              busy={pending}
              columns={[
                { header: 'Reference', cell: (r) => <Link to={`/accommodation/applications/${encodeURIComponent(r.ref)}`}>{r.ref}</Link> },
                { header: 'Applicant', cell: (r) => `${r.applicant.full_name}${r.applicant.unique_user_id ? ` (${r.applicant.unique_user_id})` : ''}` },
                { header: 'State', cell: (r) => stateLabel(r.state) },
                { header: 'People', cell: (r) => String(r.occupant_count) },
                { header: 'Dates', cell: (r) => `${r.arrival_date} to ${r.departure_date}` },
                { header: 'Amount', cell: (r) => money(r.total_paise) },
                { header: 'Submitted', cell: (r) => formatInstant(r.created_at) },
              ]}
            />
          )}
          <Pagination page={page} pageSize={PAGE_SIZE} count={load.data.count} busy={pending} onPage={(p) => { setQuiet(true); setPage(p) }} />
        </>
      )}
    </>
  )
}

/** Booked (paid or confirmed), held (unpaid, inside the hold) and free places. The list may carry the summary;
 *  otherwise the settings route supplies the held places and the capacity (the plan names no booked figure there). */
function Capacity({ summary, listed }: { summary: CapacitySummary | undefined; listed: boolean }) {
  const [fallback, setFallback] = useState<CapacitySummary | null>(null)
  const [failed, setFailed] = useState(false)
  const asked = useRef(false) // the settings route is read once, not on every page change
  useEffect(() => {
    if (!listed || summary !== undefined || asked.current) return
    asked.current = true
    getAccommodationSettings()
      .then((s) => setFallback({ capacity: s.capacity, booked: -1, held: s.places_held, free: null }))
      .catch(() => setFailed(true))
  }, [summary, listed])
  const c = summary ?? fallback
  if (c === null) return failed ? <p>Capacity could not be loaded.</p> : null
  return (
    <section aria-labelledby="acm-capacity-title">
      <h2 id="acm-capacity-title">Capacity</h2>
      <dl className="summary">
        <dt>Places in total</dt>
        <dd>{c.capacity === null ? 'No limit' : c.capacity}</dd>
        <dt>Booked</dt>
        <dd>{c.booked < 0 ? 'Not reported' : c.booked}</dd>
        <dt>{c.booked < 0 ? 'Held or booked' : 'Held'}</dt>
        <dd>{c.held}</dd>
        <dt>Free</dt>
        <dd>{c.booked < 0 ? '\u2014' : c.free === null ? 'No limit' : c.free}</dd>
      </dl>
    </section>
  )
}
