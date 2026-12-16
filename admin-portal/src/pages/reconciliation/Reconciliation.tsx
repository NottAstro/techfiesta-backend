import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { getOrders, getShortfalls, getSummary, getVendors, rupees, startRun } from '../../api/reconciliation'
import type { Flow, OrderFinding, Shortfall, VendorDivergence } from '../../api/reconciliation'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { FormError } from '../../components/FormError'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { useLoad } from '../../hooks/useLoad'
import { AcknowledgeDialog, DISPOSITION_LABEL, refusalText } from './shared'

// Slice 4.14b1 (plan B.8): the reconciliation overview. Three flow cards with a run button (polled until the run
// ends), the order checks and the shortfalls, each with "Explain". Admin only (MANAGE_RECONCILIATION).

export const POLL_MS = 3000
const VENDOR_FLAG: Record<string, string> = {
  COINS_WITHOUT_STOCK: 'Coins taken, nothing handed out',
  STOCK_WITHOUT_COINS: 'Item handed out, no coins kept',
  AMOUNT_MISMATCH: 'Coins do not match the price',
  STOCK_ADJUSTED: 'Stock was adjusted',
  UNATTRIBUTED_DEBIT: 'Coins taken with no redemption',
}
const FLOW_LABEL: Record<Flow, string> = { REGISTRATION: 'Registrations', TOPUP: 'Top-ups', ACCOMMODATION: 'Accommodation' }

export function Reconciliation() {
  return <NavGate path="/reconciliation">{() => <Overview />}</NavGate>
}

function Overview() {
  const summary = useLoad(getSummary, [])
  const orders = useLoad(() => getOrders(), [])
  const shortfalls = useLoad(() => getShortfalls(), [])
  const [vendorsAfter, setVendorsAfter] = useState<string | undefined>(undefined)
  const vendors = useLoad(() => getVendors(vendorsAfter), [vendorsAfter])
  const [subject, setSubject] = useState<string | null>(null)
  const [runError, setRunError] = useState<string | null>(null)
  const [starting, setStarting] = useState<Flow | null>(null)

  const active = summary.state.kind === 'ready' && Object.values(summary.state.data.flows).some((f) => f.latest_run && (f.latest_run.state === 'QUEUED' || f.latest_run.state === 'RUNNING'))
  useEffect(() => {
    if (!active) return
    const timer = window.setTimeout(() => summary.reload({ quiet: true }), POLL_MS)
    return () => window.clearTimeout(timer)
  }, [active, summary])

  async function launch(flow: Flow) {
    setRunError(null)
    setStarting(flow)
    try {
      await startRun(flow)
      summary.reload({ quiet: true })
    } catch (error) {
      setRunError(refusalText(error))
    } finally {
      setStarting(null)
    }
  }
  const refresh = () => {
    summary.reload({ quiet: true })
    orders.reload({ quiet: true })
    shortfalls.reload({ quiet: true })
    vendors.reload({ quiet: true })
  }

  return (
    <>
      <PageHeading>Reconciliation</PageHeading>
      <p>
        Compare payments with the gateway, check orders and coin shortfalls, and explain what is left. <Link to="/closeout">Go to the close-out</Link>.
      </p>
      <FormError message={runError} />
      {summary.state.kind === 'loading' && <Loading />}
      {summary.state.kind === 'error' && <ErrorState message={summary.state.message} onRetry={summary.state.noAccess ? undefined : () => summary.reload({ quiet: false })} />}
      {summary.state.kind === 'ready' && (
        <section aria-label="Flows">
          {(Object.keys(FLOW_LABEL) as Flow[]).map((flow) => {
            const card = summary.state.kind === 'ready' ? summary.state.data.flows[flow] : undefined
            const run = card?.latest_run ?? null
            const busy = run !== null && (run.state === 'QUEUED' || run.state === 'RUNNING')
            return (
              <article key={flow} aria-label={FLOW_LABEL[flow]} className="card">
                <h2>{FLOW_LABEL[flow]}</h2>
                {run === null ? (
                  <p>No run yet.</p>
                ) : (
                  <p>
                    Latest run <Link to={`/reconciliation/runs/${run.ref}`}>{run.ref}</Link>: {run.state === 'DONE' ? (run.current ? 'finished, up to date' : 'finished, out of date') : run.state === 'FAILED' ? `failed (${run.error_code ?? 'error'})` : run.state === 'RUNNING' ? 'running' : 'waiting to start'}
                    {run.finished_at ? ` at ${formatInstant(run.finished_at)}` : ''}.
                    {run.counts.total !== undefined && ` ${run.counts.total} differences.`}
                    {run.counts.refetch_capped && ' The run was capped: run it again.'}
                  </p>
                )}
                <p>Not yet explained: {card?.unacknowledged ?? 0}</p>
                <button type="button" disabled={busy || starting === flow} onClick={() => launch(flow)}>
                  {busy ? 'Running…' : 'Run reconciliation'}
                </button>
              </article>
            )
          })}
        </section>
      )}

      <h2>Order checks</h2>
      {orders.state.kind === 'loading' && <Loading />}
      {orders.state.kind === 'error' && <ErrorState message={orders.state.message} onRetry={orders.state.noAccess ? undefined : () => orders.reload({ quiet: false })} />}
      {orders.state.kind === 'ready' && orders.state.data.results.length === 0 && <Empty>No order discrepancy.</Empty>}
      {orders.state.kind === 'ready' && orders.state.data.results.length > 0 && (
        <DataTable<OrderFinding>
          caption="Order discrepancies"
          rowKey={(r) => r.subject_key}
          rows={orders.state.data.results}
          columns={[
            { header: 'Order', cell: (r) => r.order },
            { header: 'Problem', cell: (r) => r.label },
            { header: 'Order total', cell: (r) => rupees(r.total_paise) },
            { header: 'Gateway amount', cell: (r) => rupees(r.gateway_amount_paise) },
            { header: 'Explanation', cell: (r) => <Explain subjectKey={r.subject_key} done={r.acknowledgement} onExplain={setSubject} /> },
          ]}
        />
      )}

      <h2>Shortfalls</h2>
      {shortfalls.state.kind === 'loading' && <Loading />}
      {shortfalls.state.kind === 'error' && <ErrorState message={shortfalls.state.message} onRetry={shortfalls.state.noAccess ? undefined : () => shortfalls.reload({ quiet: false })} />}
      {shortfalls.state.kind === 'ready' && shortfalls.state.data.results.length === 0 && <Empty>No shortfall.</Empty>}
      {shortfalls.state.kind === 'ready' && shortfalls.state.data.results.length > 0 && (
        <>
          <p>
            {shortfalls.state.data.entries} entries, {shortfalls.state.data.coins} coins could not be taken back.
          </p>
          <DataTable<Shortfall>
            caption="Shortfalls"
            rowKey={(r) => r.subject_key}
            rows={shortfalls.state.data.results}
            columns={[
              { header: 'Entry', cell: (r) => r.entry },
              { header: 'Participant', cell: (r) => r.participant },
              { header: 'Type', cell: (r) => r.type },
              { header: 'Amount', cell: (r) => r.amount },
              { header: 'Shortfall', cell: (r) => r.shortfall },
              { header: 'Explanation', cell: (r) => <Explain subjectKey={r.subject_key} done={r.acknowledgement} onExplain={setSubject} /> },
            ]}
          />
        </>
      )}
      <h2>Vendor divergences</h2>
      {vendors.state.kind === 'loading' && <Loading />}
      {vendors.state.kind === 'error' && <ErrorState message={vendors.state.message} onRetry={vendors.state.noAccess ? undefined : () => vendors.reload({ quiet: false })} />}
      {vendors.state.kind === 'ready' && vendors.state.data.results.length === 0 && <Empty>{vendorsAfter === undefined ? 'No vendor divergence.' : 'No more rows.'}</Empty>}
      {vendors.state.kind === 'ready' && vendors.state.data.results.length > 0 && (
        <>
          <p>Coins taken against stock handed out. A new movement on the same stall and item needs a new explanation.</p>
          <DataTable<VendorDivergence>
            caption="Vendor divergences"
            rowKey={(r) => r.subject_key}
            rows={vendors.state.data.results}
            columns={[
              { header: 'Stall', cell: (r) => r.stall ?? '—' },
              { header: 'Item or entry', cell: (r) => r.item ?? r.entry },
              { header: 'Problem', cell: (r) => r.flags.map((f) => VENDOR_FLAG[f] ?? f).join(', ') },
              { header: 'Coins kept', cell: (r) => r.coins_net ?? '—' },
              { header: 'Coins expected', cell: (r) => r.expected_coins ?? '—' },
              { header: 'Explanation', cell: (r) => <Explain subjectKey={r.subject_key} done={r.acknowledgement} onExplain={setSubject} /> },
            ]}
          />
        </>
      )}
      {vendorsAfter !== undefined && (
        <button type="button" className="button-secondary" onClick={() => setVendorsAfter(undefined)}>
          First vendor rows
        </button>
      )}
      {vendors.state.kind === 'ready' && vendors.state.data.next !== null && (
        <button type="button" className="button-secondary" onClick={() => setVendorsAfter((vendors.state.kind === 'ready' && vendors.state.data.next) || undefined)}>
          Next vendor rows
        </button>
      )}
      <AcknowledgeDialog subjectKey={subject} onClose={() => setSubject(null)} onDone={refresh} />
    </>
  )
}

export function Explain({ subjectKey, done, onExplain }: { subjectKey: string; done: { disposition: keyof typeof DISPOSITION_LABEL } | null; onExplain: (key: string) => void }) {
  if (done !== null) return <>{DISPOSITION_LABEL[done.disposition]}</>
  return (
    <button type="button" className="button-secondary" aria-label={`Explain ${subjectKey}`} onClick={() => onExplain(subjectKey)}>
      Explain
    </button>
  )
}
