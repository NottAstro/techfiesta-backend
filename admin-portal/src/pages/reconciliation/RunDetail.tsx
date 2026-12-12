import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { getRun, rupees } from '../../api/reconciliation'
import type { RunItem } from '../../api/reconciliation'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { Pagination } from '../../components/Pagination'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { useLoad } from '../../hooks/useLoad'
import { Explain } from './Reconciliation'
import { AcknowledgeDialog, ApplyDialog } from './shared'

// Slice 4.14b1: one run and its items. A GATEWAY_ONLY item with a payment can be applied (the normal
// confirmation path, with a reason); every other item is explained.

const PAGE_SIZE = 100

export function RunDetail() {
  return <NavGate path="/reconciliation">{() => <Detail />}</NavGate>
}

function Detail() {
  const { ref = '' } = useParams()
  const [page, setPage] = useState(1)
  const [subject, setSubject] = useState<string | null>(null)
  const [payment, setPayment] = useState<string | null>(null)
  const load = useLoad(() => getRun(ref, page), [ref, page])
  return (
    <>
      <PageHeading>{`Reconciliation run ${ref}`}</PageHeading>
      <p>
        <Link to="/reconciliation">Back to reconciliation</Link>
      </p>
      {load.state.kind === 'loading' && <Loading />}
      {load.state.kind === 'error' && <ErrorState message={load.state.message} onRetry={load.state.noAccess ? undefined : () => load.reload({ quiet: false })} />}
      {load.state.kind === 'ready' && (
        <>
          <p>
            {load.state.data.run.flow}, {load.state.data.run.scope === 'FULL' ? 'full' : 'window'} run, {load.state.data.run.state.toLowerCase()}
            {load.state.data.run.finished_at ? ` at ${formatInstant(load.state.data.run.finished_at)}` : ''}.{' '}
            {load.state.data.run.current ? 'Up to date.' : 'Payments changed after this run, or it did not finish.'}
          </p>
          {load.state.data.results.length === 0 && <Empty>This run found no difference.</Empty>}
          {load.state.data.results.length > 0 && (
            <>
              <DataTable<RunItem>
                caption="Differences"
                rowKey={(r) => `${r.subject_key}|${r.gateway_payment_id ?? ''}|${r.gateway_order_id ?? ''}`}
                rows={load.state.data.results}
                columns={[
                  { header: 'Kind', cell: (r) => r.class },
                  { header: 'Payment', cell: (r) => r.payment ?? '—' },
                  { header: 'Our amount', cell: (r) => rupees(r.system_amount_paise) },
                  { header: 'Gateway amount', cell: (r) => rupees(r.gateway_amount_paise) },
                  {
                    header: 'Action',
                    cell: (r) => (
                      <>
                        {r.class === 'GATEWAY_ONLY' && r.payment !== null && (
                          <button type="button" aria-label={`Apply ${r.payment}`} onClick={() => setPayment(r.payment)}>
                            Apply missed payment
                          </button>
                        )}{' '}
                        <Explain subjectKey={r.subject_key} done={r.acknowledgement} onExplain={setSubject} />
                      </>
                    ),
                  },
                ]}
              />
              <Pagination page={page} pageSize={PAGE_SIZE} count={load.state.data.count} onPage={setPage} />
            </>
          )}
        </>
      )}
      <AcknowledgeDialog subjectKey={subject} onClose={() => setSubject(null)} onDone={() => load.reload({ quiet: true })} />
      <ApplyDialog paymentRef={payment} onClose={() => setPayment(null)} onDone={() => load.reload({ quiet: true })} />
    </>
  )
}
