import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { ApiError } from '../../api/errors'
import { presentError } from '../../api/messages'
import { changeRun, createRun, downloadExport, getAttestations, listRuns, previewPurge, recordAttestation, resumeRun, startPurge } from '../../api/privacy'
import type { AttestationKind, PurgePreview, PurgeRun, StatementKind } from '../../api/privacy'
import { newKey } from '../../api/reconciliation'
import { saveBlob } from '../../api/blobs'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { Dialog } from '../../components/Dialog'
import { Field } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { ReasonDialog } from '../../components/ReasonDialog'
import { RetryAfter } from '../../components/RetryAfter'
import { ErrorState, Loading } from '../../components/states/States'
import { useApiForm } from '../../hooks/useApiForm'
import { useLoad } from '../../hooks/useLoad'

// Slice 4.15b (plan section 9): export, then purge. Every rule is the server's; this page shows its answers.
// Nothing is stored in the browser and the export is never rendered.

export const POLL_MS = 5000
export const HANDLING_RULE = 'Download only on an institution-managed device. Delete every copy within 30 days of the export.'

const STATE_LABEL: Record<PurgeRun['state'], string> = {
  EXPORTED: 'Exported, not started',
  COOLING_OFF: 'Waiting 24 hours',
  PURGING: 'Purging',
  HALTED: 'Halted',
  COMPLETED: 'Completed',
  CANCELLED: 'Cancelled',
  CLOSED_INCOMPLETE: 'Closed incomplete',
}
const ACTIVE: ReadonlyArray<PurgeRun['state']> = ['EXPORTED', 'COOLING_OFF', 'PURGING', 'HALTED']
type Change = 'halt' | 'resume' | 'cancel' | 'close'
const CHANGE_LABEL: Record<Change, string> = { halt: 'Halt', resume: 'Resume', cancel: 'Cancel this run', close: 'Close as incomplete' }
const CHANGES: Record<PurgeRun['state'], readonly Change[]> = {
  EXPORTED: ['cancel'],
  COOLING_OFF: ['halt', 'cancel'],
  PURGING: ['halt'],
  HALTED: ['resume', 'close'],
  COMPLETED: [],
  CANCELLED: [],
  CLOSED_INCOMPLETE: [],
}

function words(error: unknown): string {
  if (!(error instanceof ApiError)) return 'Something went wrong. Try again.'
  return error.code === 'VALIDATION_FAILED' && error.message !== '' ? error.message : presentError(error).message
}

export function DataRetention() {
  return <NavGate path="/data-retention">{() => <Page />}</NavGate>
}

type Statement = { kind: AttestationKind; revokes?: StatementKind }
const STATEMENT_NAME: Record<StatementKind, string> = {
  SD92_NO_INSTITUTIONAL_HOLD: 'No institutional hold applies',
  INSTITUTIONAL_PURGE_APPROVAL: 'Institutional approval',
}
const STATEMENTS: (Statement & { title: string })[] = [
  { kind: 'SD92_NO_INSTITUTIONAL_HOLD', title: 'State that no institutional hold applies' },
  { kind: 'INSTITUTIONAL_PURGE_APPROVAL', title: "Record the institution's approval" },
  { kind: 'REVOCATION', revokes: 'SD92_NO_INSTITUTIONAL_HOLD', title: 'Withdraw the no-hold statement' },
  { kind: 'REVOCATION', revokes: 'INSTITUTIONAL_PURGE_APPROVAL', title: 'Withdraw the institutional approval' },
]

function Page() {
  const runs = useLoad(() => listRuns(), [])
  const statements = useLoad(getAttestations, [])
  const [preview, setPreview] = useState<PurgePreview | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)
  const [starting, setStarting] = useState<PurgeRun | null>(null)
  const [change, setChange] = useState<{ run: PurgeRun; action: Change } | null>(null)
  const [attesting, setAttesting] = useState<(Statement & { title: string }) | null>(null)
  const [password, setPassword] = useState('')
  const [reference, setReference] = useState('')
  const [handled, setHandled] = useState(false)
  const [key, setKey] = useState(newKey)

  const current = runs.state.kind === 'ready' ? runs.state.data.results.find((r) => ACTIVE.includes(r.state)) : undefined
  const moving = current?.state === 'COOLING_OFF' || current?.state === 'PURGING'
  const reloadRuns = runs.reload
  useEffect(() => {
    if (!moving) return
    const timer = window.setInterval(() => reloadRuns({ quiet: true }), POLL_MS)
    return () => window.clearInterval(timer)
  }, [moving, reloadRuns])

  async function act(fn: () => Promise<void>) {
    setBusy(true)
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(words(e))
    } finally {
      setBusy(false)
    }
  }
  const changed = () => {
    setPreview(null)
    runs.reload({ quiet: true })
  }

  if (runs.state.kind === 'loading' || statements.state.kind === 'loading') return <><PageHeading>Data retention</PageHeading><Loading /></>
  const failed = runs.state.kind === 'error' ? runs.state : statements.state.kind === 'error' ? statements.state : null
  if (failed || runs.state.kind !== 'ready' || statements.state.kind !== 'ready') {
    return <><PageHeading>Data retention</PageHeading><ErrorState message={failed?.message ?? 'Something went wrong.'} onRetry={failed?.noAccess ? undefined : () => { runs.reload({ quiet: false }); statements.reload({ quiet: false }) }} /></>
  }
  const rows = runs.state.data.results
  const { attestations, purge_enabled: enabled, held } = statements.state.data

  return (
    <>
      <PageHeading>Data retention</PageHeading>
      <p>Personal data is exported first and purged later, after the retention period. A purge cannot be undone. Backups keep the data until the hosting provider's recovery window passes.</p>
      <p role="status">
        <strong>{enabled ? 'The purge is switched on for this deployment.' : 'The purge is switched off on this deployment. You can run the dry run; nothing can be exported or purged.'}</strong>
      </p>
      <FormError message={error} />

      <h2>Dry run</h2>
      <p><button type="button" disabled={busy} onClick={() => act(async () => setPreview(await previewPurge()))}>Run dry run</button></p>
      {preview && (
        <>
          <p>
            {preview.population} participants are not yet purged. {preview.due_on ? `Purge due from ${preview.due_on}.` : 'No due date yet.'}
          </p>
          <DataTable
            caption="Conditions"
            rowKey={(g) => g.id}
            rows={preview.gates}
            columns={[
              { header: 'Condition', cell: (g) => g.id },
              { header: 'Result', cell: (g) => (g.ok ? 'Met' : 'Not met') },
              { header: 'If not met', cell: (g) => g.message },
            ]}
          />
          <h3>People who cannot be purged yet</h3>
          <Blockers blockers={preview.blockers} />
          <h3>Records</h3>
          <ul>
            {Object.entries(preview.records).map(([name, count]) => <li key={name}>{name.replaceAll('_', ' ')}: {count}</li>)}
            {Object.entries(preview.files).map(([name, f]) => <li key={name}>{name.replaceAll('_', ' ')}: {f.files} files, {f.missing} missing</li>)}
          </ul>
        </>
      )}

      <h2>Held back for a decision of the owner</h2>
      <p>These values stay after a purge until the open item is decided.</p>
      <ul>{held.map((h) => <li key={h.item}>{h.item}: {h.columns.join(', ')} ({h.count} rows now)</li>)}</ul>

      <h2>Statements on record</h2>
      {attestations.length === 0 ? <p>None recorded.</p> : (
        <ul>
          {attestations.map((a) => (
            <li key={`${a.kind}:${a.created_at}`}>
              {a.kind === 'REVOCATION' && a.revokes !== '' ? `Withdrawn: ${STATEMENT_NAME[a.revokes]}` : a.kind === 'INSTITUTIONAL_PURGE_APPROVAL' ? `Institutional approval, reference ${a.approval_reference}` : 'No institutional hold applies'}{a.run_ref && ` (run ${a.run_ref})`}: {a.by.name}, {formatInstant(a.created_at)}
            </li>
          ))}
        </ul>
      )}
      <p>A statement counts for one run. Before an export it covers creating it; once a run exists, record both again for that run.</p>
      <p>
        {STATEMENTS.map((statement) => (
          <span key={statement.title}>
            <button type="button" className={statement.revokes ? 'button-secondary' : undefined} onClick={() => setAttesting(statement)}>{statement.title}</button>{' '}
          </span>
        ))}
      </p>

      <h2>Purge runs</h2>
      {!current && (
        <p><button type="button" disabled={!enabled || busy} onClick={() => { setKey(newKey()); setCreating(true) }}>Create the export</button></p>
      )}
      {rows.length === 0 ? <p>No run yet.</p> : rows.map((run) => (
        <section key={run.ref} aria-label={`Run ${run.ref}`}>
          <h3>{run.ref}: {STATE_LABEL[run.state]}</h3>
          <p>
            Created by {run.created_by.name} on {formatInstant(run.created_at)}. {run.export_rows} people in the export, {run.purged_count} purged.
            {run.state === 'COOLING_OFF' && run.purge_not_before && ` The purge begins no earlier than ${formatInstant(run.purge_not_before)}.`}
            {run.state === 'HALTED' && ` Cause: ${run.halt_code || run.halt_cause}.`}
          </p>
          {run.skipped.blockers && <Blockers blockers={run.skipped.blockers} />}
          {run.export_available && (
            <>
              <p>{HANDLING_RULE} It is deleted here on {formatInstant(run.export_expires_at)}.</p>
              <p>
                <label><input type="checkbox" checked={handled} onChange={(e) => setHandled(e.target.checked)} /> I will follow this rule.</label>{' '}
                <button type="button" disabled={!handled || !enabled || busy} onClick={() => act(async () => saveBlob((await downloadExport(run.ref)).blob, `personal-data-export-${run.ref}.csv`))}>Download export</button>
              </p>
            </>
          )}
          <p>
            {run.state === 'EXPORTED' && <button type="button" disabled={!enabled} onClick={() => setStarting(run)}>Start the purge</button>}{' '}
            {CHANGES[run.state].map((action) => (
              <button key={action} type="button" className="button-secondary" onClick={() => setChange({ run, action })}>{CHANGE_LABEL[action]}</button>
            ))}
          </p>
        </section>
      ))}

      <ReasonDialog
        open={creating}
        title="Create the export"
        submitLabel="Create export"
        onClose={() => setCreating(false)}
        onSubmit={async (reason) => {
          await createRun(reason, key)
          changed()
        }}
      >
        <p>This writes a file with every participant's contact and hostel details.</p>
      </ReasonDialog>
      <ReasonDialog
        open={change !== null}
        title={change ? `${CHANGE_LABEL[change.action]} ${change.run.ref}` : 'Change the run'}
        submitLabel={change ? CHANGE_LABEL[change.action] : 'Save'}
        extraFields={['password']}
        onClose={() => { setChange(null); setPassword('') }}
        onSubmit={async (reason) => {
          if (change?.action === 'resume') {
            const sent = password
            setPassword('')
            await resumeRun(change.run.ref, reason, sent)
          } else if (change) await changeRun(change.run.ref, change.action, reason)
          changed()
        }}
      >
        {change?.action === 'resume' && (
          <>
            <p>Only the Admin who did not start the run can resume it.</p>
            <Field id="resume-password" label="Your password" type="password" autoComplete="current-password" value={password} onChange={setPassword} />
          </>
        )}
      </ReasonDialog>
      <ReasonDialog
        open={attesting !== null}
        title={attesting?.title ?? 'Record a statement'}
        submitLabel="Record statement"
        extraFields={['kind', 'approval_reference', 'revokes', 'run_ref']}
        onClose={() => { setAttesting(null); setReference('') }}
        onSubmit={async (reason) => {
          if (!attesting) return
          await recordAttestation({
            kind: attesting.kind,
            reason,
            ...(attesting.revokes && { revokes: attesting.revokes }),
            ...(attesting.kind === 'INSTITUTIONAL_PURGE_APPROVAL' && { approval_reference: reference.trim() }),
            ...(current && { run_ref: current.ref }),
          })
          statements.reload({ quiet: true })
        }}
      >
        <p>It is recorded under your name and cannot be edited or removed. Record it only if it is true.</p>
        {attesting?.kind === 'INSTITUTIONAL_PURGE_APPROVAL' && <Field id="approval-reference" label="The institution's approval reference" value={reference} onChange={setReference} />}
      </ReasonDialog>
      <Dialog open={starting !== null} title="Start the purge" onClose={() => setStarting(null)} dismissOnBackdrop={false}>
        {starting && <StartForm run={starting} onClose={() => setStarting(null)} onDone={() => { setStarting(null); changed() }} />}
      </Dialog>
    </>
  )
}

function Blockers({ blockers }: { blockers: PurgePreview['blockers'] }) {
  if (blockers.length === 0) return <p>None.</p>
  return (
    <ul>
      {blockers.map((b) => <li key={b.kind}>{b.kind.replaceAll('_', ' ').toLowerCase()}: {b.count} ({b.participants.join(', ')})</li>)}
    </ul>
  )
}

function StartForm({ run, onClose, onDone }: { run: PurgeRun; onClose: () => void; onDone: () => void }) {
  const form = useApiForm(['confirmation', 'expected_participants', 'password'])
  const [confirmation, setConfirmation] = useState('')
  const [expected, setExpected] = useState('')
  const [password, setPassword] = useState('')

  async function submit(event: FormEvent) {
    event.preventDefault()
    const sent = password
    setPassword('')
    if (await form.run(async () => void (await startPurge(run.ref, confirmation, Number(expected), sent)))) onDone()
  }

  return (
    <form ref={form.formRef} onSubmit={submit} noValidate>
      <p>After 24 hours the personal data of these participants is destroyed. It cannot be undone. Either Admin can stop it during the wait.</p>
      <Field id="confirmation" label={`Type PURGE ${run.ref} to confirm`} value={confirmation} onChange={setConfirmation} error={form.fieldErrors.confirmation} />
      <Field id="expected_participants" label="Number of participants to be purged" inputMode="numeric" value={expected} onChange={setExpected} error={form.fieldErrors.expected_participants} />
      <Field id="password" label="Your password" type="password" autoComplete="current-password" value={password} onChange={setPassword} error={form.fieldErrors.password} />
      <FormError message={form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>Start the purge</button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onClose}>Cancel</button>
      </p>
    </form>
  )
}
