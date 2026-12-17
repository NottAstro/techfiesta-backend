import { useParams, useSearchParams } from 'react-router'
import { RECORDS_PAGE_SIZE, getRecordList } from '../../api/analytics'
import type { ColumnUnit, RecordList as Answer, RecordValue } from '../../api/analytics'
import { DataTable } from '../../components/DataTable'
import { Pagination } from '../../components/Pagination'
import { Body, ComputedAt, ReportShell, dayLabel, number, rupees, useReport } from './shared'

// FR-ANL-3: the records behind a dashboard figure. The address names the list and its filters (states,
// references, flags and dates, never anything that identifies a person); the server filters, pages, totals
// and names the columns. Each list also needs the capability of the module that owns its records.

function cell(value: RecordValue | undefined, unit: ColumnUnit): string {
  if (value === null || value === undefined || value === '') return '\u2014'
  if (unit === 'flag') return value ? 'Yes' : 'No'
  if (typeof value === 'number') return unit === 'paise' ? rupees(value) : number(value)
  return unit === 'time' ? dayLabel(String(value)) : String(value)
}

function summary(data: Answer): string {
  const parts = [`${number(data.count)} records`]
  const total = data.columns.find((c) => c.key === data.total_column)
  if (total && data.total !== null) parts.push(`${total.label} in total: ${cell(data.total, total.unit)}`)
  const matched = data.columns.find((c) => c.key === data.matched_column)
  if (matched && data.matched !== null) parts.push(`${matched.label}: ${number(data.matched)}`)
  return `${parts.join('. ')}.`
}

export function RecordList() {
  const { dataset = '' } = useParams()
  const [params, setParams] = useSearchParams()
  const query = params.toString()
  const requested = Number(params.get('page') ?? 1)
  const page = Number.isSafeInteger(requested) && requested > 1 ? requested : 1
  const { state, retry } = useReport(() => getRecordList(dataset, query), [dataset, query])
  const filters = [...params].filter(([name]) => name !== 'page' && name !== 'as_of')
  const go = (target: number) => {
    const next = new URLSearchParams(params)
    if (target > 1) next.set('page', String(target))
    else next.delete('page')
    setParams(next)
  }
  return (
    <ReportShell title={state.kind === 'ready' ? state.data.title : 'Records'}>
      {filters.length > 0 && <p>Filtered by {filters.map(([name, value]) => `${name}: ${value}`).join(', ')}.</p>}
      <Body state={state} retry={retry}>
        {(data) => (
          <>
            <ComputedAt at={data.computed_at} onRefresh={retry} />
            <p>{summary(data)}</p>
            {data.results.length === 0 ? (
              <p>No records match.</p>
            ) : (
              <DataTable
                caption={data.title}
                rows={data.results.map((row, index) => ({ row, index }))}
                rowKey={(r) => String(r.index)}
                columns={data.columns.map((c) => ({ header: c.label, cell: (r: { row: Answer['results'][number] }) => cell(r.row[c.key], c.unit) }))}
              />
            )}
            <Pagination page={page} pageSize={RECORDS_PAGE_SIZE} count={data.count} onPage={go} />
          </>
        )}
      </Body>
    </ReportShell>
  )
}
