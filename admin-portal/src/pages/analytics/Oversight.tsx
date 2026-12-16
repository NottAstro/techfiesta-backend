import { useState } from 'react'
import { getOversight } from '../../api/analytics'
import { ROLE_LABELS } from '../../auth/roleLabels'
import type { Role } from '../../api/types'
import { DataTable } from '../../components/DataTable'
import { Body, ComputedAt, DateRange, ReportShell, number, useReport } from './shared'

// FR-ANL-9, 10: the server computes the rates and marks the outliers; this screen only shows them.

const pct = (p: number | null) => (p === null ? '\u2014' : `${p}%`)

function OversightBody() {
  const [range, setRange] = useState({ from: '', to: '' })
  const { state, retry } = useReport(() => getOversight({ from: range.from || undefined, to: range.to || undefined }), [range.from, range.to])
  return (
    <>
      <DateRange from={range.from} to={range.to} onChange={(from, to) => setRange({ from, to })} />
      <p>Leave the dates empty for the last 7 days. A period is at most 31 days.</p>
      <Body state={state} retry={retry}>
        {(data) => (
          <>
            <ComputedAt at={data.computed_at} onRefresh={retry} />
            <p>
              A rate is compared only among staff with at least {number(data.minimum_volume)} attempts of that kind (lab attempts
              started or flagged for the flag rate, decided for the approval rate). Median flag rate{' '}
              {pct(data.medians.flag_rate)}, median approval rate {pct(data.medians.approval_rate)}. A marked row is a
              reason to look, not a finding.
            </p>
            {data.results.length === 0 ? (
              <p>No Proctor or reviewer activity in this period.</p>
            ) : (
              <DataTable
                caption="Proctors and reviewers"
                rows={data.results}
                rowKey={(r) => r.actor.id}
                columns={[
                  { header: 'Staff member', cell: (r) => r.actor.name },
                  { header: 'Role', cell: (r) => ROLE_LABELS[r.actor.role as Role] ?? r.actor.role },
                  { header: 'Started', cell: (r) => number(r.started) },
                  { header: 'Handled', cell: (r) => number(r.handled) },
                  { header: 'Approved', cell: (r) => number(r.approved) },
                  { header: 'Flagged', cell: (r) => number(r.flagged) },
                  { header: 'Verified directly', cell: (r) => number(r.verified) },
                  { header: 'Lab attempts proctored', cell: (r) => number(r.proctored) },
                  { header: 'Lab flags', cell: (r) => number(r.lab_flagged) },
                  { header: 'Flag rate', cell: (r) => pct(r.flag_rate) },
                  { header: 'Approval rate', cell: (r) => pct(r.approval_rate) },
                  { header: 'Attention', cell: (r) => (r.outlier.length ? `Look at: ${r.outlier.map((o) => o.replace('_', ' ')).join(', ')}` : '') },
                ]}
              />
            )}
          </>
        )}
      </Body>
    </>
  )
}

export function Oversight() {
  return (
    <ReportShell title="Proctor oversight">
      <OversightBody />
    </ReportShell>
  )
}
