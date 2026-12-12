import { getCirculation } from '../../api/analytics'
import type { Circulation as Report } from '../../api/analytics'
import { DataTable } from '../../components/DataTable'
import { Body, ComputedAt, ReportShell, number, useReport } from './shared'

const coins = (n: number) => `${number(n)} coins`
const SIDE = { ISSUED: 'Issued', REMOVED: 'Removed', ZERO: 'No balance effect' } as const

function Check({ report }: { report: Report }) {
  return (
    <section aria-label="Balance check">
      {report.balanced ? (
        <p role="status">The report balances: all three figures agree.</p>
      ) : (
        <div role="alert" className="form-error">
          <strong>The coin circulation does not balance.</strong> This is a defect to investigate. The three figures
          below should be equal.
          {report.unmapped.length > 0 && <> Some ledger entry types are not in the report: {report.unmapped.map((u) => u.type).join(', ')}.</>}
        </div>
      )}
      <DataTable
        caption="Balance check"
        rows={[
          { key: 'a', label: 'Issued minus removed', value: report.checks.issued_minus_removed },
          { key: 'b', label: 'Sum of participant balances', value: report.checks.balances_sum },
          { key: 'c', label: 'Sum of every ledger entry\u2019s effect', value: report.checks.entries_effect_sum },
        ]}
        rowKey={(r) => r.key}
        columns={[
          { header: 'Figure', cell: (r) => r.label },
          { header: 'Coins', cell: (r) => coins(r.value) },
        ]}
      />
    </section>
  )
}

function CirculationBody() {
  const { state, retry } = useReport(getCirculation, [])
  return (
    <>
      <Body state={state} retry={retry}>
        {(r) => (
          <>
            <ComputedAt at={r.computed_at} onRefresh={retry} />
            <Check report={r} />
            <DataTable
              caption="Coins by route"
              rows={r.lines}
              rowKey={(l) => l.key}
              columns={[
                { header: 'Line', cell: (l) => l.label },
                { header: 'Side', cell: (l) => SIDE[l.side] },
                { header: 'Entries', cell: (l) => number(l.entries) },
                { header: 'Coins', cell: (l) => (l.side === 'ZERO' ? '\u2014' : coins(l.coins)) },
              ]}
            />
            <ul className="plain-list" aria-label="Totals">
              <li>Issued in total: {coins(r.issued_total)}</li>
              <li>Removed in total: {coins(r.removed_total)}</li>
              <li>Still in circulation: {coins(r.in_circulation)} ({coins(r.held)} held, {coins(r.spendable)} spendable)</li>
              <li>Purchased: {coins(r.purchased)}</li>
              <li>Earned: {coins(r.earned)}</li>
              <li>Coin value of remaining inventory: {coins(r.inventory_value)}</li>
              {r.circulation_exceeds_inventory && <li role="alert">Spendable coins exceed the inventory by {coins(r.excess_over_inventory)}.</li>}
              <li>
                Rounding surplus from team coin splitting:{' '}
                {r.rounding_surplus.available ? coins(r.rounding_surplus.coins) : 'No data yet (teams are not built)'}
              </li>
            </ul>
          </>
        )}
      </Body>
    </>
  )
}

export function Circulation() {
  return (
    <ReportShell title="Coin circulation">
      <CirculationBody />
    </ReportShell>
  )
}
