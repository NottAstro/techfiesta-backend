import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router'
import { SESSION_REF, listSessions, newKey, uploadResults } from '../../../api/sidequest'
import type { ResultReport } from '../../../api/sidequest'
import { can } from '../../../auth/capabilities'
import { DataTable } from '../../../components/DataTable'
import { SelectField } from '../../../components/Field'
import { FormError } from '../../../components/FormError'
import { NavGate } from '../../../components/NavGate'
import { PageHeading } from '../../../components/PageHeading'
import { useLoad } from '../../../hooks/useLoad'
import { useAction } from '../shared'
import { LIMITATION_NOTICE, OUTCOME_LABEL, checkLabel } from './shared'

// Slice 4.8b (plan B.8, FR-SQ-28, FR-SQ-34): a staff member picks a session and uploads the result workbook; the
// per-row report follows. A participant never sees this page (the server answers 403 either way). No name or
// identifier is shown: rows are numbered, and a matched row names its attempt by reference.

export function ResultUpload() {
  return (
    <NavGate path="/sidequest">
      {(role) =>
        can(role, 'UPLOAD_RESULTS') ? (
          <Form />
        ) : (
          <>
            <PageHeading>Upload results</PageHeading>
            <p>You may not upload results.</p>
          </>
        )
      }
    </NavGate>
  )
}

function Form() {
  const sessions = useLoad(listSessions, [])
  const [session, setSession] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [report, setReport] = useState<ResultReport | null>(null)
  const key = useRef(newKey())
  const act = useAction()

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (file === null || !SESSION_REF.test(session)) return
    const sent = await act.run(async () => {
      setReport(await uploadResults(session, file, key.current))
    })
    if (sent) key.current = newKey() // the same key replays one upload; the next upload is a new one
  }

  return (
    <>
      <PageHeading>Upload results</PageHeading>
      <p role="note">{LIMITATION_NOTICE}</p>
      <form aria-label="Upload a result file" onSubmit={(e) => void submit(e)}>
        <SelectField
          id="sq-up-session"
          label="Lab session"
          value={session}
          onChange={setSession}
          options={[{ value: '', label: 'Choose a session' }, ...(sessions.state.kind === 'ready' ? sessions.state.data.map((s) => ({ value: s.ref, label: `${s.label} (day ${s.day_number})` })) : [])]}
        />
        <div className="field">
          <label htmlFor="sq-up-file">Result workbook (.xlsx)</label>
          <input id="sq-up-file" name="file" type="file" accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          <p className="hint">Columns: external handle, Unique User ID, name, event, day, attempt number, difficulty level, accuracy, time taken. Terminal, SAP ID, score, speed, errors and result ID are optional.</p>
        </div>
        <FormError message={act.error} />
        <button type="submit" disabled={act.busy || file === null || session === ''}>
          Upload
        </button>
      </form>
      {report !== null && <Report report={report} />}
    </>
  )
}

export function Report({ report }: { report: ResultReport }) {
  const counts = report.result_file.counts
  return (
    <section aria-label="Import report">
      <h2>Report for {report.result_file.ref}</h2>
      {report.replayed && <p role="status">This file was uploaded before; this is its report.</p>}
      {counts !== undefined && (
        <p role="status">
          {Object.entries(counts)
            .filter(([, n]) => n > 0)
            .map(([outcome, n]) => `${OUTCOME_LABEL[outcome as keyof typeof OUTCOME_LABEL]}: ${n}`)
            .join(', ') || 'No rows.'}
        </p>
      )}
      <div className="table-scroll" role="region" aria-label="Rows of the report" tabIndex={0}>
        <DataTable
          caption="Rows of the uploaded file"
          rowKey={(r) => r.id}
          rows={report.rows}
          columns={[
            { header: 'Row', cell: (r) => r.row_number },
            { header: 'Outcome', cell: (r) => OUTCOME_LABEL[r.outcome] },
            { header: 'Check', cell: (r) => checkLabel(r.check_failed) },
            { header: 'Message', cell: (r) => r.message },
            { header: 'Attempt', cell: (r) => r.attempt_ref ?? '' },
          ]}
        />
      </div>
      {report.rows.some((r) => r.outcome === 'UNMATCHED') && <p><Link to="/sidequest/results/unmatched">Bind the unmatched rows</Link></p>}
    </section>
  )
}
