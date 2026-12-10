import { useCallback, useEffect, useState } from 'react'
import { listExternal } from '../../api/approvals'
import type { Decision, ExternalRequest } from '../../api/approvals'
import { ApiError } from '../../api/errors'
import { presentError } from '../../api/messages'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { Dialog } from '../../components/Dialog'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { Pagination } from '../../components/Pagination'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { DecisionForm } from './DecisionForm'
import { IdDocument } from './IdDocument'

// Owner-accepted contract (Task 8, FR-TEAM-11..14). Admin only (APPROVE_EXTERNAL).

const PAGE_SIZE = 25

type Dialogue = { kind: 'document'; target: ExternalRequest } | { kind: 'decision'; target: ExternalRequest; decision: Decision }

type State =
  | { kind: 'loading' }
  | { kind: 'error'; message: string; noAccess: boolean }
  | { kind: 'ready'; rows: ExternalRequest[]; count: number }

export function ExternalApprovals() {
  return <NavGate path="/approvals">{() => <ApprovalsPage />}</NavGate>
}

function ApprovalsPage() {
  const [page, setPage] = useState(1)
  const [state, setState] = useState<State>({ kind: 'loading' })
  const [reload, setReload] = useState(0)
  const [quiet, setQuiet] = useState(false)
  const [pending, setPending] = useState(false)
  const [dialogue, setDialogue] = useState<Dialogue | null>(null)
  const [toast, setToast] = useState('')
  const [busy, setBusy] = useState(false) // a decision is in flight: the dialog cannot be dismissed

  useEffect(() => {
    let cancelled = false
    if (!quiet) setState({ kind: 'loading' })
    setPending(true)
    listExternal(page, PAGE_SIZE)
      .then((result) => {
        if (cancelled) return
        setPending(false)
        if (result.results.length === 0 && page > 1) return setPage(1) // decided away: back to the start
        setState({ kind: 'ready', rows: result.results, count: result.count })
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setPending(false)
        if (!(error instanceof ApiError)) return setState({ kind: 'error', message: 'Something went wrong. Try again.', noAccess: false })
        if (error.code === 'NOT_FOUND' && page > 1) return setPage(1)
        const shown = presentError(error)
        setState({ kind: 'error', message: shown.action === 'no-access' ? error.message : shown.message, noAccess: shown.action === 'no-access' })
      })
    return () => {
      cancelled = true
    }
    // `quiet` only says how to show a reload; it must not trigger one.
  }, [page, reload])

  const refetch = useCallback(() => {
    setQuiet(true)
    setReload((n) => n + 1)
  }, [])

  function notify(text: string) {
    setToast('')
    window.setTimeout(() => setToast(text), 50)
  }

  function renderDialogue(d: Dialogue) {
    if (d.kind === 'document') return <IdDocument request={d.target} onClose={() => setDialogue(null)} />
    return (
      <DecisionForm
        request={d.target}
        decision={d.decision}
        onBusy={setBusy}
        onCancel={() => setDialogue(null)}
        onDone={() => {
          setDialogue(null)
          notify(d.decision === 'APPROVE' ? 'Application approved.' : 'Application rejected.')
          refetch()
        }}
        onStale={() => {
          setDialogue(null)
          notify('This application was already decided or no longer exists. The list has been reloaded.')
          refetch()
        }}
      />
    )
  }

  const title = (d: Dialogue) =>
    d.kind === 'document' ? `ID document: ${d.target.name}` : `${d.decision === 'APPROVE' ? 'Approve' : 'Reject'} ${d.target.name}`

  return (
    <>
      <PageHeading>External approvals</PageHeading>
      <p>Email-verified external applications awaiting a decision, oldest first.</p>
      <Toast message={dialogue === null ? toast : ''} />
      {state.kind === 'loading' && <Loading />}
      {state.kind === 'error' && <ErrorState message={state.message} onRetry={state.noAccess ? undefined : () => { setQuiet(false); setReload((n) => n + 1) }} />}
      {state.kind === 'ready' && state.rows.length === 0 && <Empty>No applications are waiting.</Empty>}
      {state.kind === 'ready' && state.rows.length > 0 && (
        <>
          <DataTable<ExternalRequest>
            busy={pending}
            caption="Applications awaiting approval, oldest first"
            rowKey={(r) => r.id}
            rows={state.rows}
            columns={[
              { header: 'Name', cell: (r) => r.name },
              { header: 'Email', cell: (r) => r.email || '—' },
              { header: 'Phone', cell: (r) => r.phone || '—' },
              { header: 'Institution', cell: (r) => r.institution || '—' },
              { header: 'City', cell: (r) => r.city || '—' },
              { header: 'Year', cell: (r) => r.year || '—' },
              { header: 'Program', cell: (r) => r.program || '—' },
              { header: 'Submitted', cell: (r) => formatInstant(r.submitted_at) },
              {
                header: 'Actions',
                cell: (r) => (
                  <span>
                    {r.id_document !== null ? (
                      <button type="button" className="button-secondary" aria-label={`View ID document: ${r.name}`} onClick={() => setDialogue({ kind: 'document', target: r })}>
                        View ID document
                      </button>
                    ) : (
                      <span>No document</span>
                    )}{' '}
                    <button type="button" aria-label={`Approve: ${r.name}`} onClick={() => setDialogue({ kind: 'decision', target: r, decision: 'APPROVE' })}>
                      Approve
                    </button>{' '}
                    <button type="button" className="button-secondary" aria-label={`Reject: ${r.name}`} onClick={() => setDialogue({ kind: 'decision', target: r, decision: 'REJECT' })}>
                      Reject
                    </button>
                  </span>
                ),
              },
            ]}
          />
          <Pagination
            page={page}
            pageSize={PAGE_SIZE}
            count={state.count}
            busy={pending}
            onPage={(p) => {
              setQuiet(true) // keep the table and pager mounted so focus survives the page change
              setPage(p)
            }}
          />
        </>
      )}
      <Dialog open={dialogue !== null} title={dialogue ? title(dialogue) : ''} onClose={() => { if (!busy) setDialogue(null) }} dismissOnBackdrop={!busy} dismissOnEscape={!busy}>
        {dialogue && renderDialogue(dialogue)}
      </Dialog>
    </>
  )
}
