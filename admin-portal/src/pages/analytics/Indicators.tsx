import { useState } from 'react'
import { INDICATOR_KINDS, getIndicators } from '../../api/analytics'
import type { IndicatorKind } from '../../api/analytics'
import { DataTable } from '../../components/DataTable'
import { Body, ComputedAt, DateRange, ReportShell, number, useReport } from './shared'

// One request per indicator, each with its own threshold (the server applies a threshold to one kind).

function Section({ kind, from, to }: { kind: IndicatorKind; from: string; to: string }) {
  const [threshold, setThreshold] = useState('')
  const { state, retry } = useReport(
    () => getIndicators({ kind, threshold: threshold || undefined, from: from || undefined, to: to || undefined }),
    [kind, threshold, from, to],
  )
  return (
    <Body state={state} retry={retry}>
      {(data) => {
        const result = data.results[0]
        if (result === undefined) return null
        return (
          <section aria-label={result.label}>
            <h2>{result.label}</h2>
            <ComputedAt at={data.computed_at} onRefresh={retry} />
            <label>
              {kind === 'proctor_outliers' ? 'Minimum attempts per rate' : `Threshold per ${result.period}`}{' '}
              <input type="number" min={1} aria-label={`Threshold for ${result.label}`} value={threshold} placeholder={String(result.default_threshold)} onChange={(e) => setThreshold(e.target.value)} />
            </label>{' '}
            <span>
              Default {result.default_threshold}. Applied {result.threshold}.
            </span>
            {result.status === 'NOT_AVAILABLE' ? (
              <p>Not available: its data does not exist yet.</p>
            ) : result.rows.length === 0 ? (
              <p>Nothing at or above the threshold.</p>
            ) : (
              <DataTable
                caption={`Rows for ${result.label}`}
                rows={result.rows}
                rowKey={(r) => `${r.unique_user_id ?? r.actor?.id}-${r.stall}-${r.period}`}
                columns={
                  kind === 'proctor_outliers'
                    ? [
                        { header: 'Staff member', cell: (r) => r.actor?.name ?? '\u2014' },
                        { header: 'Deviates in', cell: (r) => (r.deviates ?? []).map((d) => d.replace('_', ' ')).join(', ') },
                        { header: 'Period', cell: (r) => r.period },
                        { header: 'Attempts handled', cell: (r) => number(r.count) },
                      ]
                    : [
                        { header: 'Participant', cell: (r) => r.unique_user_id ?? '\u2014' },
                        { header: 'Stall', cell: (r) => r.stall ?? '\u2014' },
                        { header: 'Period', cell: (r) => r.period },
                        { header: 'Count', cell: (r) => number(r.count) },
                      ]
                }
              />
            )}
          </section>
        )
      }}
    </Body>
  )
}

export function Indicators() {
  const [range, setRange] = useState({ from: '', to: '' })
  return (
    <ReportShell title="Fraud indicators">
      <p>These are for review. Nothing is blocked, reversed or cancelled automatically.</p>
      <DateRange from={range.from} to={range.to} onChange={(from, to) => setRange({ from, to })} />
      <p>Leave the dates empty for the last 7 days. A period is at most 31 days.</p>
      {INDICATOR_KINDS.map((k) => (
        <Section key={k} kind={k} from={range.from} to={range.to} />
      ))}
    </ReportShell>
  )
}
