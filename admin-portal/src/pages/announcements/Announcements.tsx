import { useState } from 'react'
import { Link } from 'react-router'
import { listAnnouncements, SEVERITIES, STATES } from '../../api/announcements'
import type { Announcement } from '../../api/announcements'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { SelectField } from '../../components/Field'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { Pagination } from '../../components/Pagination'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { useLoad } from '../../hooks/useLoad'
import { SEVERITY_LABEL, SeverityChip, STATE_LABEL, StateChip } from './shared'

// Slice 4.7b1 (plan section 14): "Announcements", the Admin's list. MANAGE_ANNOUNCEMENTS is Admin only; the
// navigation gate shows "No access" to any other role and no request is made.

const PAGE_SIZE = 25

export function Announcements() {
  return <NavGate path="/announcements">{() => <AnnouncementList />}</NavGate>
}

function AnnouncementList() {
  const [state, setState] = useState('')
  const [severity, setSeverity] = useState('')
  const [page, setPage] = useState(1)
  const { state: load, reload } = useLoad(
    () => listAnnouncements({ state, severity, page, page_size: PAGE_SIZE }),
    [state, severity, page],
  )
  const changed = (apply: () => void) => {
    setPage(1)
    apply()
  }
  return (
    <>
      <PageHeading>Announcements</PageHeading>
      <p>Announcements shown on the public site and each participant's dashboard. An announcement can also be sent once by email to every active participant, or to participants with a confirmed registration for an event.</p>
      <p>
        <Link to="/announcements/new" className="tap-link">
          Create an announcement
        </Link>
      </p>
      <form aria-label="Filter announcements" onSubmit={(e) => e.preventDefault()}>
        <SelectField
          id="an-filter-state"
          label="State"
          value={state}
          onChange={(v) => changed(() => setState(v))}
          options={[{ value: '', label: 'All states' }, ...STATES.map((s) => ({ value: s, label: STATE_LABEL[s] }))]}
        />
        <SelectField
          id="an-filter-severity"
          label="Severity"
          value={severity}
          onChange={(v) => changed(() => setSeverity(v))}
          options={[{ value: '', label: 'All severities' }, ...SEVERITIES.map((s) => ({ value: s, label: SEVERITY_LABEL[s] }))]}
        />
      </form>
      {load.kind === 'loading' && <Loading />}
      {load.kind === 'error' && <ErrorState message={load.message} onRetry={load.noAccess ? undefined : () => reload({ quiet: false })} />}
      {load.kind === 'ready' && load.data.results.length === 0 && <Empty>No announcements to show.</Empty>}
      {load.kind === 'ready' && load.data.results.length > 0 && (
        <>
          <DataTable<Announcement>
            caption="Announcements"
            rowKey={(r) => r.id}
            rows={load.data.results}
            columns={[
              { header: 'Announcement', cell: (r) => <Link to={`/announcements/${r.id}`} aria-label={`Open announcement ${r.id}`}>{r.id}</Link> },
              { header: 'Title', cell: (r) => r.title },
              { header: 'State', cell: (r) => <StateChip state={r.state} /> },
              { header: 'Severity', cell: (r) => <SeverityChip severity={r.severity} /> },
              { header: 'Event', cell: (r) => (r.event === null ? 'All' : r.event.title) },
              { header: 'Published', cell: (r) => (r.published_at === null ? '—' : formatInstant(r.published_at)) },
              { header: 'Email', cell: (r) => (r.email === null ? 'No' : `${r.email.sent} of ${r.email.recipients} sent`) },
            ]}
          />
          <Pagination page={page} pageSize={PAGE_SIZE} count={load.data.count} onPage={setPage} />
        </>
      )}
    </>
  )
}
