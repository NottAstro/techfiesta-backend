import { useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { useApiForm } from '../hooks/useApiForm'
import { Dialog } from './Dialog'
import { FormError } from './FormError'
import { ReasonField } from './ReasonField'
import { RetryAfter } from './RetryAfter'

interface ReasonDialogProps {
  open: boolean
  title: string
  /** What will happen, shown above the reason (for example the QR confirmation). */
  children?: ReactNode
  submitLabel: string
  onClose: () => void
  /** Throws an ApiError to show it inline; resolves to close the dialog. */
  onSubmit: (reason: string) => Promise<void>
  /** Field names the server may report in `errors` and that belong to this dialog besides `reason`. */
  extraFields?: readonly string[]
}

/** A dialog with one required reason (SD-93 guidance shown). The inner form mounts only while the dialog is
 *  open, so the reason and any error are gone when it closes. */
export function ReasonDialog({ open, title, children, submitLabel, onClose, onSubmit, extraFields = [] }: ReasonDialogProps) {
  const [busy, setBusy] = useState(false)
  return (
    <Dialog open={open} title={title} onClose={() => { if (!busy) onClose() }} dismissOnBackdrop={!busy} dismissOnEscape={!busy}>
      <ReasonForm submitLabel={submitLabel} onClose={onClose} onSubmit={onSubmit} onBusy={setBusy} extraFields={extraFields}>
        {children}
      </ReasonForm>
    </Dialog>
  )
}

function ReasonForm({ children, submitLabel, onClose, onSubmit, onBusy, extraFields }: Omit<ReasonDialogProps, 'open' | 'title'> & { onBusy: (b: boolean) => void; extraFields: readonly string[] }) {
  const form = useApiForm(['reason', ...extraFields])
  const [reason, setReason] = useState('')
  const [missing, setMissing] = useState<string | undefined>()

  async function submit(event: FormEvent) {
    event.preventDefault()
    const text = reason.trim()
    if (text === '') {
      form.clearErrors()
      setMissing('A reason is required.')
      document.getElementById('reason-dialog-reason')?.focus()
      return
    }
    setMissing(undefined)
    onBusy(true)
    const ok = await form.run(() => onSubmit(text))
    onBusy(false)
    if (ok) onClose()
  }

  const extra = extraFields.map((f) => form.fieldErrors[f]).filter(Boolean).join(' ')
  return (
    <form ref={form.formRef} onSubmit={submit} noValidate>
      {children}
      <ReasonField id="reason-dialog-reason" value={reason} onChange={setReason} error={missing ?? form.fieldErrors.reason} lead="Required." />
      {extra !== '' && (
        <p role="alert" className="form-error">
          {extra}
        </p>
      )}
      <FormError message={form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>
          {submitLabel}
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onClose}>
          Cancel
        </button>
      </p>
    </form>
  )
}
