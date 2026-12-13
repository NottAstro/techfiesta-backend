import { useEffect, useRef, useState } from 'react'
import { saveBlob } from '../../api/blobs'
import { EXPORT_KINDS, exportFile } from '../../api/reconciliation'
import type { ExportKind } from '../../api/reconciliation'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { Toast } from '../../components/Toast'
import { refusalText } from '../reconciliation/shared'

// Slice 4.14b1 (plan B.4, B.6, B.8): the five CSV exports. They move personal data out of the system, so the
// handling rule must be ticked before a download, and every download is audited. Admin only (EXPORT_FESTIVAL_DATA).

export const HANDLING_RULE =
  'This file holds personal data. Keep it only as long as needed, store it only where the organisers allow, do not forward it, and delete your copy when done.'

const TITLE: Record<ExportKind, string> = {
  registrations: 'Registrations',
  participants: 'Participants',
  payments: 'Payments of one flow',
  ledger: 'Coin ledger',
  predictions: 'Prediction markets',
}
const NEEDS_WINDOW: ExportKind[] = ['payments', 'ledger']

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
      <p>CSV files for spreadsheets. Vendor and inventory exports are on the Settlement page; the warden export is on Accommodation; the audit log can be exported from the Audit log.</p>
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

  async function run() {
    setBusy(true)
    setError(null)
    try {
      const params: [string, string | undefined][] = []
      if (kind === 'payments') params.push(['flow', flow])
      if (windowed) params.push(['from', from], ['to', to])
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
      {windowed && (
        <>
          <Field id={`export-${kind}-from`} label="From (YYYY-MM-DD)" value={from} onChange={setFrom} />
          <Field id={`export-${kind}-to`} label="To (YYYY-MM-DD, at most 31 days)" value={to} onChange={setTo} />
        </>
      )}
      <FormError message={error} />
      <p>
        <button type="button" disabled={!ticked || busy} aria-label={`Download ${TITLE[kind]}`} onClick={run}>
          Download CSV
        </button>
      </p>
    </section>
  )
}
