import { useState } from 'react'
import { saveBlob } from '../../api/blobs'
import { exportFile } from '../../api/reconciliation'
import { DataTable } from '../../components/DataTable'
import { FormError } from '../../components/FormError'
import { parseCsv } from './csv'
import { refusalText } from './shared'

// Slice 4.14b2 (plan B.5.4): a stored close-out report as a CSV or a print view. Both read the same audited
// `closeout_report` export, which holds refs, codes and counts only (no personal value).

// Prefer `blob.text()` (every browser, and the Blob that Node 22 gives a fetch Response). Fall back to FileReader for the
// test DOM's own Blob, which has no `text()` but is the only kind FileReader accepts.
const readText = (blob: Blob) =>
  typeof blob.text === 'function'
    ? blob.text()
    : new Promise<string>((resolve, reject) => {
        const reader = new FileReader()
        reader.onload = () => resolve(String(reader.result))
        reader.onerror = () => reject(reader.error)
        reader.readAsText(blob)
      })

export function useReport() {
  const [rows, setRows] = useState<{ seq: number; rows: string[][] } | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function fetchReport(seq: number) {
    setError(null)
    try {
      const { blob } = await exportFile('closeout_report', [['seq', String(seq)]])
      return blob
    } catch (e) {
      setError(refusalText(e))
      return null
    }
  }
  return {
    async save(seq: number) {
      const blob = await fetchReport(seq)
      if (blob !== null) saveBlob(blob, `tf-closeout_report-${seq}.csv`)
    },
    async show(seq: number) {
      const blob = await fetchReport(seq)
      if (blob !== null) setRows({ seq, rows: parseCsv(await readText(blob)).slice(1) })
    },
    view: (
      <>
        <FormError message={error} />
        {rows !== null && (
          <section aria-label={`Report of close ${rows.seq}`} className="print-report">
            <h2>Report of close {rows.seq}</h2>
            <p>
              <button type="button" onClick={() => window.print()}>Print</button>{' '}
              <button type="button" className="button-secondary" onClick={() => setRows(null)}>Hide report</button>
            </p>
            <DataTable
              caption={`Close-out report ${rows.seq}`}
              rowKey={(r) => r.join('|')}
              rows={rows.rows}
              columns={['Section', 'Item', 'Field', 'Value'].map((header, i) => ({ header, cell: (r: string[]) => r[i] }))}
            />
          </section>
        )}
      </>
    ),
  }
}
