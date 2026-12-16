import { useState } from 'react'
import { Link } from 'react-router'
import { closeReconciliation, CLOSE_PHRASE, getCloseout, newKey, previewCloseout, REOPEN_PHRASE, reopenReconciliation } from '../../api/reconciliation'
import type { Preview } from '../../api/reconciliation'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { Field } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { ReasonDialog } from '../../components/ReasonDialog'
import { ErrorState, Loading } from '../../components/states/States'
import { useLoad } from '../../hooks/useLoad'
import { useReport } from './ReportDownload'
import { refusalText, STATUS_HELP, StatusChip } from './shared'

// Slice 4.14b1 (plan B.8): the close-out. A dry run shows every required check, a close needs a reason, the typed
// phrase and the digest of the dry run. A check that is not built yet is shown plainly and blocks the close.

export function Closeout() {
  return <NavGate path="/closeout">{() => <Page />}</NavGate>
}

function Page() {
  const state = useLoad(getCloseout, [])
  const report = useReport()
  const [preview, setPreview] = useState<Preview | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [closing, setClosing] = useState(false)
  const [reopening, setReopening] = useState(false)
  const [typed, setTyped] = useState('')
  const [key, setKey] = useState(newKey)

  async function dryRun() {
    setBusy(true)
    setError(null)
    try {
      setPreview(await previewCloseout())
    } catch (e) {
      setError(refusalText(e))
    } finally {
      setBusy(false)
    }
  }
  const done = () => {
    setPreview(null)
    setTyped('')
    setKey(newKey())
    state.reload({ quiet: true })
  }

  if (state.state.kind === 'loading') return <><PageHeading>Close-out</PageHeading><Loading /></>
  if (state.state.kind === 'error') return <><PageHeading>Close-out</PageHeading><ErrorState message={state.state.message} onRetry={state.state.noAccess ? undefined : () => state.reload({ quiet: false })} /></>
  const data = state.state.data
  const closed = data.state === 'CLOSED'
  return (
    <>
      <PageHeading>Close-out</PageHeading>
      <p>
        Closing freezes a signed report and starts the personal-data retention period. Payments and corrections can still arrive afterwards; they show up as changes since closing. <Link to="/reconciliation">Back to reconciliation</Link>.
      </p>
      {!data.integrity_ok && <p role="alert" className="form-error">The close-out record is inconsistent. It is treated as open. Contact the developers.</p>}
      <p>
        <strong>{closed ? `Closed${data.closed_at ? ` on ${formatInstant(data.closed_at)}` : ''}` : 'Open'}</strong>
      </p>

      {closed && (
        <>
          <h2>Changed since reconciliation was closed: {data.drift.length}</h2>
          {data.drift.length > 0 && (
            <ul>
              {data.drift.map((d) => (
                <li key={`${d.kind}:${d.id}`}>
                  {d.kind === 'CHECK' && `Check ${d.id} no longer passes (${d.now}).`}
                  {d.kind === 'DISCREPANCY' && `New discrepancy ${d.id}${d.acknowledged ? ' (explained)' : ''}.`}
                  {d.kind === 'PAYMENTS_CHANGED' && `${d.count} payments changed.`}
                </li>
              ))}
            </ul>
          )}
          <p>
            <button type="button" onClick={() => setReopening(true)}>Reopen reconciliation</button>
          </p>
          <p>After a personal-data purge has begun, reconciliation cannot be reopened.</p>
        </>
      )}

      {!closed && (
        <p>
          <button type="button" disabled={busy} onClick={dryRun}>Run dry run</button>
        </p>
      )}
      <FormError message={error} />

      {preview !== null && !closed && (
        <>
          <h2>Required checks</h2>
          <DataTable
            caption="Required checks"
            rowKey={(c) => c.id}
            rows={preview.checks}
            columns={[
              { header: 'Check', cell: (c) => `${c.id} ${c.title}` },
              { header: 'Result', cell: (c) => <StatusChip status={c.status} /> },
              { header: 'What it means', cell: (c) => (c.note !== '' ? c.note : STATUS_HELP[c.status]) },
            ]}
          />
          <p>Digest of this dry run: <code>{preview.report_sha256}</code></p>
          {preview.can_close ? (
            <p><button type="button" onClick={() => setClosing(true)}>Close reconciliation</button></p>
          ) : (
            <p role="status">Every check must pass before reconciliation can be closed. A check that is not built yet blocks it.</p>
          )}
        </>
      )}

      <h2>History</h2>
      {data.events.length === 0 ? <p>Never closed.</p> : (
        <DataTable
          caption="Close-out history"
          rowKey={(e) => e.seq}
          rows={data.events}
          columns={[
            { header: '#', cell: (e) => e.seq },
            { header: 'What', cell: (e) => (e.kind === 'CLOSED' ? 'Closed' : 'Reopened') },
            { header: 'By', cell: (e) => e.actor },
            { header: 'When', cell: (e) => (e.created_at ? formatInstant(e.created_at) : '—') },
            { header: 'Reason', cell: (e) => e.reason },
            {
              header: 'Report',
              cell: (e) =>
                e.kind !== 'CLOSED' ? (
                  '—'
                ) : (
                  <>
                    <button type="button" className="button-secondary" aria-label={`Download report ${e.seq} (CSV)`} onClick={() => report.save(e.seq)}>
                      Download report (CSV)
                    </button>{' '}
                    <button type="button" className="button-secondary" aria-label={`Print view of report ${e.seq}`} onClick={() => report.show(e.seq)}>
                      Print view
                    </button>
                  </>
                ),
            },
          ]}
        />
      )}

      {report.view}

      <ReasonDialog
        open={closing}
        title="Close reconciliation"
        submitLabel="Close reconciliation"
        extraFields={['confirm', 'report_sha256', 'checks']}
        onClose={() => { setClosing(false); setTyped('') }}
        onSubmit={async (reason) => {
          await closeReconciliation(reason, typed, preview?.report_sha256 ?? '', key)
          done()
        }}
      >
        <p>Closing starts the personal-data retention period. After a purge has begun, it cannot be reopened.</p>
        <Field id="closeout-confirm" label={`Type ${CLOSE_PHRASE} to confirm`} value={typed} onChange={setTyped} />
      </ReasonDialog>
      <ReasonDialog
        open={reopening}
        title="Reopen reconciliation"
        submitLabel="Reopen reconciliation"
        extraFields={['confirm', 'state']}
        onClose={() => { setReopening(false); setTyped('') }}
        onSubmit={async (reason) => {
          await reopenReconciliation(reason, typed, key)
          done()
        }}
      >
        <p>A later close starts a new retention period.</p>
        <Field id="reopen-confirm" label={`Type ${REOPEN_PHRASE} to confirm`} value={typed} onChange={setTyped} />
      </ReasonDialog>
    </>
  )
}
