import { useState } from 'react'
import * as sq from '../../api/sidequest'
import { DataTable } from '../../components/DataTable'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { ReasonDialog } from '../../components/ReasonDialog'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { useLoad } from '../../hooks/useLoad'

// Slice 4.8a (plan A.8, SQB-5): the Admin queue of pending limit rules and participant overrides, each with
// approve or reject and a reason (FR-SQ-10). Only an Admin sees it.

type Pending = { kind: 'limit'; row: sq.LimitRule; approve: boolean } | { kind: 'override'; row: sq.Override; approve: boolean }

export function LimitApprovals() {
  return <NavGate path="/sidequest">{(role) => (role === 'ADMIN' ? <Queue /> : <><PageHeading>Limit approvals</PageHeading><p>Only an Admin approves attempt limits.</p></>)}</NavGate>
}

function Queue() {
  const limits = useLoad(() => sq.listLimits('PENDING_APPROVAL'), [])
  const overrides = useLoad(() => sq.listOverrides('PENDING_APPROVAL'), [])
  const [pending, setPending] = useState<Pending | null>(null)
  const reload = () => {
    limits.reload()
    overrides.reload()
  }
  return (
    <>
      <PageHeading>Limit approvals</PageHeading>
      <h2>Proposed limits</h2>
      {limits.state.kind === 'loading' && <Loading />}
      {limits.state.kind === 'error' && <ErrorState message={limits.state.message} onRetry={() => limits.reload({ quiet: false })} />}
      {limits.state.kind === 'ready' && limits.state.data.length === 0 && <Empty>No limit waits for approval.</Empty>}
      {limits.state.kind === 'ready' && limits.state.data.length > 0 && (
        <DataTable<sq.LimitRule> caption="Limits waiting for approval" rowKey={(r) => r.id} rows={limits.state.data} columns={[
          { header: 'Dimension', cell: (r) => r.dimension },
          { header: 'Limit', cell: (r) => r.limit },
          { header: 'Reason', cell: (r) => r.proposal_reason },
          { header: 'Decide', cell: (r) => (<><button type="button" onClick={() => setPending({ kind: 'limit', row: r, approve: true })}>Approve</button> <button type="button" onClick={() => setPending({ kind: 'limit', row: r, approve: false })}>Reject</button></>) },
        ]} />
      )}
      <h2>Participant overrides</h2>
      {overrides.state.kind === 'loading' && <Loading />}
      {overrides.state.kind === 'error' && <ErrorState message={overrides.state.message} onRetry={() => overrides.reload({ quiet: false })} />}
      {overrides.state.kind === 'ready' && overrides.state.data.length === 0 && <Empty>No override waits for approval.</Empty>}
      {overrides.state.kind === 'ready' && overrides.state.data.length > 0 && (
        <DataTable<sq.Override> caption="Overrides waiting for approval" rowKey={(r) => r.id} rows={overrides.state.data} columns={[
          { header: 'Day', cell: (r) => r.day_number },
          { header: 'Extra attempts', cell: (r) => r.extra_attempts },
          { header: 'Reason', cell: (r) => r.reason },
          { header: 'Decide', cell: (r) => (<><button type="button" onClick={() => setPending({ kind: 'override', row: r, approve: true })}>Approve</button> <button type="button" onClick={() => setPending({ kind: 'override', row: r, approve: false })}>Reject</button></>) },
        ]} />
      )}
      <ReasonDialog
        open={pending !== null}
        title={pending === null ? '' : `${pending.approve ? 'Approve' : 'Reject'} this ${pending.kind === 'limit' ? 'limit' : 'override'}`}
        submitLabel={pending?.approve ? 'Approve' : 'Reject'}
        onClose={() => setPending(null)}
        onSubmit={async (reason) => {
          if (pending === null) return
          if (pending.kind === 'limit') await sq.decideLimit(pending.row.id, pending.approve, reason)
          else await sq.decideOverride(pending.row.id, pending.approve, reason)
          setPending(null)
          reload()
        }}
      />
    </>
  )
}
