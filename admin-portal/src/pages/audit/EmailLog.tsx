import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router'
import { listEmailLog } from '../../api/emailTemplates'
import type { EmailLogFilters, EmailLogRow } from '../../api/emailTemplates'
import { ApiError } from '../../api/errors'
import { presentError } from '../../api/messages'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { Field, SelectField } from '../../components/Field'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { Pagination } from '../../components/Pagination'
import { RetryAfter } from '../../components/RetryAfter'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { useRetryAfter } from '../../hooks/useRetryAfter'

// Plan 4.7a section 13 (ET-18): the read-only email log. Every value is rendered as text.

const PAGE_SIZE = 25
const EMPTY: Record<keyof EmailLogFilters, string> = { template: '', state: '', trigger: '', recipient: '', account: '', correlation_id: '', from: '', to: '' }

type State =
  | { kind: 'loading' }
  | { kind: 'error'; message: string; noAccess: boolean }
  | { kind: 'filter-error' }
  | { kind: 'ready'; rows: EmailLogRow[]; count: number }

/** ET-14: a version number, "Built-in" when rendered with the built-in text, or "—" when never rendered. */
export const versionLabel = (v: number | null, attempts: number) =>
  v !== null ? `v${v}` : attempts === 0 ? '—' : 'Built-in'
const when = (iso: string | null) => (iso === null ? '—' : formatInstant(iso))

export function EmailLog() {
  return <NavGate path="/audit">{() => <EmailLogPage />}</NavGate>
}

function EmailLogPage() {
  const [draft, setDraft] = useState<Record<keyof EmailLogFilters, string>>(EMPTY)
  const [applied, setApplied] = useState<EmailLogFilters>({})
  const [page, setPage] = useState(1)
  const [state, setState] = useState<State>({ kind: 'loading' })
  const [filterErrors, setFilterErrors] = useState<Record<string, string>>({})
  const [attempt, setAttempt] = useState(0)
  const [quiet, setQuiet] = useState(false)
  const [pending, setPending] = useState(false)
  const retry = useRetryAfter()
  const formRef = useRef<HTMLFormElement>(null)

  useEffect(() => {
    formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
  }, [filterErrors])

  useEffect(() => {
    let cancelled = false
    if (!quiet) setState({ kind: 'loading' })
    setPending(true)
    listEmailLog(applied, page, PAGE_SIZE)
      .then((result) => {
        if (cancelled) return
        setPending(false)
        if (result.results.length === 0 && page > 1) return setPage(1)
        setFilterErrors({})
        setState({ kind: 'ready', rows: result.results, count: result.count })
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setPending(false)
        if (!(error instanceof ApiError)) return setState({ kind: 'error', message: 'Something went wrong. Try again.', noAccess: false })
        if (error.code === 'NOT_FOUND' && page > 1) return setPage(1)
        if (error.code === 'VALIDATION_FAILED' && Object.keys(error.errors).length > 0) {
          setFilterErrors(error.errors)
          return setState({ kind: 'filter-error' })
        }
        const shown = presentError(error)
        if (shown.action === 'rate-limited') retry.start(error.retryAfter)
        setState({ kind: 'error', message: shown.action === 'no-access' ? error.message : shown.message, noAccess: shown.action === 'no-access' })
      })
    return () => {
      cancelled = true
    }
    // `quiet` only says how to show a load; it must not trigger one.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [applied, page, attempt])

  function onApply(event: FormEvent) {
    event.preventDefault()
    setQuiet(false)
    setPage(1)
    setApplied({ ...draft })
  }

  const set = (key: keyof EmailLogFilters) => (value: string) => setDraft((d) => ({ ...d, [key]: value }))
  const err = (key: string) => filterErrors[key]

  return (
    <>
      <PageHeading>Email log</PageHeading>
      <p>
        <Link to="/audit" className="tap-link">Back to the audit log</Link>
      </p>
      <form ref={formRef} onSubmit={onApply} noValidate>
        <Field id="email-template" label="Template" value={draft.template} onChange={set('template')} error={err('template')} hint="A template key, for example signup_otp." autoComplete="off" />
        <SelectField
          id="email-state"
          label="State"
          value={draft.state}
          onChange={set('state')}
          error={err('state')}
          options={[
            { value: '', label: 'Any' },
            { value: 'PENDING', label: 'Pending' },
            { value: 'SENT', label: 'Sent' },
            { value: 'FAILED', label: 'Failed' },
          ]}
        />
        <Field id="email-trigger" label="Trigger" value={draft.trigger} onChange={set('trigger')} error={err('trigger')} autoComplete="off" />
        <Field id="email-recipient" label="Recipient" value={draft.recipient} onChange={set('recipient')} error={err('recipient')} hint="The full address; capitals are ignored." autoComplete="off" />
        <Field id="email-account" label="Account" value={draft.account} onChange={set('account')} error={err('account')} hint="An account id." autoComplete="off" />
        <Field id="email-correlation" label="Correlation ID" value={draft.correlation_id} onChange={set('correlation_id')} error={err('correlation_id')} autoComplete="off" />
        <Field id="email-from" label="From date" type="date" value={draft.from} onChange={set('from')} error={err('from')} hint="A calendar day in IST." />
        <Field id="email-to" label="To date" type="date" value={draft.to} onChange={set('to')} error={err('to')} hint="A calendar day in IST; the whole day is included." />
        <button type="submit">Apply</button>
      </form>
      <RetryAfter message={retry.message} wait={retry.wait} />
      {state.kind === 'loading' && <Loading />}
      {state.kind === 'error' && <ErrorState message={state.message} onRetry={state.noAccess || retry.wait > 0 ? undefined : () => { setQuiet(false); setAttempt((n) => n + 1) }} />}
      {state.kind === 'ready' && state.rows.length === 0 && <Empty>No emails match.</Empty>}
      {state.kind === 'ready' && state.rows.length > 0 && (
        <>
          <DataTable<EmailLogRow>
            busy={pending}
            caption="Emails, newest first"
            rowKey={(r) => r.id}
            rows={state.rows}
            columns={[
              { header: 'Created (IST)', cell: (r) => when(r.created_at) },
              { header: 'Recipient', cell: (r) => r.recipient },
              { header: 'Template', cell: (r) => r.template },
              { header: 'Version', cell: (r) => versionLabel(r.template_version, r.attempts) },
              { header: 'Trigger', cell: (r) => r.trigger },
              { header: 'State', cell: (r) => r.state },
              { header: 'Attempts', cell: (r) => String(r.attempts) },
              { header: 'Sent (IST)', cell: (r) => when(r.sent_at) },
              { header: 'Last error', cell: (r) => r.last_error || '—' },
              {
                header: 'Details',
                cell: (r) => (
                  <details>
                    <summary>Details</summary>
                    <dl>
                      <dt>Purpose</dt>
                      <dd>{r.purpose || '—'}</dd>
                      <dt>Correlation ID</dt>
                      <dd>{r.correlation_id}</dd>
                      <dt>Account</dt>
                      <dd>{r.account_id ?? '—'}</dd>
                      <dt>Next attempt</dt>
                      <dd>{when(r.next_attempt_at)}</dd>
                    </dl>
                  </details>
                ),
              },
            ]}
          />
          <Pagination page={page} pageSize={PAGE_SIZE} count={state.count} busy={pending} onPage={(p) => { setQuiet(true); setPage(p) }} />
        </>
      )}
    </>
  )
}
