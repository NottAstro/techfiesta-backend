import { useState } from 'react'
import { getCoinManagers, getStaffActivity } from '../../api/analytics'
import type { ManagerRow } from '../../api/analytics'
import { ROLE_LABELS } from '../../auth/roleLabels'
import type { Role } from '../../api/types'
import { DataTable } from '../../components/DataTable'
import { Body, ComputedAt, DateRange, ReportShell, number, useReport } from './shared'

const role = (r: string) => ROLE_LABELS[r as Role] ?? r

function StaffActivityBody() {
  const [range, setRange] = useState({ from: '', to: '' })
  const { state, retry } = useReport(() => getStaffActivity({ from: range.from || undefined, to: range.to || undefined }), [range.from, range.to])
  return (
    <>
      <DateRange from={range.from} to={range.to} onChange={(from, to) => setRange({ from, to })} />
      <p>Leave the dates empty for the last 7 days. A period is at most 31 days.</p>
      <Body state={state} retry={retry}>
        {(data) => (
          <>
            <ComputedAt at={data.computed_at} onRefresh={retry} />
            <p>
              From {data.window.from} to {data.window.to}.
            </p>
            {data.results.length === 0 ? (
              <p>No staff activity in this period.</p>
            ) : (
              data.results.map((r) => (
                <section key={r.actor.id} aria-label={`Activity of ${r.actor.name}`}>
                  <h2>
                    {r.actor.name} ({role(r.actor.role)}): {number(r.total)} actions
                  </h2>
                  <DataTable
                    caption={`Actions by ${r.actor.name}`}
                    rows={r.actions}
                    rowKey={(a) => a.action}
                    columns={[
                      { header: 'Action', cell: (a) => a.action },
                      { header: 'Count', cell: (a) => number(a.count) },
                    ]}
                  />
                </section>
              ))
            )}
          </>
        )}
      </Body>
    </>
  )
}

export function StaffActivity() {
  return (
    <ReportShell title="Staff activity">
      <StaffActivityBody />
    </ReportShell>
  )
}

const tally = (t: { count: number; value: number }) => `${number(t.count)} (${number(t.value)} coins)`

function ManagerTable({ caption, rows }: { caption: string; rows: ManagerRow[] }) {
  if (rows.length === 0) return <p>None in this period.</p>
  return (
    <DataTable
      caption={caption}
      rows={rows}
      rowKey={(r) => r.actor.id}
      columns={[
        { header: 'Staff member', cell: (r) => r.actor.name },
        { header: 'Manual credits', cell: (r) => tally(r.manual_credit) },
        { header: 'Manual debits', cell: (r) => tally(r.manual_debit) },
        { header: 'Adjustments up', cell: (r) => tally(r.adjustment_credit) },
        { header: 'Adjustments down', cell: (r) => tally(r.adjustment_debit) },
        { header: 'Reversals', cell: (r) => tally(r.reversal) },
        { header: 'Approvals requested', cell: (r) => number(r.approvals_requested) },
        { header: 'Granted', cell: (r) => number(r.approvals_granted) },
        { header: 'Refused', cell: (r) => number(r.approvals_refused) },
        { header: 'Pending', cell: (r) => number(r.pending) },
      ]}
    />
  )
}

function CoinManagersBody() {
  const [range, setRange] = useState({ from: '', to: '' })
  const { state, retry } = useReport(() => getCoinManagers({ from: range.from || undefined, to: range.to || undefined }), [range.from, range.to])
  return (
    <>
      <DateRange from={range.from} to={range.to} onChange={(from, to) => setRange({ from, to })} />
      <Body state={state} retry={retry}>
        {(data) => (
          <>
            <ComputedAt at={data.computed_at} onRefresh={retry} />
            <h2>Coin Managers</h2>
            <ManagerTable caption="Coin Manager requests" rows={data.coin_managers} />
            <h2>Admins</h2>
            <ManagerTable caption="Admin requests" rows={data.admins} />
            <h2>Decisions</h2>
            {data.decisions.length === 0 ? (
              <p>No decisions in this period.</p>
            ) : (
              <DataTable
                caption="Approvals decided"
                rows={data.decisions}
                rowKey={(d) => d.actor.id}
                columns={[
                  { header: 'Admin', cell: (d) => d.actor.name },
                  { header: 'Granted', cell: (d) => number(d.granted) },
                  { header: 'Refused', cell: (d) => number(d.refused) },
                ]}
              />
            )}
          </>
        )}
      </Body>
    </>
  )
}

export function CoinManagers() {
  return (
    <ReportShell title="Coin Managers">
      <CoinManagersBody />
    </ReportShell>
  )
}
