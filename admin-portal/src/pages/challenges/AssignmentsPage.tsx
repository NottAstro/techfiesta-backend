import { useState } from 'react'
import { useSearchParams } from 'react-router'
import { listAssignments } from '../../api/challenges'
import type { AssignmentFilters, AssignmentSummary } from '../../api/challenges'
import { can } from '../../auth/capabilities'
import { DataTable } from '../../components/DataTable'
import { Field, SelectField } from '../../components/Field'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { Pagination } from '../../components/Pagination'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { useLoad } from '../../hooks/useLoad'
import { useDebounced } from '../sidequest/shared'
import { AssignmentPanel } from './AssignmentPanel'

const STATES = ['ASSIGNED', 'PAYMENT_PENDING', 'COMPLETION_PENDING', 'UNDER_REVIEW', 'COMPLETED', 'REWARDED', 'REJECTED', 'EXPIRED', 'FAILED']
const PAGE_SIZE = 50

function Gate({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <NavGate path="/sidequest">
      {(role) =>
        can(role, 'VIEW_CHALLENGE_ASSIGNMENTS') || can(role, 'VERIFY_CHALLENGES') ? (
          <>{children}</>
        ) : (
          <>
            <PageHeading>{title}</PageHeading>
            <p>You do not have permission to see challenge assignments.</p>
          </>
        )
      }
    </NavGate>
  )
}

function Table({ filters, onPage }: { filters: AssignmentFilters; onPage: (page: number) => void }) {
  const key = JSON.stringify(filters)
  const loaded = useLoad(() => listAssignments(filters), [key])
  const [open, setOpen] = useState<string | null>(null)
  if (loaded.state.kind === 'loading') return <Loading />
  if (loaded.state.kind === 'error') return <ErrorState message={loaded.state.message} onRetry={() => loaded.reload({ quiet: false })} />
  const { results, count, counts } = loaded.state.data
  const totals = (found: Record<string, number>) =>
    Object.entries(found)
      .map(([name, total]) => `${name} ${total}`)
      .join(', ') || 'none'
  return (
    <>
      <p>States: {totals(counts.states)}</p>
      {counts.skipped !== undefined && <p>Not assigned: {totals(counts.skipped)}</p>}
      {results.length === 0 ? (
        <Empty>No assignments match.</Empty>
      ) : (
        <>
          <DataTable<AssignmentSummary>
            caption="Challenge assignments"
            rows={results}
            rowKey={(row) => row.ref}
            columns={[
              { header: 'Day', cell: (row) => row.festival_day },
              { header: 'Participant', cell: (row) => row.participant ?? '' },
              { header: 'Challenge', cell: (row) => row.name },
              { header: 'State', cell: (row) => row.state },
              { header: 'Complete by', cell: (row) => row.completion_deadline },
              { header: 'Attention', cell: (row) => (row.reward_blocked_reason ? 'Reward blocked' : row.sweep_deferred_at !== null ? 'Deadline held' : '') },
              {
                header: 'Open',
                cell: (row) => (
                  <button type="button" onClick={() => setOpen(row.ref)}>
                    Open {row.ref}
                  </button>
                ),
              },
            ]}
          />
          <Pagination page={filters.page ?? 1} pageSize={PAGE_SIZE} count={count} onPage={onPage} />
        </>
      )}
      {open !== null && <AssignmentPanel key={open} assignmentRef={open} onDecided={() => loaded.reload()} />}
    </>
  )
}

function Monitor() {
  // A dashboard figure links here with `?state=` (FR-ANL-3); anything else is ignored.
  const [params] = useSearchParams()
  const [state, setState] = useState(() => STATES.find((s) => s === params.get('state')) ?? '')
  const [day, setDay] = useState('')
  const [participant, setParticipant] = useState('')
  const [only, setOnly] = useState('')
  const [page, setPage] = useState(1)
  const typed = useDebounced(participant.trim(), 300)
  const set = (change: (value: string) => void) => (value: string) => {
    change(value)
    setPage(1)
  }
  const filters: AssignmentFilters = {
    state,
    day: /^\d{1,3}$/.test(day.trim()) ? day.trim() : '',
    participant: typed,
    blocked: only === 'blocked',
    deferred: only === 'deferred',
    page,
  }
  return (
    <>
      <PageHeading>Challenge assignments</PageHeading>
      <form aria-label="Filters" onSubmit={(e) => e.preventDefault()}>
        <SelectField id="assignment-state" label="State" value={state} onChange={set(setState)} options={[{ value: '', label: 'All states' }, ...STATES.map((s) => ({ value: s, label: s }))]} />
        <Field id="assignment-day" label="Festival day" value={day} onChange={set(setDay)} inputMode="numeric" />
        <Field id="assignment-participant" label="Participant ID" value={participant} onChange={set(setParticipant)} />
        <SelectField
          id="assignment-only"
          label="Needs attention"
          value={only}
          onChange={set(setOnly)}
          options={[
            { value: '', label: 'Everything' },
            { value: 'blocked', label: 'Blocked rewards' },
            { value: 'deferred', label: 'Deadline held for over 30 minutes' },
          ]}
        />
      </form>
      <Table filters={filters} onPage={setPage} />
    </>
  )
}

function Queue() {
  const [page, setPage] = useState(1)
  return (
    <>
      <PageHeading>Challenge evidence review</PageHeading>
      <Table filters={{ state: 'UNDER_REVIEW', page }} onPage={setPage} />
    </>
  )
}

export function ChallengeAssignmentsPage() {
  return (
    <Gate title="Challenge assignments">
      <Monitor />
    </Gate>
  )
}

export function ChallengeReviewPage() {
  return (
    <Gate title="Challenge evidence review">
      <Queue />
    </Gate>
  )
}
