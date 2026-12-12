import { useEffect, useState } from 'react'
import { getAttendance, METHODS } from '../../api/checkin'
import type { AttendancePage, Method } from '../../api/checkin'
import { can } from '../../auth/capabilities'
import { DataTable } from '../../components/DataTable'
import { Pagination } from '../../components/Pagination'
import { SelectField } from '../../components/Field'
import { ErrorState, Loading } from '../../components/states/States'
import { EventScreen, loadMessage } from './eventShared'
import type { EventContext } from './eventShared'

// Slice 4.6e plan section 11: the Attendance tab of an event (FR-REG-31, FR-REG-32). Admin and Coordinator.
// Counts and a list with a method filter; no export (4.14b).

export function EventAttendance() {
  return <EventScreen section="Attendance">{(ctx) => <Body ctx={ctx} />}</EventScreen>
}

const PAGE_SIZE = 50

function Body({ ctx }: { ctx: EventContext }) {
  const [method, setMethod] = useState<Method | ''>('')
  const [page, setPage] = useState(1)
  const [state, setState] = useState<{ kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; data: AttendancePage }>({ kind: 'loading' })

  useEffect(() => {
    if (!can(ctx.role, 'VIEW_ATTENDANCE')) return
    let cancelled = false
    getAttendance(ctx.event.id, method === '' ? undefined : method, page)
      .then((data) => !cancelled && setState({ kind: 'ready', data }))
      .catch((error: unknown) => !cancelled && setState({ kind: 'error', message: loadMessage(error).message }))
    return () => {
      cancelled = true
    }
  }, [ctx.event.id, ctx.role, method, page])

  if (!can(ctx.role, 'VIEW_ATTENDANCE')) return <p>You do not have access to attendance.</p>
  if (state.kind === 'loading') return <Loading />
  if (state.kind === 'error') return <ErrorState message={state.message} />
  const { counts, results, count } = state.data
  return (
    <>
      <ul aria-label="Counts" className="inline-list">
        <li className="inline-item">Registered: {counts.registered}</li>
        <li className="inline-item">Paid: {counts.paid}</li>
        <li className="inline-item">Confirmed: {counts.confirmed}</li>
        <li className="inline-item">Checked in: {counts.checked_in}</li>
        <li className="inline-item">By QR: {counts.checked_in_by_method.QR}</li>
        <li className="inline-item">By key: {counts.checked_in_by_method.KEY}</li>
        <li className="inline-item">Manual: {counts.checked_in_by_method.MANUAL}</li>
      </ul>
      <SelectField
        id="attendance-method"
        label="Method"
        value={method}
        onChange={(v) => {
          setMethod(v as Method | '')
          setPage(1)
        }}
        options={[{ value: '', label: 'All' }, ...METHODS.map((m) => ({ value: m, label: m }))]}
      />
      {results.length === 0 ? (
        <p>Nobody has been checked in.</p>
      ) : (
        <DataTable
          caption="Attendance"
          rows={results}
          rowKey={(r) => r.ref}
          columns={[
            { header: 'Participant', cell: (r) => r.participant_name },
            { header: 'Unique User ID', cell: (r) => r.unique_user_id ?? '' },
            { header: 'Method', cell: (r) => r.method },
            { header: 'Time', cell: (r) => new Date(r.attended_at).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' }) },
            { header: 'Checked in by', cell: (r) => r.staff_name },
          ]}
        />
      )}
      <Pagination page={page} pageSize={PAGE_SIZE} count={count} onPage={setPage} />
    </>
  )
}
