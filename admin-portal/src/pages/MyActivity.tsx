import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { fetchOwnHistory } from '../api/audit'
import type { OwnAuditRow, OwnHistoryQuery } from '../api/audit'
import { ApiError } from '../api/errors'
import { presentError } from '../api/messages'
import { Field } from '../components/Field'
import { PageHeading } from '../components/PageHeading'
import { Pagination } from '../components/Pagination'
import { RetryAfter } from '../components/RetryAfter'
import { Empty, ErrorState, Loading } from '../components/states/States'
import { useRetryAfter } from '../hooks/useRetryAfter'

// SUBJECT TO CP-Z: the audit-reading contract (GET /api/audit/mine) is provisional, OD-39. If the contract
// changes, this screen and src/api/audit.ts change with it.

const PAGE_SIZE = 25

type State =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'filter-error' }
  | { kind: 'ready'; rows: OwnAuditRow[]; count: number }

function when(iso: string): string {
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })
}

export function MyActivity() {
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [applied, setApplied] = useState<OwnHistoryQuery>({ page: 1, page_size: PAGE_SIZE })
  const [state, setState] = useState<State>({ kind: 'loading' })
  const [filterErrors, setFilterErrors] = useState<Record<string, string>>({})
  const [attempt, setAttempt] = useState(0)
  const [quiet, setQuiet] = useState(false) // a page change keeps the table and pager on screen
  const [pending, setPending] = useState(false)
  const retry = useRetryAfter()

  const load = useCallback(() => {
    setQuiet(false)
    setAttempt((n) => n + 1)
  }, [])

  useEffect(() => {
    let cancelled = false
    if (!quiet) setState({ kind: 'loading' })
    setPending(true)
    fetchOwnHistory(applied)
      .then((page) => {
        if (cancelled) return
        setPending(false)
        setFilterErrors({})
        setState({ kind: 'ready', rows: page.results, count: page.count })
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setPending(false)
        if (!(error instanceof ApiError)) {
          setState({ kind: 'error', message: 'Something went wrong. Try again.' })
          return
        }
        const shown = presentError(error)
        if (error.code === 'VALIDATION_FAILED' && (error.errors.from || error.errors.to)) {
          setFilterErrors(error.errors)
          setState({ kind: 'filter-error' })
          return
        }
        if (shown.action === 'rate-limited') retry.start(error.retryAfter)
        setState({ kind: 'error', message: shown.message })
      })
    return () => {
      cancelled = true
    }
    // `quiet` only says how to show a load; it must not trigger one.
  }, [applied, attempt])

  function onApply(event: FormEvent) {
    event.preventDefault()
    setQuiet(false)
    setApplied({ from, to, page: 1, page_size: PAGE_SIZE })
  }

  function onPage(p: number) {
    setQuiet(true) // keep the table and pager mounted so focus survives the page change
    setApplied({ ...applied, page: p })
  }

  const page = applied.page ?? 1

  return (
    <>
      <PageHeading>My activity</PageHeading>
      <form onSubmit={onApply} noValidate>
        <Field id="from" label="From date" type="date" value={from} onChange={setFrom} error={filterErrors.from} />
        <Field id="to" label="To date" type="date" value={to} onChange={setTo} error={filterErrors.to} />
        <button type="submit">Apply</button>
      </form>
      <RetryAfter message={retry.message} wait={retry.wait} />
      {state.kind === 'loading' && <Loading />}
      {state.kind === 'error' && <ErrorState message={state.message} onRetry={retry.wait > 0 ? undefined : load} />}
      {state.kind === 'ready' && state.rows.length === 0 && <Empty>No activity in this period.</Empty>}
      {state.kind === 'ready' && state.rows.length > 0 && (
        <>
          <table aria-busy={pending}>
            <caption>Your actions, newest first</caption>
            <thead>
              <tr>
                <th scope="col">When (IST)</th>
                <th scope="col">Action</th>
                <th scope="col">Module</th>
                <th scope="col">Reason</th>
                <th scope="col">Status change</th>
              </tr>
            </thead>
            <tbody>
              {state.rows.map((row) => (
                <tr key={row.audit_id}>
                  <td>{when(row.created_at)}</td>
                  <td>{row.action}</td>
                  <td>{row.module}</td>
                  <td>{row.reason || '—'}</td>
                  <td>{row.previous_status || row.new_status ? `${row.previous_status || '—'} → ${row.new_status || '—'}` : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <Pagination page={page} pageSize={PAGE_SIZE} count={state.count} busy={pending} onPage={onPage} />
        </>
      )}
    </>
  )
}
