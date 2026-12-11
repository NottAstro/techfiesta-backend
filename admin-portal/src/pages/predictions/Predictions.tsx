import { useState } from 'react'
import { Link } from 'react-router'
import { listMarkets } from '../../api/predictions'
import type { MarketRow } from '../../api/predictions'
import { MARKET_STATES } from '../../api/predictions'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { SelectField } from '../../components/Field'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { Pagination } from '../../components/Pagination'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { useLoad } from '../../hooks/useLoad'
import { STATE_LABEL, StateBadge, useEventOptions } from './shared'

// Slice 4.10 (plan section 12): "Predictions", the Admin's market list. MANAGE_PREDICTIONS is Admin only; the
// navigation gate shows "No access" to any other role and no request is made (AT-PRD-13).

const PAGE_SIZE = 25

export function Predictions() {
  return <NavGate path="/predictions">{() => <MarketList />}</NavGate>
}

function MarketList() {
  const [state, setState] = useState('')
  const [event, setEvent] = useState('')
  const [unresolved, setUnresolved] = useState(false)
  const [page, setPage] = useState(1)
  const options = useEventOptions()
  const { state: load, reload } = useLoad(
    () => listMarkets({ state, event, unresolved, page, page_size: PAGE_SIZE }),
    [state, event, unresolved, page],
  )
  const changed = (apply: () => void) => {
    setPage(1)
    apply()
  }

  return (
    <>
      <PageHeading>Predictions</PageHeading>
      <p>Prediction markets for the festival's events. Participants stake coins on an outcome; coin amounts and totals are those the server reports.</p>
      <p>
        <Link to="/predictions/new" className="tap-link">
          Create a market
        </Link>
      </p>
      <form aria-label="Filter markets" onSubmit={(e) => e.preventDefault()}>
        <SelectField
          id="pm-filter-state"
          label="State"
          value={state}
          onChange={(v) => changed(() => setState(v))}
          options={[{ value: '', label: 'All states' }, ...MARKET_STATES.map((s) => ({ value: s, label: STATE_LABEL[s] }))]}
        />
        <SelectField
          id="pm-filter-event"
          label="Event"
          value={event}
          onChange={(v) => changed(() => setEvent(v))}
          options={[{ value: '', label: 'All events' }, ...(options.events ?? []).map((e) => ({ value: String(e.id), label: `${e.title} (${e.ref})` }))]}
        />
        {options.failed && <p className="hint">The event list could not be loaded, so the event filter is unavailable.</p>}
        <div className="field">
          <label htmlFor="pm-filter-unresolved">
            <input id="pm-filter-unresolved" type="checkbox" checked={unresolved} onChange={(e) => changed(() => setUnresolved(e.target.checked))} /> Unresolved only
          </label>
          <p className="hint">Markets not yet settled or voided.</p>
        </div>
      </form>
      {load.kind === 'loading' && <Loading />}
      {load.kind === 'error' && <ErrorState message={load.message} onRetry={load.noAccess ? undefined : () => reload({ quiet: false })} />}
      {load.kind === 'ready' && load.data.results.length === 0 && <Empty>No markets to show.</Empty>}
      {load.kind === 'ready' && load.data.results.length > 0 && (
        <>
          <DataTable<MarketRow>
            caption="Prediction markets"
            rowKey={(r) => r.id}
            rows={load.data.results}
            columns={[
              { header: 'Market', cell: (r) => <Link to={`/predictions/${r.id}`} aria-label={`Open market ${r.id}`}>{r.id}</Link> },
              { header: 'Question', cell: (r) => r.question },
              { header: 'Event', cell: (r) => `${r.event.title} (${r.event.ref})` },
              { header: 'State', cell: (r) => <StateBadge state={r.state} /> },
              {
                header: 'Window',
                cell: (r) => (
                  <span>
                    {formatInstant(r.opens_at)}
                    <br />
                    to {formatInstant(r.closes_at)}
                  </span>
                ),
              },
              { header: 'Stakes', cell: (r) => `${r.progress.stakes} placed, ${r.progress.active} active` },
              { header: 'Resolution', cell: (r) => (r.resolution === 'OUTCOME' ? 'Settled to an outcome' : r.resolution === 'VOID' ? 'Voided' : '—') },
            ]}
          />
          <Pagination page={page} pageSize={PAGE_SIZE} count={load.data.count} onPage={setPage} />
        </>
      )}
    </>
  )
}
