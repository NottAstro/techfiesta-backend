import { Link } from 'react-router'
import { useCallback, useEffect, useRef, useState } from 'react'
import { listRequests } from '../../api/coins'
import type { CorrectionRequest, RequestAction, RequestState, RequestTable, RequestWrite } from '../../api/coins'
import { ApiError } from '../../api/errors'
import { presentError } from '../../api/messages'
import { can } from '../../auth/capabilities'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { Dialog } from '../../components/Dialog'
import { SelectField } from '../../components/Field'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { Pagination } from '../../components/Pagination'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { resultText } from './AdjustForm'
import { GATEWAY_REASON_LABEL, KIND_LABEL, STATE_LABEL, StaleNotice } from './coinShared'
import type { RequestKind } from '../../api/coins'
import { RequestDecisionForm } from './RequestDecisionForm'

// Slice 4.4b (plan section 12): "Coin requests". Admin: the approval queue (oldest first) and an All view for both
// request kinds. Coin Manager: their own requests, with cancel. Public references only (AJ-/RV-/TX-).

const PAGE_SIZE = 25

type Filter = RequestState | ''
const FILTERS: Array<{ value: Filter; label: string }> = [
  { value: 'PENDING_APPROVAL', label: STATE_LABEL.PENDING_APPROVAL },
  { value: '', label: 'All states' },
  { value: 'APPLIED', label: STATE_LABEL.APPLIED },
  { value: 'REJECTED', label: STATE_LABEL.REJECTED },
  { value: 'CANCELLED', label: STATE_LABEL.CANCELLED },
]

export function CoinRequests() {
  return <NavGate path="/coins/requests">{(role) => <RequestsPage isAdmin={can(role, 'APPROVE_COIN_ADJUSTMENTS')} />}</NavGate>
}

function RequestsPage({ isAdmin }: { isAdmin: boolean }) {
  const [toast, setToast] = useState('')
  const notify = useCallback((text: string) => {
    setToast('')
    window.setTimeout(() => setToast(text), 50)
  }, [])
  return (
    <>
      <PageHeading>{isAdmin ? 'Coin requests' : 'My coin requests'}</PageHeading>
      <p>
        {isAdmin
          ? 'Adjustment and reversal requests, oldest first when waiting for approval. A request you made yourself must be decided by another Admin.'
          : 'Requests you made, with their states. A request that waits for approval can be cancelled until an Admin decides it.'}
      </p>
      <Toast message={toast} />
      <p><Link to="/sidequest/reversals-due">SideQuest reversals due</Link></p>
      <RequestList table="adjustments" title="Adjustment requests" isAdmin={isAdmin} notify={notify} />
      <RequestList table="reversals" title="Reversal requests" isAdmin={isAdmin} notify={notify} />
    </>
  )
}

type Dialogue = { request: CorrectionRequest; action: RequestAction }
type Load = { kind: 'loading' } | { kind: 'error'; message: string; noAccess: boolean } | { kind: 'ready'; rows: CorrectionRequest[]; count: number }

function RequestList({ table, title, isAdmin, notify }: { table: RequestTable; title: string; isAdmin: boolean; notify: (text: string) => void }) {
  const [filter, setFilter] = useState<Filter>(isAdmin ? 'PENDING_APPROVAL' : '')
  const [page, setPage] = useState(1)
  const [load, setLoad] = useState<Load>({ kind: 'loading' })
  const [reload, setReload] = useState(0)
  const [quiet, setQuiet] = useState(false)
  const [pending, setPending] = useState(false)
  const [dialogue, setDialogue] = useState<Dialogue | null>(null)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const conflictRef = useRef<string | null>(null)
  const headingId = `${table}-heading`

  useEffect(() => {
    let cancelled = false
    if (!quiet) setLoad({ kind: 'loading' })
    setPending(true)
    listRequests(table, filter, page, PAGE_SIZE)
      .then((result) => {
        if (cancelled) return
        setPending(false)
        if (result.results.length === 0 && page > 1) return setPage(1)
        setLoad({ kind: 'ready', rows: result.results, count: result.count })
        const ref = conflictRef.current
        if (ref !== null) {
          conflictRef.current = null
          const row = result.results.find((r) => r.id === ref)
          setNotice(
            row
              ? `${ref} was already decided or cancelled by someone else. It is now: ${STATE_LABEL[row.state]}. The list was reloaded.`
              : `${ref} was already decided or cancelled by someone else. The list was reloaded; the request is not on this page of the list.`,
          )
        }
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setPending(false)
        if (!(error instanceof ApiError)) return setLoad({ kind: 'error', message: 'Something went wrong. Try again.', noAccess: false })
        if (error.code === 'NOT_FOUND' && page > 1) return setPage(1)
        const shown = presentError(error)
        setLoad({ kind: 'error', message: shown.action === 'no-access' ? error.message : shown.message, noAccess: shown.action === 'no-access' })
      })
    return () => {
      cancelled = true
    }
    // `quiet` only says how to show a reload; it must not trigger one.
  }, [table, filter, page, reload])

  const refetch = useCallback(() => {
    setQuiet(true)
    setReload((n) => n + 1)
  }, [])

  function onDone(result: RequestWrite, action: RequestAction) {
    setDialogue(null)
    setNotice('')
    notify(action === 'approve' ? `${result.request.id} approved. ${resultText(result)}` : `${result.request.id} ${action === 'reject' ? 'rejected' : 'cancelled'}.`)
    refetch()
  }

  // Another Admin decided first, or a cancellation raced the approval: never keep a stale row. Refetch the list in
  // the All view, so the request shows its new state, and say so.
  function onStale(ref: string) {
    setDialogue(null)
    conflictRef.current = ref
    setPage(1)
    setFilter('')
    refetch()
  }

  const kindText = (r: CorrectionRequest) =>
    r.target_transaction_id !== null
      ? `Reversal of ${r.target_transaction_id}${r.gateway_reason && r.evidence_payment ? ` (${GATEWAY_REASON_LABEL[r.gateway_reason]}, ${r.evidence_payment})` : ''}`
      : `${r.kind !== null && r.kind in KIND_LABEL ? KIND_LABEL[r.kind as RequestKind] : 'Correction'}${r.direction ? ` (${r.direction === 'CREDIT' ? 'credit' : 'debit'})` : ''}${r.linked_transaction_id ? `, linked to ${r.linked_transaction_id}` : ''}`

  return (
    <section aria-labelledby={headingId}>
      <h2 id={headingId}>{title}</h2>
      <SelectField
        id={`${table}-filter`}
        label="Show"
        value={filter}
        onChange={(v) => {
          setPage(1)
          setFilter(v as Filter)
        }}
        options={FILTERS.map((f) => ({ value: f.value, label: f.label }))}
      />
      {notice !== '' && <StaleNotice text={notice} />}
      {load.kind === 'loading' && <Loading />}
      {load.kind === 'error' && (
        <ErrorState
          message={load.message}
          onRetry={load.noAccess ? undefined : () => {
            setQuiet(false)
            setReload((n) => n + 1)
          }}
        />
      )}
      {load.kind === 'ready' && load.rows.length === 0 && <Empty>{filter === 'PENDING_APPROVAL' ? 'No requests are waiting.' : 'No requests to show.'}</Empty>}
      {load.kind === 'ready' && load.rows.length > 0 && (
        <>
          <DataTable<CorrectionRequest>
            busy={pending}
            caption={`${title}${filter === 'PENDING_APPROVAL' ? ', oldest first' : ', newest first'}`}
            rowKey={(r) => r.id}
            rows={load.rows}
            columns={[
              { header: 'Request', cell: (r) => r.id },
              { header: 'Participant', cell: (r) => `${r.participant.full_name} (${r.participant.unique_user_id})` },
              { header: 'Type', cell: kindText },
              { header: 'Amount', cell: (r) => String(r.amount) },
              { header: 'Reason', cell: (r) => r.reason },
              {
                header: 'Requested by',
                cell: (r) => (
                  <span>
                    {r.requested_by.name}
                    {!r.requested_by.still_permitted && ' (no longer a Coin Manager)'}
                    <br />
                    {formatInstant(r.created_at)}
                  </span>
                ),
              },
              {
                header: 'State',
                cell: (r) => (
                  <span>
                    <span className="badge">{STATE_LABEL[r.state]}</span>
                    {r.transaction_id && <> Entry {r.transaction_id}</>}
                    {r.decision_reason !== '' && <> Note: {r.decision_reason}</>}
                  </span>
                ),
              },
              {
                header: 'Actions',
                cell: (r) => {
                  if (r.state !== 'PENDING_APPROVAL') return <span>—</span>
                  if (isAdmin)
                    return (
                      <span>
                        <button type="button" aria-label={`Approve: ${r.id}`} onClick={() => setDialogue({ request: r, action: 'approve' })}>
                          Approve
                        </button>{' '}
                        <button type="button" className="button-secondary" aria-label={`Reject: ${r.id}`} onClick={() => setDialogue({ request: r, action: 'reject' })}>
                          Reject
                        </button>
                      </span>
                    )
                  return (
                    <button type="button" className="button-secondary" aria-label={`Cancel: ${r.id}`} onClick={() => setDialogue({ request: r, action: 'cancel' })}>
                      Cancel
                    </button>
                  )
                },
              },
            ]}
          />
          <Pagination
            page={page}
            pageSize={PAGE_SIZE}
            count={load.count}
            busy={pending}
            onPage={(p) => {
              setQuiet(true)
              setPage(p)
            }}
          />
        </>
      )}
      <Dialog
        open={dialogue !== null}
        title={dialogue ? `${dialogue.action === 'approve' ? 'Approve' : dialogue.action === 'reject' ? 'Reject' : 'Cancel'} ${dialogue.request.id}` : ''}
        onClose={() => {
          if (!busy) setDialogue(null)
        }}
        dismissOnBackdrop={!busy}
        dismissOnEscape={!busy}
      >
        {dialogue && (
          <RequestDecisionForm
            request={dialogue.request}
            action={dialogue.action}
            onBusy={setBusy}
            onCancel={() => setDialogue(null)}
            onDone={(result) => onDone(result, dialogue.action)}
            onStale={() => onStale(dialogue.request.id)}
          />
        )}
      </Dialog>
    </section>
  )
}
