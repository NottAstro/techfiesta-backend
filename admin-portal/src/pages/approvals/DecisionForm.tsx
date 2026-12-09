import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { decideExternal } from '../../api/approvals'
import type { Decision, ExternalRequest } from '../../api/approvals'
import { ApiError } from '../../api/errors'
import { Field } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { RetryAfter } from '../../components/RetryAfter'
import { useApiForm } from '../../hooks/useApiForm'

const COPY: Record<Decision, { blurb: string; submit: string }> = {
  APPROVE: {
    blurb: 'Approving issues a Unique User ID, activates the account and emails the applicant.',
    submit: 'Approve',
  },
  REJECT: {
    blurb: 'Rejecting emails the applicant. The reason is recorded in the audit log.',
    submit: 'Reject',
  },
}

/** A decision needs a reason for both outcomes (I-12, FR-TEAM-14). `onStale` runs when the server says the
 *  application was already decided (400 `errors.decision`) or no longer exists (404): the page reloads. */
export function DecisionForm({
  request,
  decision,
  onCancel,
  onDone,
  onStale,
  onBusy,
}: {
  request: ExternalRequest
  decision: Decision
  onCancel: () => void
  onDone: () => void
  onStale: () => void
  /** Told whether a request is in flight, so the page can refuse to dismiss the dialog meanwhile. */
  onBusy: (busy: boolean) => void
}) {
  const form = useApiForm(['reason'])
  const [reason, setReason] = useState('')
  const [reasonError, setReasonError] = useState<string | undefined>()
  const copy = COPY[decision]

  useEffect(() => {
    onBusy(form.busy)
    return () => onBusy(false)
  }, [form.busy, onBusy])

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    const text = reason.trim()
    if (text === '') {
      form.clearErrors()
      setReasonError('A reason is required.')
      document.getElementById('decision-reason')?.focus()
      return
    }
    setReasonError(undefined)
    let stale = false
    const ok = await form.run(async () => {
      try {
        await decideExternal(request.id, decision, text)
      } catch (error) {
        if (error instanceof ApiError && ((error.code === 'VALIDATION_FAILED' && error.errors.decision !== undefined) || error.code === 'NOT_FOUND')) stale = true
        throw error
      }
    })
    if (ok) onDone()
    else if (stale) onStale()
  }

  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <p>
        {request.name}. {copy.blurb}
      </p>
      <Field id="decision-reason" label="Reason" multiline value={reason} onChange={setReason} error={reasonError ?? form.fieldErrors.reason} hint="Required. It is recorded in the audit log." />
      <FormError message={form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>
          {copy.submit}
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onCancel}>
          Cancel
        </button>
      </p>
    </form>
  )
}
