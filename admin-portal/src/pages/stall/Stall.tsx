import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { STALL_QR_URL, getStall, getStallInventory, listHolds, lookupCode } from '../../api/redemption'
import type { HoldRow } from '../../api/redemption'
import { presentError } from '../../api/messages'
import { ApiError } from '../../api/errors'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { Field } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { RetryAfter } from '../../components/RetryAfter'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { useApiForm } from '../../hooks/useApiForm'
import { useLoad } from '../../hooks/useLoad'
import { ConfirmCard } from './ConfirmCard'
import { OwnSettlement } from './OwnSettlement'
import { RedemptionsTab } from './RedemptionsTab'
import { CODE_ERROR, isCode, normaliseCode } from './code'

// Slice 4.12a (plan 4.12 sections 6 and 14): the stall screen, for the Vendor role, mobile first (360 px).
// Everything is read from and written to the server; nothing is kept on the device (AT-RDM-20, FR-RDM-8).
// There is no camera and no scanner (FR-RDM-8). The stall QR is an <img> of the backend's SVG (SD-120).

export const POLL_MS = 10_000

interface Selected {
  row: HoldRow
  code?: string
  /** Changes for every card, so a new lookup always remounts the card (a new Idempotency-Key). */
  serial: number
}

export function Stall() {
  return <NavGate path="/stall">{(role) => <StallPage isOperator={role === 'VOLUNTEER'} />}</NavGate>
}

function StallPage({ isOperator }: { isOperator: boolean }) {
  const stall = useLoad(() => getStall(), [])
  const stock = useLoad(() => (isOperator ? Promise.resolve({ ok: true as const, results: [] }) : getStallInventory()), [isOperator])
  const [tab, setTab] = useState<'desk' | 'redemptions'>('desk')
  const [opStock, setOpStock] = useState<typeof stock.state>({ kind: 'loading' })
  const [selected, setSelected] = useState<Selected | null>(null)
  const [code, setCode] = useState('')
  const [codeError, setCodeError] = useState<string | undefined>()
  const [rows, setRows] = useState<HoldRow[] | null>(null)
  const [holdsError, setHoldsError] = useState<string | null>(null)
  const serial = useRef(0)
  const form = useApiForm(['code'])
  const inFlight = useRef(false)

  /** One refresh of the waiting list. A failure keeps the last list on screen and says it is out of date. */
  const refreshHolds = useRef<() => void>(() => undefined)
  refreshHolds.current = () => {
    if (inFlight.current) return
    inFlight.current = true
    listHolds()
      .then((answer) => {
        setRows(answer.results)
        setHoldsError(null)
      })
      .catch((error: unknown) => setHoldsError(error instanceof ApiError ? presentError(error).message : 'Something went wrong. Try again.'))
      .finally(() => {
        inFlight.current = false
      })
  }

  // Wait for stall resolution before loading operator resources so an unassigned Volunteer (403 on
  // getStall) fires no follow-up requests; for Vendors, preserve direct mount loading.
  const canOperate = !isOperator || stall.state.kind === 'ready'

  // Load operator stock once `getStall` succeeds.
  useEffect(() => {
    if (!isOperator || stall.state.kind !== 'ready') return
    let active = true
    setOpStock({ kind: 'loading' })
    getStallInventory()
      .then((data) => {
        if (active) setOpStock({ kind: 'ready', data })
      })
      .catch((error: unknown) => {
        if (active)
          setOpStock({
            kind: 'error',
            message: error instanceof ApiError ? presentError(error).message : 'Could not load stock.',
            noAccess: error instanceof ApiError && error.code === 'FORBIDDEN',
            error: error instanceof ApiError ? error : null,
          })
      })
    return () => {
      active = false
    }
  }, [isOperator, stall.state.kind])

  // The waiting list is loaded at once and then polled every 10 seconds (B-27: nothing is pushed).
  useEffect(() => {
    if (!canOperate) return
    refreshHolds.current()
    const timer = window.setInterval(() => refreshHolds.current(), POLL_MS)
    return () => window.clearInterval(timer)
  }, [canOperate])

  function open(row: HoldRow, typed?: string) {
    serial.current += 1
    setSelected(typed === undefined ? { row, serial: serial.current } : { row, code: typed, serial: serial.current })
  }

  async function onFind(event: FormEvent) {
    event.preventDefault()
    const normal = normaliseCode(code)
    setCode(normal)
    setSelected(null)
    if (!isCode(normal)) {
      form.clearErrors()
      setCodeError(CODE_ERROR)
      document.getElementById('stall-code')?.focus()
      return
    }
    setCodeError(undefined)
    await form.run(
      async () => {
        const a = await lookupCode(normal)
        open({ redemption: a.redemption, participant_name: a.participant_name, item: a.item, price_coins: a.price_coins, created_at: a.created_at, expires_at: a.expires_at }, normal)
      },
      { NETWORK_ERROR: 'Could not look up the code: check the connection and try again.' },
    )
  }

  function dismiss() {
    setSelected(null)
    setCode('')
    document.getElementById('stall-code')?.focus()
  }

  function onConfirmed() {
    refreshHolds.current()
    if (!isOperator) stock.reload()
  }

  const effectiveStock = isOperator ? opStock : stock.state
  const suspended = stall.state.kind === 'ready' && stall.state.data.stall.state === 'SUSPENDED'

  return (
    <>
      <PageHeading>Stall</PageHeading>
      {stall.state.kind === 'ready' && (
        <p>
          {stall.state.data.stall.stall_name}
          {stall.state.data.stall.location ? `, ${stall.state.data.stall.location}` : ''}
          {stall.state.data.stall.operating_hours ? ` (${stall.state.data.stall.operating_hours})` : ''}
        </p>
      )}
      {stall.state.kind === 'error' && <ErrorState message={stall.state.message} onRetry={() => stall.reload({ quiet: false })} />}
      {isOperator && stall.state.kind === 'error' ? null : (
        <>
          {suspended && (
            <p role="alert" className="form-error">
              This stall is suspended. Handovers cannot be confirmed until an Admin reinstates it.
            </p>
          )}
          <div className="inline-list" role="tablist" aria-label="Stall sections" style={{ marginBottom: '1rem' }}>
            <button
              type="button"
              role="tab"
              aria-selected={tab === 'desk'}
              className={tab === 'desk' ? undefined : 'button-secondary'}
              onClick={() => setTab('desk')}
            >
              Desk
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === 'redemptions'}
              className={tab === 'redemptions' ? undefined : 'button-secondary'}
              onClick={() => setTab('redemptions')}
            >
              Redemptions
            </button>
          </div>

          {tab === 'redemptions' ? (
            <RedemptionsTab isOperator={isOperator} />
          ) : (
            <>
              <section aria-labelledby="stall-confirm-h">
                <h2 id="stall-confirm-h">Confirm a collection</h2>
                <form ref={form.formRef} onSubmit={onFind} noValidate aria-label="Find a collection">
                  <Field
                    id="stall-code"
                    label="Collection code"
                    value={code}
                    onChange={setCode}
                    error={codeError ?? form.fieldErrors.code}
                    autoComplete="off"
                    hint="The 6-character code on the participant's phone. Capitals do not matter."
                  />
                  <FormError message={form.formError} />
                  <RetryAfter message={form.retry.message} wait={form.retry.wait} />
                  <p>
                    <button type="submit" disabled={form.disabled}>
                      Find
                    </button>
                  </p>
                </form>
                {selected !== null && (
                  <ConfirmCard
                    key={selected.serial}
                    row={selected.row}
                    {...(selected.code !== undefined ? { code: selected.code } : {})}
                    onConfirmed={onConfirmed}
                    onDismiss={dismiss}
                  />
                )}
              </section>

              <section aria-labelledby="stall-waiting-h">
                <h2 id="stall-waiting-h">Waiting for collection</h2>
                {rows === null && holdsError === null && <Loading />}
                {holdsError !== null && (
                  <ErrorState message={rows === null ? holdsError : `${holdsError} The list may be out of date; it will try again in 10 seconds.`} onRetry={() => refreshHolds.current()} />
                )}
                {rows !== null &&
                  (rows.length === 0 ? (
                    <Empty>Nobody is waiting for a collection.</Empty>
                  ) : (
                    <DataTable
                      caption="Waiting for collection"
                      rows={rows}
                      rowKey={(r) => r.redemption}
                      columns={[
                        { header: 'Name', cell: (r) => r.participant_name },
                        { header: 'Item', cell: (r) => r.item.name },
                        { header: 'Price', cell: (r) => `${r.price_coins} coins` },
                        { header: 'Expires', cell: (r) => formatInstant(r.expires_at) },
                        {
                          header: 'Action',
                          cell: (r) => (
                            <button type="button" aria-label={`Open the card for ${r.participant_name}, ${r.item.name}`} onClick={() => open(r)}>
                              Select
                            </button>
                          ),
                        },
                      ]}
                    />
                  ))}
              </section>

              {!isOperator && <OwnSettlement />}

              {!isOperator && (
                <section aria-labelledby="stall-qr-h">
                  <h2 id="stall-qr-h">Show QR</h2>
                  {stall.state.kind === 'ready' && (
                    <>
                      <img
                        key={stall.state.data.stall.qr_rotated_at ?? 'qr'}
                        src={STALL_QR_URL}
                        alt={`QR code for ${stall.state.data.stall.stall_name}`}
                        style={{ width: '100%', maxWidth: '24rem', height: 'auto', background: '#ffffff', padding: '0.5rem', boxSizing: 'border-box' }}
                      />
                      <p>
                        <a href={STALL_QR_URL} target="_blank" rel="noopener noreferrer" className="tap-link">
                          Open the QR code to print it
                        </a>
                      </p>
                    </>
                  )}
                  {stall.state.kind === 'loading' && <Loading />}
                </section>
              )}

              <section aria-labelledby="stall-stock-h">
                <h2 id="stall-stock-h">Stock</h2>
                {effectiveStock.kind === 'loading' && <Loading />}
                {effectiveStock.kind === 'error' && <ErrorState message={effectiveStock.message} onRetry={() => stock.reload({ quiet: false })} />}
                {effectiveStock.kind === 'ready' &&
                  (effectiveStock.data.results.length === 0 ? (
                    <Empty>No items are assigned to this stall.</Empty>
                  ) : (
                    <DataTable
                      caption="Stock at this stall"
                      rows={effectiveStock.data.results}
                      rowKey={(r) => r.item.ref}
                      columns={[
                        { header: 'Item', cell: (r) => r.item.name },
                        { header: 'Free', cell: (r) => r.stock_remaining },
                        { header: 'Reserved', cell: (r) => r.reserved },
                        {
                          header: 'Level',
                          cell: (r) =>
                            r.out_of_stock ? (
                              <span className="badge badge-warn">Out of stock</span>
                            ) : r.low_stock ? (
                              <span className="badge badge-warn">Low stock</span>
                            ) : (
                              <span className="badge">OK</span>
                            ),
                        },
                      ]}
                    />
                  ))}
              </section>
            </>
          )}
        </>
      )}
    </>
  )
}
