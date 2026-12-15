import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import type { EntryDetail, RequestWrite } from '../../../api/coins'
import { isUniqueUserId } from '../../../api/coins'
import { ApiError } from '../../../api/errors'
import { presentError } from '../../../api/messages'
import { getTopUp, listTopUps } from '../../../api/topups'
import type { TopUpDetail, TopUpException, TopUpRow, TopUpState } from '../../../api/topups'
import { formatInstant } from '../../../auth/roleLabels'
import { DataTable } from '../../../components/DataTable'
import { Dialog } from '../../../components/Dialog'
import { Field } from '../../../components/Field'
import { Pagination } from '../../../components/Pagination'
import { Empty, ErrorState, Loading } from '../../../components/states/States'
import { Toast } from '../../../components/Toast'
import { resultText } from '../AdjustForm'
import { ReversalForm } from '../ReversalForm'

// Slice 4.11a2 (§C.8): Coins -> "Top-ups" tab for Admin and Coin Manager (VIEW_COIN_LEDGER).
// Shows Unique User IDs and TU-/PY- refs only (X-9: no names, emails, mobiles or SAP IDs).

const PAGE_SIZE = 25

const STATE_CHIPS: Array<{ value: TopUpState | ''; label: string }> = [
  { value: '', label: 'All states' },
  { value: 'CREDITED', label: 'Credited' },
  { value: 'AWAITING_PAYMENT', label: 'Awaiting payment' },
  { value: 'UNFULFILLED', label: 'Unfulfilled' },
]

const EXCEPTION_CHIPS: Array<{ value: TopUpException | ''; label: string }> = [
  { value: '', label: 'All exceptions' },
  { value: 'SUCCESS_NOT_APPLIED', label: 'Success not applied' },
  { value: 'LATE_CAPTURE', label: 'Late capture' },
  { value: 'DUPLICATE_CAPTURE', label: 'Duplicate capture' },
  { value: 'REFUNDED', label: 'Refunded' },
  { value: 'DISPUTED', label: 'Disputed' },
  { value: 'AMOUNT_MISMATCH', label: 'Amount mismatch' },
  { value: 'ORDER_MISMATCH', label: 'Order mismatch' },
  { value: 'REVERSED', label: 'Reversed' },
  { value: 'SHORTFALL', label: 'Shortfall' },
]

type ListLoad =
  | { kind: 'loading' }
  | { kind: 'error'; message: string; noAccess: boolean }
  | { kind: 'ready'; rows: TopUpRow[]; count: number }

type DrawerLoad =
  | { kind: 'closed' }
  | { kind: 'loading'; ref: string }
  | { kind: 'error'; ref: string; message: string }
  | { kind: 'ready'; detail: TopUpDetail }

function formatRupees(paise: number): string {
  return `INR ${(paise / 100).toFixed(2)}`
}

function canStartReversal(detail: TopUpDetail, canAdjust: boolean): boolean {
  if (!canAdjust || detail.state !== 'CREDITED' || detail.transaction_id === null) return false
  if (detail.reversal !== null && (detail.reversal.state === 'PENDING_APPROVAL' || detail.reversal.state === 'APPLIED')) {
    return false
  }
  return detail.payments.some((p) => p.state === 'SUCCESS')
}

function entryForDetail(detail: TopUpDetail): EntryDetail {
  return {
    transaction_id: detail.transaction_id ?? '',
    type: 'TOPUP_CREDIT',
    amount: detail.coins,
    created_at: detail.created_at,
    participant: {
      unique_user_id: detail.participant.unique_user_id,
      full_name: detail.participant.unique_user_id,
      state: 'ACTIVE',
    },
    reversible: true,
    not_reversible_because: null,
    reversal_request: null,
    preview: null,
  }
}

export function TopUpsTab({ canAdjust, isAdmin }: { canAdjust: boolean; isAdmin: boolean }) {
  const [stateFilter, setStateFilter] = useState<TopUpState | ''>('')
  const [exceptionFilter, setExceptionFilter] = useState<TopUpException | ''>('')
  const [uidInput, setUidInput] = useState('')
  const [uidApplied, setUidApplied] = useState('')
  const [uidError, setUidError] = useState<string | undefined>()
  const [page, setPage] = useState(1)
  const [reload, setReload] = useState(0)
  const [quiet, setQuiet] = useState(false)
  const [pending, setPending] = useState(false)
  const [load, setLoad] = useState<ListLoad>({ kind: 'loading' })
  const [drawer, setDrawer] = useState<DrawerLoad>({ kind: 'closed' })
  const [reversing, setReversing] = useState<TopUpDetail | null>(null)
  const [busy, setBusy] = useState(false)
  const [toast, setToast] = useState('')

  const notify = useCallback((text: string) => {
    setToast('')
    window.setTimeout(() => setToast(text), 50)
  }, [])

  useEffect(() => {
    let cancelled = false
    if (!quiet) setLoad({ kind: 'loading' })
    setPending(true)
    listTopUps({
      state: stateFilter,
      exception: exceptionFilter,
      participant: uidApplied,
      page,
      pageSize: PAGE_SIZE,
    })
      .then((res) => {
        if (cancelled) return
        setPending(false)
        if (res.results.length === 0 && page > 1) return setPage(1)
        setLoad({ kind: 'ready', rows: res.results, count: res.count })
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setPending(false)
        if (!(error instanceof ApiError)) {
          setLoad({ kind: 'error', message: 'Something went wrong. Try again.', noAccess: false })
          return
        }
        const shown = presentError(error)
        setLoad({
          kind: 'error',
          message: shown.action === 'no-access' ? error.message : shown.message,
          noAccess: shown.action === 'no-access',
        })
      })
    return () => {
      cancelled = true
    }
  }, [stateFilter, exceptionFilter, uidApplied, page, reload])

  function openDetail(ref: string) {
    setDrawer({ kind: 'loading', ref })
    getTopUp(ref)
      .then((res) => setDrawer({ kind: 'ready', detail: res.topup }))
      .catch((error: unknown) => {
        const message = error instanceof ApiError ? presentError(error).message : 'Could not load top-up.'
        setDrawer({ kind: 'error', ref, message })
      })
  }

  function onParticipantSearch(event: FormEvent) {
    event.preventDefault()
    const clean = uidInput.trim().toUpperCase()
    if (clean !== '' && !isUniqueUserId(clean)) {
      setUidError('Enter a Unique User ID like TF26-ABCD2345.')
      return
    }
    setUidError(undefined)
    setUidInput(clean)
    setUidApplied(clean)
    setPage(1)
  }

  function onReversalDone(result: RequestWrite) {
    const ref = reversing?.ref
    setReversing(null)
    notify(resultText(result))
    setQuiet(true)
    setReload((n) => n + 1)
    if (ref) openDetail(ref)
  }

  return (
    <section aria-labelledby="topups-heading">
      <h2 id="topups-heading">Top-ups</h2>
      <p>Exceptions, payment receipts and reversals. Participants appear by Unique User ID only.</p>
      <Toast message={reversing === null ? toast : ''} />

      <div role="group" aria-label="State filter">
        {STATE_CHIPS.map((chip) => (
          <button
            key={chip.value || 'all-states'}
            type="button"
            aria-pressed={stateFilter === chip.value}
            className={stateFilter === chip.value ? '' : 'button-secondary'}
            onClick={() => {
              setPage(1)
              setQuiet(false)
              setStateFilter(chip.value)
            }}
          >
            {chip.label}
          </button>
        ))}
      </div>

      <div role="group" aria-label="Exception filter">
        {EXCEPTION_CHIPS.map((chip) => (
          <button
            key={chip.value || 'all-exceptions'}
            type="button"
            aria-pressed={exceptionFilter === chip.value}
            className={exceptionFilter === chip.value ? '' : 'button-secondary'}
            onClick={() => {
              setPage(1)
              setQuiet(false)
              setExceptionFilter(chip.value)
            }}
          >
            {chip.label}
          </button>
        ))}
      </div>

      <form onSubmit={onParticipantSearch} noValidate aria-label="Participant top-up search">
        <Field
          id="topups-uid-filter"
          label="Filter by Unique User ID"
          value={uidInput}
          onChange={setUidInput}
          error={uidError}
          autoComplete="off"
        />
        <p>
          <button type="submit">Filter</button>{' '}
          {uidApplied !== '' && (
            <button
              type="button"
              className="button-secondary"
              onClick={() => {
                setUidInput('')
                setUidApplied('')
                setUidError(undefined)
                setPage(1)
              }}
            >
              Clear
            </button>
          )}
        </p>
      </form>

      {load.kind === 'loading' && <Loading />}
      {load.kind === 'error' && (
        <ErrorState
          message={load.message}
          onRetry={
            load.noAccess
              ? undefined
              : () => {
                  setQuiet(false)
                  setReload((n) => n + 1)
                }
          }
        />
      )}
      {load.kind === 'ready' && load.rows.length === 0 && <Empty>No top-ups match this filter.</Empty>}
      {load.kind === 'ready' && load.rows.length > 0 && (
        <>
          <DataTable<TopUpRow>
            busy={pending}
            caption="Top-ups, newest first"
            rowKey={(r) => r.ref}
            rows={load.rows}
            columns={[
              {
                header: 'Top-up',
                cell: (r) => (
                  <button type="button" className="button-secondary" onClick={() => openDetail(r.ref)}>
                    {r.ref}
                  </button>
                ),
              },
              { header: 'Participant', cell: (r) => r.participant.unique_user_id },
              {
                header: 'State',
                cell: (r) => (
                  <span>
                    <span className="badge">{r.state}</span>
                    {r.close_reason ? ` (${r.close_reason})` : ''}
                  </span>
                ),
              },
              { header: 'Amount', cell: (r) => `${formatRupees(r.amount_paise)} (${r.coins} coins)` },
              {
                header: 'Exceptions',
                cell: (r) => (r.exceptions.length > 0 ? r.exceptions.join(', ') : 'None'),
              },
              {
                header: 'Reversal',
                cell: (r) => {
                  if (!r.reversal) return '—'
                  const parts = [`${r.reversal.ref} (${r.reversal.state})`]
                  if (r.reversal.recovered !== null) parts.push(`recovered ${r.reversal.recovered}`)
                  if (r.reversal.shortfall !== null && r.reversal.shortfall > 0) {
                    parts.push(`shortfall ${r.reversal.shortfall}`)
                  }
                  return parts.join(', ')
                },
              },
              { header: 'Created', cell: (r) => formatInstant(r.created_at) },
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
        open={drawer.kind !== 'closed'}
        title={drawer.kind === 'closed' ? '' : drawer.kind === 'ready' ? `Top-up ${drawer.detail.ref}` : `Top-up ${drawer.ref}`}
        onClose={() => setDrawer({ kind: 'closed' })}
      >
        {drawer.kind === 'loading' && <Loading />}
        {drawer.kind === 'error' && <ErrorState message={drawer.message} />}
        {drawer.kind === 'ready' && (
          <div aria-label="Top-up detail">
            <p>
              Participant {drawer.detail.participant.unique_user_id} — {drawer.detail.state}
              {drawer.detail.close_reason ? ` (${drawer.detail.close_reason})` : ''},{' '}
              {formatRupees(drawer.detail.amount_paise)} ({drawer.detail.coins} coins)
              {drawer.detail.transaction_id ? `, entry ${drawer.detail.transaction_id}` : ''}.
            </p>
            <h3>Payments</h3>
            {drawer.detail.payments.length === 0 ? (
              <p>No payments started.</p>
            ) : (
              <ul>
                {drawer.detail.payments.map((p) => {
                  const counts = Object.entries(p.receipt_outcomes)
                    .map(([k, v]) => `${k}: ${v}`)
                    .join(', ')
                  return (
                    <li key={p.ref}>
                      {p.ref}: {p.state}, {formatRupees(p.amount_paise)}, {p.applied_outcome}
                      {p.terminal_reason ? ` (${p.terminal_reason})` : ''}
                      {counts ? ` — Receipts: ${counts}` : ''}
                    </li>
                  )
                })}
              </ul>
            )}
            {drawer.detail.reversal && (
              <>
                <h3>Reversal</h3>
                <p>
                  {drawer.detail.reversal.ref}: {drawer.detail.reversal.state}, amount {drawer.detail.reversal.amount} coins
                  {drawer.detail.reversal.recovered !== null ? `, recovered ${drawer.detail.reversal.recovered}` : ''}
                  {drawer.detail.reversal.shortfall !== null ? `, shortfall ${drawer.detail.reversal.shortfall}` : ''}.
                </p>
              </>
            )}
            <p>
              {canStartReversal(drawer.detail, canAdjust) && (
                <>
                  <button type="button" onClick={() => setReversing(drawer.detail)}>
                    Request reversal
                  </button>{' '}
                </>
              )}
              <button type="button" className="button-secondary" onClick={() => setDrawer({ kind: 'closed' })}>
                Close
              </button>
            </p>
          </div>
        )}
      </Dialog>

      <Dialog
        open={reversing !== null}
        title={reversing ? `Reverse ${reversing.ref}` : ''}
        onClose={() => {
          if (!busy) setReversing(null)
        }}
        dismissOnBackdrop={!busy}
        dismissOnEscape={!busy}
      >
        {reversing && (
          <ReversalForm
            entry={entryForDetail(reversing)}
            isAdmin={isAdmin}
            evidencePayments={reversing.payments}
            onBusy={setBusy}
            onCancel={() => setReversing(null)}
            onResult={onReversalDone}
          />
        )}
      </Dialog>
    </section>
  )
}
