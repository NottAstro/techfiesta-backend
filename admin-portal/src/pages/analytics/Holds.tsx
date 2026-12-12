import { useState } from 'react'
import { HOLD_KINDS, getHolds } from '../../api/analytics'
import { DataTable } from '../../components/DataTable'
import { Body, ComputedAt, ReportShell, duration, number, useReport } from './shared'

function HoldsBody() {
  const [kind, setKind] = useState('')
  const [older, setOlder] = useState('')
  const [after, setAfter] = useState<number | undefined>(undefined)
  const filters = { kind: kind || undefined, older_than_minutes: older || undefined, after }
  const { state, retry } = useReport(() => getHolds(filters), [kind, older, after])
  return (
    <>
      <div role="group" aria-label="Filters">
        <label>
          Type{' '}
          <select value={kind} onChange={(e) => { setKind(e.target.value); setAfter(undefined) }}>
            <option value="">All</option>
            {HOLD_KINDS.map((k) => (
              <option key={k} value={k}>
                {k === 'PREDICTION' ? 'Prediction' : 'Redemption'}
              </option>
            ))}
          </select>
        </label>{' '}
        <label>
          Older than (minutes){' '}
          <input type="number" min={1} value={older} onChange={(e) => { setOlder(e.target.value); setAfter(undefined) }} />
        </label>
      </div>
      <Body state={state} retry={retry}>
        {(data) => (
          <>
            <ComputedAt at={data.computed_at} onRefresh={retry} />
            <p>
              {number(data.totals.count)} active holds, {number(data.totals.coins)} coins held. {number(data.unresolved_markets)} prediction
              markets are not yet settled or voided.
            </p>
            <DataTable
              caption="Hold totals by type and age"
              rows={data.totals.by_kind}
              rowKey={(t) => t.kind}
              columns={[
                { header: 'Type', cell: (t) => t.kind },
                { header: 'Holds', cell: (t) => number(t.count) },
                { header: 'Coins', cell: (t) => number(t.coins) },
                { header: 'Under 5 min', cell: (t) => number(t.age_buckets.lt_5_minutes ?? 0) },
                { header: '5 min to 1 h', cell: (t) => number(t.age_buckets['5_minutes_to_1_hour'] ?? 0) },
                { header: '1 h to 1 day', cell: (t) => number(t.age_buckets['1_hour_to_1_day'] ?? 0) },
                { header: 'Over 1 day', cell: (t) => number(t.age_buckets.over_1_day ?? 0) },
              ]}
            />
            {data.results.length === 0 ? (
              <p>No active holds.</p>
            ) : (
              <DataTable
                caption="Active holds, oldest first"
                rows={data.results}
                rowKey={(h) => h.ref}
                columns={[
                  { header: 'Hold', cell: (h) => h.ref },
                  { header: 'Type', cell: (h) => h.kind },
                  { header: 'Participant', cell: (h) => h.unique_user_id ?? '\u2014' },
                  { header: 'Coins', cell: (h) => number(h.amount) },
                  { header: 'Age', cell: (h) => duration(h.age_seconds) },
                  { header: 'Source', cell: (h) => h.source.ref ?? '\u2014' },
                ]}
              />
            )}
            {data.next_after !== null && (
              <button type="button" onClick={() => setAfter(data.next_after ?? undefined)}>
                Next 100
              </button>
            )}
          </>
        )}
      </Body>
    </>
  )
}

export function Holds() {
  return (
    <ReportShell title="Active holds">
      <HoldsBody />
    </ReportShell>
  )
}
