import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router'
import { AUDIT_EXPORT_FILENAME, EXPORT_TOO_MANY, exportAudit, listAudit } from '../../api/audit'
import type { AuditFilters, AuditRow } from '../../api/audit'
import { saveBlob } from '../../api/blobs'
import { ApiError } from '../../api/errors'
import { presentError } from '../../api/messages'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { Field } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { Pagination } from '../../components/Pagination'
import { RetryAfter } from '../../components/RetryAfter'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { useRetryAfter } from '../../hooks/useRetryAfter'
import { useDelayedToast } from '../../hooks/useDelayedToast'

// SUBJECT TO CP-Z: the audit-reading contract is provisional (OD-39, C-14/C-16, owner ratification pending).
// Every value is rendered as text. Metadata is shown only as JSON.stringify text inside <pre>.

const PAGE_SIZE = 25
const EMPTY: Record<keyof AuditFilters, string> = { actor: '', participant: '', action: '', module: '', correlation_id: '', from: '', to: '' }

type State =
  | { kind: 'loading' }
  | { kind: 'error'; message: string; noAccess: boolean }
  | { kind: 'filter-error' }
  | { kind: 'ready'; rows: AuditRow[]; count: number }

/** JSON.stringify can return undefined (for undefined) or throw; the screen shows text either way. */
function metadataText(value: unknown): string {
  try {
    return JSON.stringify(value ?? null, null, 2) ?? 'null'
  } catch {
    return 'Metadata could not be shown.'
  }
}

const when = (iso: string) => formatInstant(iso)

export function AuditLog() {
  return <NavGate path="/audit">{() => <AuditPage />}</NavGate>
}

function AuditPage() {
  const [draft, setDraft] = useState<Record<keyof AuditFilters, string>>(EMPTY)
  const [applied, setApplied] = useState<AuditFilters>({})
  const [page, setPage] = useState(1)
  const [state, setState] = useState<State>({ kind: 'loading' })
  const [filterErrors, setFilterErrors] = useState<Record<string, string>>({})
  const [attempt, setAttempt] = useState(0)
  const [quiet, setQuiet] = useState(false) // a page change keeps the table and pager on screen
  const [pending, setPending] = useState(false)
  const retry = useRetryAfter()
  const [exporting, setExporting] = useState(false)
  const [exportError, setExportError] = useState<string | null>(null)
  const [toast, notify] = useDelayedToast()
  const formRef = useRef<HTMLFormElement>(null)

  // Focus moves to the first invalid filter (plan section 6).
  useEffect(() => {
    formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
  }, [filterErrors])

  useEffect(() => {
    let cancelled = false
    if (!quiet) setState({ kind: 'loading' })
    setPending(true)
    listAudit(applied, page, PAGE_SIZE)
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
  }, [applied, page, attempt])

  function onApply(event: FormEvent) {
    event.preventDefault()
    setExportError(null)
    setQuiet(false)
    setPage(1)
    setApplied({ ...draft })
  }

  async function onExport() {
    if (exporting) return
    setExporting(true)
    setExportError(null)
    setFilterErrors({})
    try {
      const { blob } = await exportAudit(applied)
      saveBlob(blob, AUDIT_EXPORT_FILENAME)
      notify('Export downloaded.')
    } catch (error) {
      if (!(error instanceof ApiError)) return setExportError('Something went wrong. Try again.')
      const shown = presentError(error)
      if (error.code === 'VALIDATION_FAILED' && (error.errors.from !== undefined || error.errors.to !== undefined)) {
        const over = error.errors.from === EXPORT_TOO_MANY || error.errors.to === EXPORT_TOO_MANY
        const text = 'Too many rows to export. Narrow the dates.'
        setFilterErrors(over ? { from: text, to: text } : error.errors)
        setExportError(over ? 'The export is too large. Narrow the dates, apply, and export again.' : error.message)
      } else if (shown.action === 'rate-limited') {
        retry.start(error.retryAfter)
      } else {
        setExportError(shown.action === 'no-access' || error.code === 'VALIDATION_FAILED' ? error.message : shown.message)
      }
    } finally {
      setExporting(false)
    }
  }

  const set = (key: keyof AuditFilters) => (value: string) => setDraft((d) => ({ ...d, [key]: value }))
  const err = (key: string) => filterErrors[key]

  return (
    <>
      <PageHeading>Audit log</PageHeading>
      <p>
        <Link to="/audit/emails" className="tap-link">Email log</Link>
      </p>
      <form ref={formRef} onSubmit={onApply} noValidate>
        <Field id="audit-actor" label="Actor" value={draft.actor} onChange={set('actor')} error={err('actor')} hint="An account id, SYSTEM or ANONYMOUS." />
        <Field id="audit-participant" label="Participant" value={draft.participant} onChange={set('participant')} error={err('participant')} hint="An account id." />
        <Field id="audit-action" label="Action" value={draft.action} onChange={set('action')} error={err('action')} />
        <Field id="audit-module" label="Module" value={draft.module} onChange={set('module')} error={err('module')} />
        <Field id="audit-correlation" label="Correlation ID" value={draft.correlation_id} onChange={set('correlation_id')} error={err('correlation_id')} />
        <Field id="audit-from" label="From date" type="date" value={draft.from} onChange={set('from')} error={err('from')} hint="A calendar day in IST." />
        <Field id="audit-to" label="To date" type="date" value={draft.to} onChange={set('to')} error={err('to')} hint="A calendar day in IST; the whole day is included." />
        <button type="submit">Apply</button>{' '}
        <button type="button" className="button-secondary" disabled={exporting || retry.wait > 0} onClick={onExport}>
          Export CSV
        </button>
        <p className="hint">The export uses the filters last applied.</p>
      </form>
      <FormError message={exportError} />
      <Toast message={toast} />
      <RetryAfter message={retry.message} wait={retry.wait} />
      {state.kind === 'loading' && <Loading />}
      {state.kind === 'error' && <ErrorState message={state.message} onRetry={state.noAccess || retry.wait > 0 ? undefined : () => { setQuiet(false); setAttempt((n) => n + 1) }} />}
      {state.kind === 'ready' && state.rows.length === 0 && <Empty>No audit records match.</Empty>}
      {state.kind === 'ready' && state.rows.length > 0 && (
        <>
          <DataTable<AuditRow>
            busy={pending}
            caption="Audit records, newest first"
            rowKey={(r) => r.audit_id}
            rows={state.rows}
            columns={[
              { header: 'When (IST)', cell: (r) => when(r.created_at) },
              { header: 'Actor', cell: (r) => `${r.actor.id ?? '—'} · ${r.actor.role}${r.actor.permission ? ` (${r.actor.permission})` : ''}` },
              { header: 'Participant', cell: (r) => (r.participant ? `${r.participant.unique_user_id} (#${r.participant.id})` : '—') },
              { header: 'Action', cell: (r) => r.action },
              { header: 'Module', cell: (r) => r.module },
              { header: 'Target', cell: (r) => (r.target ? `${r.target.type} ${r.target.id ?? '—'}` : '—') },
              { header: 'Reason', cell: (r) => r.reason || '—' },
              { header: 'Status change', cell: (r) => (r.previous_status || r.new_status ? `${r.previous_status || '—'} → ${r.new_status || '—'}` : '—') },
              {
                header: 'Details',
                cell: (r) => (
                  <details>
                    <summary>Details</summary>
                    <dl>
                      <dt>Correlation ID</dt>
                      <dd>{r.correlation_id}</dd>
                      <dt>Source address</dt>
                      <dd>{r.source_address || '—'}</dd>
                      <dt>Event</dt>
                      <dd>{r.event_ref || '—'}</dd>
                      <dt>Terminal</dt>
                      <dd>{r.terminal_ref || '—'}</dd>
                    </dl>
                    <p>Metadata</p>
                    <pre>{metadataText(r.metadata)}</pre>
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
