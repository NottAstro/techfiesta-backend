import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { completeFestivalAccommodation, exportFilename, exportForWarden, recentExports, suggestedSince, withOffset } from '../../api/accommodation'
import type { ExportScope, RecentExport } from '../../api/accommodation'
import { saveBlob } from '../../api/blobs'
import { ApiError } from '../../api/errors'
import { presentError } from '../../api/messages'
import { formatInstant } from '../../auth/roleLabels'
import { Field, SelectField } from '../../components/Field'
import { ReasonDialog } from '../../components/ReasonDialog'

// Slice 4.13b: "Export for warden". Admin only (the page is behind MANAGE_ACCOMMODATION, and the server checks it
// again). The file holds what the warden needs to allot rooms (4.13d: no money) and never any medical, accessibility or
// emergency data. It is
// handed to the warden outside the system (ED-35): there is no sharing, link or email here.

const SCOPES = [
  { value: 'FULL', label: 'Full list (everyone confirmed)' },
  { value: 'DELTA', label: 'Changes since the last export' },
] as const

export function WardenExport() {
  const [scope, setScope] = useState<ExportScope>('FULL')
  const [since, setSince] = useState('')
  const [reason, setReason] = useState('')
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const [completeOpen, setCompleteOpen] = useState(false)
  const [recent, setRecent] = useState<RecentExport[]>([])
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    recentExports()
      .then((rows) => {
        if (cancelled) return
        setRecent(rows)
        setSince((current) => current || suggestedSince(rows[0]))
      })
      .catch(() => {
        /* the list is a convenience: without it the date is typed */
      })
    return () => {
      cancelled = true
    }
  }, [])

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setErrors({})
    setMessage('')
    const fields: Record<string, string> = {}
    const iso = scope === 'DELTA' ? withOffset(since) : undefined
    if (scope === 'DELTA' && !iso) fields.since = 'Choose the date and time to export changes from.'
    if (reason.trim().length < 5) fields.reason = 'Give a reason of at least 5 characters.'
    if (Object.keys(fields).length > 0) return setErrors(fields)
    setBusy(true)
    try {
      const { blob } = await exportForWarden({ scope, ...(iso ? { since: iso } : {}), reason: reason.trim() })
      saveBlob(blob, exportFilename(scope))
      setMessage('The file was downloaded and this export was recorded. Give it only to the warden.')
      setReason('')
      recentExports()
        .then((rows) => {
          if (mounted.current) setRecent(rows)
        })
        .catch(() => undefined)
    } catch (error) {
      if (!(error instanceof ApiError)) setMessage('Something went wrong. Try again.')
      else if (error.code === 'VALIDATION_FAILED' && Object.keys(error.errors).length > 0) {
        setErrors(error.errors)
        if (error.errors.export !== undefined) setMessage(error.errors.export)
      } else setMessage(presentError(error).message)
    } finally {
      if (mounted.current) setBusy(false)
    }
  }

  return (
    <section aria-labelledby="warden-export-heading" className="warden-export">
      <h2 id="warden-export-heading">Export for warden</h2>
      <p>
        Personal data for hostel allocation. Give the file only to the warden, outside this system. Do not forward it or print more copies than needed. The file has
        no medical, accessibility or emergency-contact columns. Each export is recorded, and the other Admin is notified by email that it was generated.
      </p>
      <form onSubmit={onSubmit} noValidate>
        <SelectField id="warden-export-scope" label="What to export" value={scope} onChange={(v) => setScope(v as ExportScope)} options={SCOPES} error={errors.scope} />
        {scope === 'DELTA' && (
          <Field
            id="warden-export-since"
            label="Confirmed since"
            type="datetime-local"
            value={since}
            onChange={setSince}
            error={errors.since}
            hint="Pre-filled with the last export, minus 10 minutes, so nothing confirmed just after it is missed."
          />
        )}
        <Field
          id="warden-export-reason"
          label="Reason"
          value={reason}
          onChange={setReason}
          error={errors.reason}
          hint="For example: Warden, Hostel B, first list. Do not write student details."
        />
        {message && <p role="status">{message}</p>}
        <p>
          <button type="submit" disabled={busy}>{busy ? 'Preparing…' : 'Download'}</button>
          {' '}
          <button type="button" onClick={() => setCompleteOpen(true)}>Mark festival complete</button>
        </p>
      </form>
      <ReasonDialog
        open={completeOpen}
        title="Mark festival complete"
        submitLabel="Mark festival complete"
        extraFields={['festival']}
        onClose={() => setCompleteOpen(false)}
        onSubmit={async (r) => {
          const outcome = await completeFestivalAccommodation(r)
          if (mounted.current) {
            setMessage(
              `Festival accommodation marked complete: ${outcome.completed} completed, ${outcome.left_paid} awaiting review left unchanged.`,
            )
            setCompleteOpen(false)
          }
        }}
      >
        <p>
          Every CONFIRMED application will move to COMPLETED after the festival ends. Applications awaiting review are kept untouched and counted in the summary.
        </p>
      </ReasonDialog>
      {recent.length > 0 && (
        <>
          <h3>Recent exports</h3>
          <ul aria-label="Recent warden exports">
            {recent.map((r) => (
              <li key={r.at}>
                {formatInstant(r.at)} · {r.scope === 'DELTA' ? 'Changes' : 'Full list'}
                {r.rows !== null ? ` · ${r.rows} ${r.rows === 1 ? 'person' : 'people'}` : ''}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}
