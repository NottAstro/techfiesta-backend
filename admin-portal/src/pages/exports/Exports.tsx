import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { saveBlob } from '../../api/blobs'
import { listEvents } from '../../api/events'
import { EXPORT_KINDS, exportFile } from '../../api/reconciliation'
import type { ExportKind } from '../../api/reconciliation'
import { listActivities } from '../../api/sidequest'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { Toast } from '../../components/Toast'
import { useLoad } from '../../hooks/useLoad'
import { refusalText } from '../reconciliation/shared'

// Slices 4.14b1 and 4.14b2 (plan B.4, B.6, B.8): the CSV exports. They move personal data out of the system, so the
// handling rule must be ticked before a download, and every download is audited. Admin only (EXPORT_FESTIVAL_DATA).

export const HANDLING_RULE =
  'This file holds personal data. Keep it only as long as needed, store it only where the organisers allow, do not forward it, and delete your copy when done.'

const TITLE: Record<ExportKind, string> = {
  registrations: 'Registrations',
  participants: 'Participants',
  payments: 'Payments of one flow',
  ledger: 'Coin ledger',
  predictions: 'Prediction markets',
  attendance: 'Attendance of one event',
  attempts: 'SideQuest attempts',
}
const NEEDS_WINDOW: ExportKind[] = ['payments', 'ledger', 'attempts']

export function Exports() {
  return <NavGate path="/exports">{() => <ExportsPage />}</NavGate>
}

function ExportsPage() {
  const [ticked, setTicked] = useState(false)
  const [toast, setToast] = useState('')
  const toastTimer = useRef<number | undefined>(undefined)
  useEffect(() => () => window.clearTimeout(toastTimer.current), [])
  function notify(text: string) {
    setToast('')
    window.clearTimeout(toastTimer.current)
    toastTimer.current = window.setTimeout(() => setToast(text), 50)
  }
  return (
    <>
      <PageHeading>Exports</PageHeading>
      <Toast message={toast} />
      <p>
        CSV files for spreadsheets. Vendor and inventory exports are on the <Link to="/settlement">Settlement page</Link>; the warden export is on <Link to="/accommodation">Accommodation</Link>; the audit log can be exported from the <Link to="/audit">Audit log</Link>.
      </p>
      <p>{HANDLING_RULE}</p>
      <p>
        <label>
          <input type="checkbox" checked={ticked} onChange={(e) => setTicked(e.target.checked)} /> I have read the handling rule.
        </label>
      </p>
      {EXPORT_KINDS.map((kind) => (
        <ExportRow key={kind} kind={kind} ticked={ticked} onDone={() => notify('Export downloaded.')} />
      ))}
    </>
  )
}

function ExportRow({ kind, ticked, onDone }: { kind: ExportKind; ticked: boolean; onDone: () => void }) {
  const [flow, setFlow] = useState('ACCOMMODATION')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const windowed = NEEDS_WINDOW.includes(kind)
  const [event, setEvent] = useState('')
  const [activity, setActivity] = useState('')

  async function run() {
    setBusy(true)
    setError(null)
    try {
      const params: [string, string | undefined][] = []
      if (kind === 'payments') params.push(['flow', flow])
      if (windowed) params.push(['from', from], ['to', to])
      if (kind === 'attendance') params.push(['event', event])
      if (kind === 'attempts') params.push(['activity', activity])
      const { blob } = await exportFile(kind, params)
      saveBlob(blob, `tf-${kind}.csv`)
      onDone()
    } catch (e) {
      setError(refusalText(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <section aria-label={TITLE[kind]}>
      <h2>{TITLE[kind]}</h2>
      {kind === 'payments' && (
        <SelectField id="export-flow" label="Flow" value={flow} onChange={setFlow} options={['REGISTRATION', 'TOPUP', 'ACCOMMODATION'].map((f) => ({ value: f, label: f }))} />
      )}
      {kind === 'attendance' && <EventPicker value={event} onChange={setEvent} />}
      {kind === 'attempts' && <ActivityPicker value={activity} onChange={setActivity} />}
      {windowed && (
        <>
          <Field id={`export-${kind}-from`} label="From (YYYY-MM-DD)" value={from} onChange={setFrom} />
          <Field id={`export-${kind}-to`} label="To (YYYY-MM-DD, at most 31 days)" value={to} onChange={setTo} />
        </>
      )}
      <FormError message={error} />
      <p>
        <button type="button" disabled={!ticked || busy || (kind === 'attendance' && event === '')} aria-label={`Download ${TITLE[kind]}`} onClick={run}>
          Download CSV
        </button>
      </p>
    </section>
  )
}

function EventPicker({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const events = useLoad(() => listEvents({ page_size: 200 }), [])
  if (events.state.kind === 'error') return <FormError message={events.state.message} />
  const found = events.state.kind === 'ready' ? events.state.data.results : []
  return <SelectField id="export-event" label="Event" value={value} onChange={onChange} options={[{ value: '', label: 'Choose an event' }, ...found.map((e) => ({ value: e.ref, label: e.title }))]} />
}

function ActivityPicker({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const activities = useLoad(listActivities, [])
  if (activities.state.kind === 'error') return <FormError message={activities.state.message} />
  const found = activities.state.kind === 'ready' ? activities.state.data : []
  return <SelectField id="export-activity" label="Activity" value={value} onChange={onChange} options={[{ value: '', label: 'All activities' }, ...found.map((a) => ({ value: String(a.id), label: a.title }))]} />
}
