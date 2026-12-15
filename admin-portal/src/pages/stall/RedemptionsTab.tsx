import { useState } from 'react'
import { listVendorRedemptions } from '../../api/redemption'
import type { VendorRedemptionRow } from '../../api/redemption'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { Pagination } from '../../components/Pagination'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { useLoad } from '../../hooks/useLoad'

const PAGE_SIZE = 50

/** Slice 4.12b2 (§D.8; O-5a, AT-RDM-11): Redemptions history tab on `/stall`. */
export function RedemptionsTab({ isOperator }: { isOperator: boolean }) {
  const [stateFilter, setStateFilter] = useState<string>(isOperator ? 'CONFIRMED' : '')
  const [methodFilter, setMethodFilter] = useState<string>('')
  const [page, setPage] = useState(1)

  const list = useLoad(
    () =>
      listVendorRedemptions({
        state: isOperator ? 'CONFIRMED' : stateFilter || undefined,
        method: methodFilter || undefined,
        page,
      }),
    [isOperator, stateFilter, methodFilter, page],
  )

  return (
    <section aria-labelledby="stall-redemptions-h">
      <h2 id="stall-redemptions-h">Redemptions</h2>
      {isOperator && <p role="note">Showing only your own confirmations under this assignment.</p>}

      <div className="inline-list" style={{ gap: '0.75rem', marginBottom: '1rem', flexWrap: 'wrap' }}>
        {!isOperator && (
          <div>
            <label htmlFor="rdm-state">State</label>
            <select
              id="rdm-state"
              value={stateFilter}
              onChange={(e) => {
                setStateFilter(e.target.value)
                setPage(1)
              }}
            >
              <option value="">All states</option>
              <option value="CONFIRMED">Confirmed</option>
              <option value="PENDING">Pending</option>
              <option value="CANCELLED">Cancelled</option>
              <option value="EXPIRED">Expired</option>
            </select>
          </div>
        )}
        <div>
          <label htmlFor="rdm-method">Method</label>
          <select
            id="rdm-method"
            value={methodFilter}
            onChange={(e) => {
              setMethodFilter(e.target.value)
              setPage(1)
            }}
          >
            <option value="">All methods</option>
            <option value="CODE">Code</option>
            <option value="SELECTION">Selection</option>
          </select>
        </div>
      </div>

      {list.state.kind === 'loading' && <Loading />}
      {list.state.kind === 'error' && (
        <ErrorState message={list.state.message} onRetry={() => list.reload({ quiet: false })} />
      )}
      {list.state.kind === 'ready' &&
        (list.state.data.results.length === 0 ? (
          <Empty>No matching redemptions.</Empty>
        ) : (
          <>
            <DataTable
              caption="Stall redemptions"
              rows={list.state.data.results}
              rowKey={(r: VendorRedemptionRow) => r.redemption}
              columns={[
                { header: 'Reference', cell: (r) => r.redemption },
                { header: 'Participant', cell: (r) => r.participant_name },
                { header: 'Item', cell: (r) => r.item.name },
                { header: 'Coins', cell: (r) => r.price_coins },
                { header: 'State', cell: (r) => r.state },
                { header: 'Method', cell: (r) => r.method ?? '—' },
                ...(!isOperator
                  ? [{ header: 'Operator', cell: (r: VendorRedemptionRow) => r.operator?.name ?? '—' }]
                  : []),
                {
                  header: 'Confirmed',
                  cell: (r) => (r.confirmed_at ? formatInstant(r.confirmed_at) : '—'),
                },
              ]}
            />
            <Pagination page={page} pageSize={PAGE_SIZE} count={list.state.data.count} onPage={setPage} />
          </>
        ))}
    </section>
  )
}
