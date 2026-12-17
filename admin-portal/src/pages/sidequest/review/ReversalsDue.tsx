import { useState } from 'react'
import { fileReversalDue, listReversalsDue, waiveReversalDue } from '../../../api/sidequest'
import type { ReversalDueItem } from '../../../api/sidequest'
import { can } from '../../../auth/capabilities'
import { DataTable } from '../../../components/DataTable'
import { Field } from '../../../components/Field'
import { FormError } from '../../../components/FormError'
import { NavGate } from '../../../components/NavGate'
import { PageHeading } from '../../../components/PageHeading'
import { Empty, ErrorState, Loading } from '../../../components/states/States'
import { useLoad } from '../../../hooks/useLoad'
import { useAction } from '../shared'

// Slice 4.8c (plan C.8): reversals due from post-reward disqualifications. Coin Manager or Admin files via 4.4b;
// Admin may waive with a reason, also
// when the filed reversal was rejected (4.14c). Shows SD-116 notice ("The participant sees this reason.").

export function ReversalsDue() {
  return (
    <NavGate path="/coins">
      {(role) =>
        can(role, 'ADJUST_COINS') ? (
          <DueView canWaive={can(role, 'FORCE_SETTLE_FLAGS')} />
        ) : (
          <>
            <PageHeading>Reversals due</PageHeading>
            <p>You do not have permission to file SideQuest coin reversals.</p>
          </>
        )
      }
    </NavGate>
  )
}

function DueView({ canWaive }: { canWaive: boolean }) {
  const [showClosed, setShowClosed] = useState(false)
  const load = useLoad(() => listReversalsDue(showClosed), [showClosed])
  const [target, setTarget] = useState<ReversalDueItem | null>(null)
  const [actionMode, setActionMode] = useState<'FILE' | 'WAIVE' | null>(null)
  const [reason, setReason] = useState('')
  const [statusMsg, setStatusMsg] = useState<string | null>(null)
  const act = useAction()

  return (
    <>
      <PageHeading>SideQuest reversals due</PageHeading>
      <label htmlFor="rd-show-closed">
        <input
          id="rd-show-closed"
          type="checkbox"
          checked={showClosed}
          onChange={(e) => setShowClosed(e.target.checked)}
        />{' '}
        Include filed &amp; waived
      </label>
      {statusMsg && <p role="status">{statusMsg}</p>}
      <FormError message={act.error} />
      {load.state.kind === 'loading' && <Loading />}
      {load.state.kind === 'error' && (
        <ErrorState message={load.state.message} onRetry={() => load.reload({ quiet: false })} />
      )}
      {load.state.kind === 'ready' && load.state.data.length === 0 && (
        <Empty>No SideQuest reversals due.</Empty>
      )}
      {load.state.kind === 'ready' && load.state.data.length > 0 && (
        <DataTable<ReversalDueItem>
          caption="SideQuest reversals due"
          rowKey={(r) => r.ref}
          rows={load.state.data}
          columns={[
            { header: 'Ref', cell: (r) => r.ref },
            { header: 'Attempt', cell: (r) => r.attempt_ref },
            { header: 'Transaction', cell: (r) => r.transaction_id },
            { header: 'Amount', cell: (r) => String(r.amount) },
            { header: 'Status', cell: (r) => r.status },
            {
              header: 'Actions',
              cell: (r) =>
                r.status === 'OPEN' ? (
                  <>
                    <button
                      type="button"
                      onClick={() => {
                        setTarget(r)
                        setActionMode('FILE')
                        setReason('')
                      }}
                    >
                      File reversal
                    </button>
                    {canWaive && (
                      <>
                        {' '}
                        <button
                          type="button"
                          onClick={() => {
                            setTarget(r)
                            setActionMode('WAIVE')
                            setReason('')
                          }}
                        >
                          Waive
                        </button>
                      </>
                    )}
                  </>
                ) : r.status === 'REJECTED' && canWaive ? (
                  <button
                    type="button"
                    onClick={() => {
                      setTarget(r)
                      setActionMode('WAIVE')
                      setReason('')
                    }}
                  >
                    Waive
                  </button>
                ) : r.status === 'REJECTED' ? (
                  `${r.reversal_request_ref} was rejected: an Admin can waive it`
                ) : (
                  r.reversal_request_ref ?? r.waive_reason ?? 'Closed'
                ),
            },
          ]}
        />
      )}
      {target && actionMode && (
        <section aria-label={actionMode === 'FILE' ? 'File reversal' : 'Waive reversal due'}>
          <h2>
            {actionMode === 'FILE' ? `File reversal for ${target.ref}` : `Waive ${target.ref}`}
          </h2>
          {actionMode === 'FILE' && <p role="note">The participant sees this reason.</p>}
          <Field id="rd-reason" label="Reason" value={reason} onChange={setReason} multiline />
          <button
            type="button"
            disabled={act.busy || reason.trim() === ''}
            onClick={() =>
              void act.run(async () => {
                if (actionMode === 'FILE') {
                  const res = await fileReversalDue(target.ref, reason.trim())
                  setStatusMsg(
                    `Filed ${res.reversal_request_ref}${res.applied ? ' (applied).' : ' (awaiting Admin approval).'}`,
                  )
                } else {
                  await waiveReversalDue(target.ref, reason.trim())
                  setStatusMsg(`Waived ${target.ref}.`)
                }
                setTarget(null)
                setActionMode(null)
                load.reload()
              })
            }
          >
            Confirm
          </button>{' '}
          <button type="button" onClick={() => { setTarget(null); setActionMode(null) }}>
            Cancel
          </button>
        </section>
      )}
    </>
  )
}
