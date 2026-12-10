import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { decideRequest } from '../../api/coins'
import type { CorrectionRequest, RequestAction, RequestWrite } from '../../api/coins'
import { ApiError } from '../../api/errors'
import { Field } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { useApiForm } from '../../hooks/useApiForm'
import { NOTE_LEAD, NOTE_NOT_SHOWN } from './coinShared'

const COPY: Record<RequestAction, { blurb: string; submit: string; label: string }> = {
  approve: { blurb: 'Approving posts the correction to the ledger now.', submit: 'Approve', label: 'Approval note (optional)' },
  reject: { blurb: 'Rejecting moves no coins.', submit: 'Reject', label: 'Rejection note' },
  cancel: { blurb: 'Cancelling withdraws your request. No coins move.', submit: 'Cancel request', label: 'Cancellation note' },
}

/** Approve (optional note), reject or cancel (a note is required). On a 409 `errors.state`, or a 404, the page
 *  refetches and shows the request's current state (`onStale`); other errors stay inline and the row stays. */
export function RequestDecisionForm({
  request,
  action,
  onCancel,
  onDone,
  onStale,
  onBusy,
}: {
  request: CorrectionRequest
  action: RequestAction
  onCancel: () => void
  onDone: (result: RequestWrite) => void
  onStale: () => void
  onBusy: (busy: boolean) => void
}) {
  const form = useApiForm(['reason', 'note'])
  const [text, setText] = useState('')
  const [textError, setTextError] = useState<string | undefined>()
  const copy = COPY[action]

  useEffect(() => {
    onBusy(form.busy)
    return () => onBusy(false)
  }, [form.busy, onBusy])

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    const value = text.trim()
    if (action !== 'approve' && value === '') {
      form.clearErrors()
      setTextError('A note is required.')
      document.getElementById('decision-note')?.focus()
      return
    }
    setTextError(undefined)
    let stale = false
    let result: RequestWrite | undefined
    const ok = await form.run(async () => {
      try {
        result = await decideRequest(request.id, action, value)
      } catch (error) {
        if (error instanceof ApiError && ((error.status === 409 && error.errors.state !== undefined) || error.code === 'NOT_FOUND')) stale = true
        throw error
      }
    })
    if (ok && result !== undefined) onDone(result)
    else if (stale) onStale()
  }

  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <p>
        {request.id}: {request.participant.full_name} ({request.participant.unique_user_id}), {request.amount} coins. {copy.blurb}
      </p>
      {action === 'approve' ? (
        <Field id="decision-note" label={copy.label} multiline value={text} onChange={setText} error={form.fieldErrors.note} hint={NOTE_NOT_SHOWN} />
      ) : (
        <ReasonField id="decision-note" label={copy.label} value={text} onChange={setText} error={textError ?? form.fieldErrors.reason} lead={NOTE_LEAD} />
      )}
      <FormError message={form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>
          {copy.submit}
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onCancel}>
          Back
        </button>
      </p>
    </form>
  )
}
