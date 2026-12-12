import { getOwnSettlement } from '../../api/redemption'
import { DataTable } from '../../components/DataTable'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { useLoad } from '../../hooks/useLoad'

// Slice 4.12b1 (FR-RDM-26): the stall's OWN settlement. Read from the server on every visit and kept nowhere on the
// device. The backend takes the stall from the session; this component sends no stall and no participant value.
export function OwnSettlement() {
  const load = useLoad(() => getOwnSettlement(), [])
  return (
    <section aria-labelledby="stall-settlement-h">
      <h2 id="stall-settlement-h">Settlement</h2>
      {load.state.kind === 'loading' && <Loading />}
      {load.state.kind === 'error' && <ErrorState message={load.state.message} onRetry={() => load.reload({ quiet: false })} />}
      {load.state.kind === 'ready' && (
        <>
          <p>
            Handovers completed: {load.state.data.settlement.redemptions_completed}. Coins redeemed: {load.state.data.settlement.coins_redeemed}.
            Items dispensed: {load.state.data.settlement.items_dispensed.total}.
          </p>
          {load.state.data.settlement.items_dispensed.by_item.length === 0 ? (
            <Empty>Nothing has been handed over yet.</Empty>
          ) : (
            <DataTable
              caption="Items dispensed"
              columns={[
                { header: 'Item', cell: (r) => r.item.name },
                { header: 'Units', cell: (r) => r.units },
              ]}
              rows={load.state.data.settlement.items_dispensed.by_item}
              rowKey={(r) => r.item.ref}
            />
          )}
        </>
      )}
    </section>
  )
}
