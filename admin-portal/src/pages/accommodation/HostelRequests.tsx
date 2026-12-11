import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import {
  ARRIVAL_LABEL,
  FOOD_LABEL,
  GENDER_LABEL,
  ROOM_LABEL,
  STATUS_LABEL,
  TRAVEL_LABEL,
  decideStay,
  listStays,
  showStayWelfare,
  staySummary,
} from '../../api/accommodation'
import type { HostelRequest, HostelWelfare, StayFilters, StayStatus, StaySummary } from '../../api/accommodation'
import { ApiError } from '../../api/errors'
import { presentError } from '../../api/messages'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { Dialog } from '../../components/Dialog'
import { Field, SelectField } from '../../components/Field'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { Pagination } from '../../components/Pagination'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { WelfareAccessForm } from './WelfareAccessForm'

// Hostel accommodation requests from the public site. Admin only (MANAGE_ACCOMMODATION).

const PAGE_SIZE = 25
const BLANK: StayFilters = { status: '', gender: '', room_type: '', q: '' }

type State =
  | { kind: 'loading' }
  | { kind: 'error'; message: string; noAccess: boolean }
  | { kind: 'ready'; rows: HostelRequest[]; count: number }

const dateText = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })

export function HostelRequests() {
  return <NavGate path="/accommodation">{() => <HostelRequestsPage />}</NavGate>
}

function HostelRequestsPage() {
  const [page, setPage] = useState(1)
  const [filters, setFilters] = useState<StayFilters>(BLANK)
  const [q, setQ] = useState('')
  const [state, setState] = useState<State>({ kind: 'loading' })
  const [summary, setSummary] = useState<StaySummary | null>(null)
  const [reload, setReload] = useState(0)
  const [pending, setPending] = useState(false)
  const [open, setOpen] = useState<HostelRequest | null>(null)
  const [toast, setToast] = useState('')

  useEffect(() => {
    let cancelled = false
    setPending(true)
    listStays(page, PAGE_SIZE, filters)
      .then((result) => {
        if (cancelled) return
        setPending(false)
        if (result.results.length === 0 && page > 1) return setPage(1)
        setState({ kind: 'ready', rows: result.results, count: result.count })
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setPending(false)
        if (!(error instanceof ApiError)) return setState({ kind: 'error', message: 'Something went wrong. Try again.', noAccess: false })
        const shown = presentError(error)
        setState({ kind: 'error', message: shown.action === 'no-access' ? error.message : shown.message, noAccess: shown.action === 'no-access' })
      })
    staySummary()
      .then((s) => { if (!cancelled) setSummary(s) })
      .catch(() => { if (!cancelled) setSummary(null) })
    return () => {
      cancelled = true
    }
  }, [page, filters, reload])

  const refetch = useCallback(() => setReload((n) => n + 1), [])

  function setFilter(key: keyof StayFilters, value: string) {
    setPage(1)
    setFilters((f) => ({ ...f, [key]: value }))
  }

  function onSearch(event: FormEvent) {
    event.preventDefault()
    setFilter('q', q.trim())
  }

  return (
    <>
      <PageHeading>Hostel requests</PageHeading>
      <p>Hostel accommodation requests sent from the festival site, oldest first. Approve, waitlist or decline each one; the participant sees the status and your note on their hostel page.</p>
      <Toast message={open === null ? toast : ''} />
      {summary && (
        <dl className="stay-summary" aria-label="Hostel request totals">
          <div><dt>All requests</dt><dd>{summary.total}</dd></div>
          <div><dt>Waiting for review</dt><dd>{summary.by_status.PENDING}</dd></div>
          <div><dt>Approved</dt><dd>{summary.by_status.APPROVED}</dd></div>
          <div><dt>Waitlisted</dt><dd>{summary.by_status.WAITLISTED}</dd></div>
          {summary.by_gender && <div><dt>Male · Female</dt><dd>{summary.by_gender.MALE} · {summary.by_gender.FEMALE}</dd></div>}
          <div><dt>AC · Non-AC</dt><dd>{summary.by_room_type.AC} · {summary.by_room_type.NON_AC}</dd></div>
        </dl>
      )}
      <SelectField
        id="stay-filter-status"
        label="Status"
        value={filters.status}
        onChange={(v) => setFilter('status', v)}
        options={[{ value: '', label: 'Any status' }, ...(Object.keys(STATUS_LABEL) as StayStatus[]).map((s) => ({ value: s, label: STATUS_LABEL[s] }))]}
      />
      <SelectField
        id="stay-filter-gender"
        label="Hostel"
        value={filters.gender}
        onChange={(v) => setFilter('gender', v)}
        options={[{ value: '', label: 'Both' }, { value: 'MALE', label: 'Male' }, { value: 'FEMALE', label: 'Female' }]}
      />
      <SelectField
        id="stay-filter-room"
        label="Room"
        value={filters.room_type}
        onChange={(v) => setFilter('room_type', v)}
        options={[{ value: '', label: 'AC and non-AC' }, { value: 'AC', label: 'AC' }, { value: 'NON_AC', label: 'Non-AC' }]}
      />
      <form onSubmit={onSearch} role="search" aria-label="Search hostel requests">
        <Field id="stay-search" label="Search by name, email, SAP ID, user ID or city" value={q} onChange={setQ} autoComplete="off" />
        <p>
          <button type="submit">Search</button>
        </p>
      </form>
      {state.kind === 'loading' && <Loading />}
      {state.kind === 'error' && <ErrorState message={state.message} onRetry={state.noAccess ? undefined : refetch} />}
      {state.kind === 'ready' && state.rows.length === 0 && <Empty>No hostel requests match.</Empty>}
      {state.kind === 'ready' && state.rows.length > 0 && (
        <>
          <DataTable<HostelRequest>
            busy={pending}
            caption="Hostel requests, oldest first"
            rowKey={(r) => r.id}
            rows={state.rows}
            columns={[
              { header: 'Name', cell: (r) => r.participant.name },
              { header: 'ID', cell: (r) => r.participant.sap_id || r.participant.unique_user_id || '—' },
              { header: 'College', cell: (r) => r.participant.campus || r.participant.institution || '—' },
              { header: 'Room', cell: (r) => ROOM_LABEL[r.room_type] ?? r.room_type },
              { header: 'Stay', cell: (r) => `${dateText(r.check_in)} – ${dateText(r.check_out)} (${r.nights} ${r.nights === 1 ? 'night' : 'nights'})` },
              { header: 'Food', cell: (r) => FOOD_LABEL[r.food] ?? r.food },
              { header: 'Status', cell: (r) => STATUS_LABEL[r.status] },
              {
                header: 'Actions',
                cell: (r) => (
                  <button type="button" aria-label={`Review: ${r.participant.name}`} onClick={() => setOpen(r)}>
                    Review
                  </button>
                ),
              },
            ]}
          />
          <Pagination page={page} pageSize={PAGE_SIZE} count={state.count} busy={pending} onPage={setPage} />
        </>
      )}
      <Dialog open={open !== null} title={open ? `Hostel request: ${open.participant.name}` : ''} onClose={() => setOpen(null)}>
        {open && (
          <Review
            request={open}
            onCancel={() => setOpen(null)}
            onDone={(status) => {
              setOpen(null)
              setToast('')
              window.setTimeout(() => setToast(`Marked ${STATUS_LABEL[status].toLowerCase()}.`), 50)
              refetch()
            }}
          />
        )}
      </Dialog>
    </>
  )
}

function Review({ request: r, onCancel, onDone }: { request: HostelRequest; onCancel: () => void; onDone: (s: StayStatus) => void }) {
  const [status, setStatus] = useState<StayStatus>(r.status === 'PENDING' ? 'APPROVED' : r.status)
  const [note, setNote] = useState(r.decision_note)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const p = r.participant

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (note.trim() === '') {
      setError('A note is required: say why you made this decision.')
      return
    }
    setBusy(true)
    setError('')
    try {
      await decideStay(r.id, status, note.trim())
      onDone(status)
    } catch (e) {
      setError(e instanceof ApiError ? presentError(e).message : 'Something went wrong. Try again.')
      setBusy(false)
    }
  }

  const rows: Array<[string, string]> = [
    ['Email', p.email],
    ['Mobile', p.mobile || '—'],
    ['SAP ID / User ID', p.sap_id || p.unique_user_id || '—'],
    ['College', [p.campus || p.institution, p.city].filter(Boolean).join(', ') || '—'],
    ['Programme', [p.programme, p.year_of_study && `Year ${p.year_of_study}`].filter(Boolean).join(' · ') || '—'],
    ['Room', `${ROOM_LABEL[r.room_type] ?? r.room_type} room`],
    ['Stay', `${dateText(r.check_in)} – ${dateText(r.check_out)} · ${r.nights} ${r.nights === 1 ? 'night' : 'nights'}`],
    ['Arrival', `${ARRIVAL_LABEL[r.arrival] ?? r.arrival} · ${TRAVEL_LABEL[r.travel_mode] ?? r.travel_mode} from ${r.travelling_from}`],
    ['Food', FOOD_LABEL[r.food] ?? r.food],
    ['Room with', r.roommates || 'No preference'],
    ['Sent', formatInstant(r.created_at)],
  ]
  if (r.decided_at) rows.push(['Last decision', `${STATUS_LABEL[r.status]} by ${r.decided_by ?? 'an Admin'}, ${formatInstant(r.decided_at)}`])

  return (
    <form onSubmit={submit} noValidate>
      <dl className="stay-detail">
        {rows.map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
      <WelfareBlock id={r.id} />
      <SelectField
        id="stay-decision"
        label="Decision"
        value={status}
        onChange={(v) => setStatus(v as StayStatus)}
        options={(Object.keys(STATUS_LABEL) as StayStatus[]).map((s) => ({ value: s, label: STATUS_LABEL[s] }))}
      />
      <Field id="stay-note" label="Note for the participant (required, e.g. hostel block and room)" value={note} onChange={setNote} multiline rows={3} hint="Required. At most 500 characters." />
      {error && <p className="field-error" role="alert">{error}</p>}
      <p>
        <button type="submit" disabled={busy}>{busy ? 'Saving…' : 'Save decision'}</button>{' '}
        <button type="button" className="button-secondary" onClick={onCancel} disabled={busy}>
          Cancel
        </button>
      </p>
    </form>
  )
}

/** Owner audit (CADO-05): gender, medical, accessibility and the emergency contact are not in the list. They are read
 *  on an explicit action with a stated purpose; each read is logged, answered uncached, and kept in state only. */
function WelfareBlock({ id }: { id: number }) {
  const [step, setStep] = useState<'hidden' | 'asking' | 'loading' | 'shown'>('hidden')
  const [data, setData] = useState<HostelWelfare | null>(null)
  const [problem, setProblem] = useState<{ message: string; fields: Record<string, string> } | null>(null)
  async function show(access: { purpose: 'EMERGENCY' | 'ACCOMMODATION_OPERATIONS'; note: string }) {
    setProblem(null)
    setStep('loading')
    try {
      setData(await showStayWelfare(id, access))
      setStep('shown')
    } catch (e) {
      setProblem(e instanceof ApiError ? { message: presentError(e).message, fields: e.errors } : { message: 'Something went wrong. Try again.', fields: {} })
      setStep('asking')
    }
  }
  return (
    <section aria-label="Welfare information">
      <h3>Welfare information</h3>
      {step === 'hidden' && (
        <p>
          <button type="button" className="button-secondary" onClick={() => setStep('asking')}>
            Show welfare information
          </button>
        </p>
      )}
      {step === 'asking' && (
        <WelfareAccessForm idPrefix={`stay-welfare-${id}`} submitLabel="Show" error={problem?.message ?? null} errors={problem?.fields ?? {}} onSubmit={(a) => void show(a)} onCancel={() => setStep('hidden')} />
      )}
      {step === 'loading' && <Loading label="Loading welfare information…" />}
      {step === 'shown' && data && (
        <>
          <dl className="stay-detail">
            {([
              ['Hostel', GENDER_LABEL[data.gender] ?? data.gender],
              ['Emergency contact', `${data.emergency_name} (${data.emergency_relation}) · ${data.emergency_phone}`],
              ['Medical', data.medical || 'None given'],
              ['Accessibility', data.accessibility || 'None given'],
            ] as Array<[string, string]>).map(([k, v]) => (
              <div key={k}>
                <dt>{k}</dt>
                <dd>{v}</dd>
              </div>
            ))}
          </dl>
          <p>
            <button type="button" className="button-secondary" onClick={() => { setData(null); setStep('hidden') }}>
              Hide welfare information
            </button>
          </p>
        </>
      )}
    </section>
  )
}
