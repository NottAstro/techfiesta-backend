import { useState } from 'react'
import type { FormEvent } from 'react'
import { useSearchParams } from 'react-router'
import { ISSUED_LINES, RECORDS_PAGE_SIZE, getIssuedCoinRecords, getRedemptionRecords } from '../../api/analytics'
import type { RecordFilters, RecordsAnswer } from '../../api/analytics'
import { DataTable } from '../../components/DataTable'
import type { Column } from '../../components/DataTable'
import { Pagination } from '../../components/Pagination'
import { Body, ComputedAt, ReportShell, dayLabel, number, useReport } from './shared'

// FR-ANL-3: the records behind "Total coins issued" and "Total redemptions". The filters live in the address
// (a dashboard figure links here with them); they are dates, references and a line key, never anything that
// identifies a person. The server filters and pages; the totals shown are the server's.

type FilterName = 'from' | 'to' | 'vendor' | 'item' | 'line'

function useFilters(names: readonly FilterName[]) {
  const [params, setParams] = useSearchParams()
  const filters: RecordFilters = {}
  for (const name of names) filters[name] = params.get(name) || undefined
  const page = Number(params.get('page') ?? 1)
  filters.page = Number.isSafeInteger(page) && page > 1 ? page : undefined
  const query = params.toString()
  /** Changing a filter starts again from page 1. */
  const apply = (values: Partial<Record<FilterName, string>>) => {
    const next = new URLSearchParams()
    for (const name of names) {
      const value = (values[name] ?? '').trim()
      if (value) next.set(name, value)
    }
    setParams(next)
  }
  const go = (target: number) => {
    const next = new URLSearchParams(params)
    if (target > 1) next.set('page', String(target))
    else next.delete('page')
    setParams(next)
  }
  return { filters, query, apply, go }
}

type Field = { name: FilterName; label: string; type: 'date' | 'text' } | { name: FilterName; label: string; type: 'select'; options: ReadonlyArray<readonly [string, string]> }

/** Applied on submit, so a half-typed reference is never sent. Keyed by the address, so it follows Back. */
function Filters({ fields, initial, apply }: { fields: readonly Field[]; initial: RecordFilters; apply: (values: Partial<Record<FilterName, string>>) => void }) {
  const [values, setValues] = useState<Partial<Record<FilterName, string>>>(() =>
    Object.fromEntries(fields.map((f) => [f.name, initial[f.name] ?? ''])),
  )
  const set = (name: FilterName, value: string) => setValues((v) => ({ ...v, [name]: value }))
  const submit = (event: FormEvent) => {
    event.preventDefault()
    apply(values)
  }
  return (
    <form aria-label="Filters" onSubmit={submit}>
      {fields.map((f) => (
        <label key={f.name}>
          {f.label}{' '}
          {f.type === 'select' ? (
            <select value={values[f.name] ?? ''} onChange={(e) => set(f.name, e.target.value)}>
              <option value="">All</option>
              {f.options.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          ) : (
            <input type={f.type} value={values[f.name] ?? ''} onChange={(e) => set(f.name, e.target.value)} />
          )}
        </label>
      ))}
      <button type="submit">Apply filters</button>{' '}
      <button type="button" onClick={() => apply({})}>
        Clear filters
      </button>
    </form>
  )
}

interface RecordsProps<T> {
  fields: readonly Field[]
  load: (filters: RecordFilters) => Promise<RecordsAnswer<T>>
  noun: string
  caption: string
  rowKey: (row: T) => string
  columns: ReadonlyArray<Column<T>>
}

function Records<T>({ fields, load, noun, caption, rowKey, columns }: RecordsProps<T>) {
  const { filters, query, apply, go } = useFilters(fields.map((f) => f.name))
  const { state, retry } = useReport(() => load(filters), [query])
  return (
    <>
      <Filters key={fields.map((f) => filters[f.name] ?? '').join('|')} fields={fields} initial={filters} apply={apply} />
      <Body state={state} retry={retry}>
        {(data) => (
          <>
            <ComputedAt at={data.computed_at} onRefresh={retry} />
            <p>
              {number(data.count)} {noun}, {number(data.total_coins)} coins.
            </p>
            {data.results.length === 0 ? (
              <p>No records match.</p>
            ) : (
              <DataTable caption={caption} rows={data.results} rowKey={rowKey} columns={columns} />
            )}
            <Pagination page={filters.page ?? 1} pageSize={RECORDS_PAGE_SIZE} count={data.count} onPage={go} />
          </>
        )}
      </Body>
    </>
  )
}

const DATES: readonly Field[] = [
  { name: 'from', label: 'From', type: 'date' },
  { name: 'to', label: 'To', type: 'date' },
]

export function RedemptionRecords() {
  return (
    <ReportShell title="Redemptions">
      <p>Confirmed redemptions, newest first. Dates are Asia/Kolkata days, by when the stall confirmed.</p>
      <Records
        fields={[{ name: 'vendor', label: 'Stall reference', type: 'text' }, { name: 'item', label: 'Item reference', type: 'text' }, ...DATES]}
        load={getRedemptionRecords}
        noun="redemptions"
        caption="Confirmed redemptions"
        rowKey={(r) => r.ref}
        columns={[
          { header: 'Redemption', cell: (r) => r.ref },
          { header: 'Participant', cell: (r) => r.unique_user_id ?? '\u2014' },
          { header: 'Stall', cell: (r) => `${r.stall.name} (${r.stall.ref})` },
          { header: 'Item', cell: (r) => `${r.item.name} (${r.item.ref})` },
          { header: 'Coins', cell: (r) => number(r.coins) },
          { header: 'Confirmed', cell: (r) => dayLabel(r.confirmed_at) },
          { header: 'Transaction', cell: (r) => r.transaction_id ?? '\u2014' },
        ]}
      />
    </ReportShell>
  )
}

export function IssuedCoinRecords() {
  return (
    <ReportShell title="Coins issued">
      <p>Every ledger entry that issued coins, newest first. Dates are Asia/Kolkata days.</p>
      <Records
        fields={[{ name: 'line', label: 'Route', type: 'select', options: ISSUED_LINES }, ...DATES]}
        load={getIssuedCoinRecords}
        noun="entries"
        caption="Entries that issued coins"
        rowKey={(r) => r.transaction_id}
        columns={[
          { header: 'Transaction', cell: (r) => r.transaction_id },
          { header: 'Participant', cell: (r) => r.unique_user_id ?? '\u2014' },
          { header: 'Route', cell: (r) => r.line_label },
          { header: 'Type', cell: (r) => r.type },
          { header: 'Coins', cell: (r) => number(r.coins) },
          { header: 'When', cell: (r) => dayLabel(r.created_at) },
        ]}
      />
    </ReportShell>
  )
}
