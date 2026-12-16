import { useState } from 'react'
import { ApiError } from '../../api/errors'
import { saveBlob } from '../../api/blobs'
import { presentError } from '../../api/messages'
import {
  INVENTORY_EXPORT_FILENAME,
  SETTLEMENT_EXPORT_FILENAME,
  exportInventoryReport,
  exportSettlement,
  getAllSettlement,
  getReconciliation,
} from '../../api/redemption'
import type { ReconFlag, ReconRow } from '../../api/redemption'
import { can } from '../../auth/capabilities'
import { DataTable } from '../../components/DataTable'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { Toast } from '../../components/Toast'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { useLoad } from '../../hooks/useLoad'
import { useDelayedToast } from '../../hooks/useDelayedToast'

// Slice 4.12b1 (plan 4.12b1 section 4; FR-RDM-27, FR-RDM-28): settlement across stalls and the reconciliation of coins
// debited against stock dispensed, for Admin and Coin Manager (MANAGE_INVENTORY). The two CSV exports are Admin only
// (MANAGE_VENDORS). Nothing is kept on the device: every figure is read from the server and the CSV is saved, not stored.

const FLAG_LABELS: Record<ReconFlag, string> = {
  COINS_WITHOUT_STOCK: 'Coins debited, no stock left',
  STOCK_WITHOUT_COINS: 'Stock left, no coins debited',
  AMOUNT_MISMATCH: 'Amounts differ',
  STOCK_ADJUSTED: 'Stock adjusted (listed, not a divergence)',
}

export function Settlement() {
  return <NavGate path="/settlement">{(role) => <SettlementPage isAdmin={can(role, 'MANAGE_VENDORS')} />}</NavGate>
}

function SettlementPage({ isAdmin }: { isAdmin: boolean }) {
  const [divergentOnly, setDivergentOnly] = useState(false)
  const [toast, notify] = useDelayedToast()
  const [exportError, setExportError] = useState<string | null>(null)
  const [exporting, setExporting] = useState(false)
  const stalls = useLoad(() => getAllSettlement(), [])
  const recon = useLoad(() => getReconciliation(divergentOnly), [divergentOnly])

  async function onExport(run: typeof exportSettlement, filename: string) {
    if (exporting) return
    setExporting(true)
    setExportError(null)
    try {
      const { blob } = await run()
      saveBlob(blob, filename)
      notify('Export downloaded.')
    } catch (error) {
      setExportError(error instanceof ApiError ? presentError(error).message : 'Something went wrong. Try again.')
    } finally {
      setExporting(false)
    }
  }

  return (
    <>
      <PageHeading>Settlement</PageHeading>
      <Toast message={toast} />
      {isAdmin && (
        <div className="inline-list">
          <button type="button" className="button-secondary" disabled={exporting} onClick={() => onExport(exportSettlement, SETTLEMENT_EXPORT_FILENAME)}>
            Export settlement (CSV)
          </button>
          <button type="button" className="button-secondary" disabled={exporting} onClick={() => onExport(exportInventoryReport, INVENTORY_EXPORT_FILENAME)}>
            Export inventory (CSV)
          </button>
        </div>
      )}
      {exportError !== null && (
        <p role="alert" className="form-error">
          {exportError}
        </p>
      )}

      <section aria-labelledby="settle-stalls-h">
        <h2 id="settle-stalls-h">By stall</h2>
        {stalls.state.kind === 'loading' && <Loading />}
        {stalls.state.kind === 'error' && <ErrorState message={stalls.state.message} onRetry={() => stalls.reload({ quiet: false })} />}
        {stalls.state.kind === 'ready' &&
          (stalls.state.data.results.length === 0 ? (
            <Empty>There are no stalls yet.</Empty>
          ) : (
            <>
              <p>
                All stalls: {stalls.state.data.totals.redemptions_completed} handovers, {stalls.state.data.totals.coins_redeemed} coins redeemed,{' '}
                {stalls.state.data.totals.items_dispensed.total} items dispensed.
              </p>
              <DataTable
                caption="Settlement by stall"
                columns={[
                  { header: 'Stall', cell: (r) => r.stall.stall_name },
                  { header: 'Handovers', cell: (r) => r.redemptions_completed },
                  { header: 'Coins redeemed', cell: (r) => r.coins_redeemed },
                  { header: 'Items dispensed', cell: (r) => r.items_dispensed.total },
                ]}
                rows={stalls.state.data.results}
                rowKey={(r) => r.stall.ref}
              />
            </>
          ))}
      </section>

      <section aria-labelledby="settle-recon-h">
        <h2 id="settle-recon-h">Reconciliation</h2>
        <label>
          <input type="checkbox" checked={divergentOnly} onChange={(e) => setDivergentOnly(e.target.checked)} /> Show only divergent rows
        </label>
        {recon.state.kind === 'loading' && <Loading />}
        {recon.state.kind === 'error' && <ErrorState message={recon.state.message} onRetry={() => recon.reload({ quiet: false })} />}
        {recon.state.kind === 'ready' && (
          <>
            <p role="status">
              {recon.state.data.summary.divergent_rows} divergent, {recon.state.data.summary.adjusted_rows} adjusted, of {recon.state.data.summary.rows} rows.
              {recon.state.data.summary.unattributed_debits ? ` ${recon.state.data.summary.unattributed_debits} ledger debits belong to no redemption.` : ''}
            </p>
            {recon.state.data.results.length === 0 ? (
              <Empty>No rows to show.</Empty>
            ) : (
              <DataTable<ReconRow>
                caption="Coins against stock"
                columns={[
                  { header: 'Stall', cell: (r) => r.stall?.stall_name ?? 'Shared pool' },
                  { header: 'Item', cell: (r) => r.item.name },
                  { header: 'Coins (net)', cell: (r) => r.coins_net },
                  { header: 'Expected', cell: (r) => r.expected_coins },
                  { header: 'Units', cell: (r) => r.units_dispensed },
                  { header: 'Difference', cell: (r) => r.difference_coins },
                  { header: 'Status', cell: (r) => (r.flags.length === 0 ? 'Reconciled' : r.flags.map((f) => FLAG_LABELS[f]).join('; ')) },
                ]}
                rows={recon.state.data.results}
                rowKey={(r) => `${r.stall?.ref ?? 'shared'}:${r.item.ref}`}
              />
            )}
          </>
        )}
      </section>
    </>
  )
}
