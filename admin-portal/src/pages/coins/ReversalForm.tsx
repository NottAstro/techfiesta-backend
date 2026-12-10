import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { createReversal } from '../../api/coins'
import type { EntryDetail, RequestWrite } from '../../api/coins'
import { FormError } from '../../components/FormError'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { useApiForm } from '../../hooks/useApiForm'
import { NOT_REVERSIBLE, REASON_LEAD, useIdempotencyKey } from './coinShared'

/** The reversal request for one looked-up entry (plan 12): the preview, why it cannot be reversed, and for a
 *  Coin Manager the note that it waits for an Admin. Shown inside a Dialog by the page. */
export function ReversalForm({
  entry,
  isAdmin,
  onCancel,
  onResult,
  onBusy,
}: {
  entry: EntryDetail
  isAdmin: boolean
  onCancel: () => void
  onResult: (result: RequestWrite) => void
  onBusy: (busy: boolean) => void
}) {
  const form = useApiForm(['reason', 'transaction_id'])
  const key = useIdempotencyKey()
  const [reason, setReason] = useState('')
  const [reasonError, setReasonError] = useState<string | undefined>()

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
      document.getElementById('reversal-reason')?.focus()
      return
    }
    setReasonError(undefined)
    const body = { transaction_id: entry.transaction_id, reason: text }
    let result: RequestWrite | undefined
    const ok = await form.run(async () => {
      result = await createReversal(body, key.keyFor(body))
    })
    if (ok && result !== undefined) onResult(result)
  }

  const why = entry.not_reversible_because
  return (
    <div>
      <p>
        {entry.transaction_id}: {entry.type}, {entry.amount} coins, for {entry.participant.full_name} ({entry.participant.unique_user_id}).
      </p>
      {!entry.reversible ? (
        <>
          <p role="status">{why !== null ? NOT_REVERSIBLE[why] : 'This entry cannot be reversed.'}</p>
          <p>
            <button type="button" className="button-secondary" onClick={onCancel}>
              Close
            </button>
          </p>
        </>
      ) : (
        <form ref={form.formRef} onSubmit={onSubmit} noValidate aria-label="Reversal request">
          {entry.preview && (
            <p>
              Preview: reversing recovers {entry.preview.would_recover} of {entry.preview.amount} coins
              {entry.preview.shortfall > 0 ? `; the shortfall is ${entry.preview.shortfall}` : ''}. The Admin decision judges this again.
            </p>
          )}
          {!isAdmin && <p>Waits for Admin approval: no coins move until an Admin approves.</p>}
          <ReasonField id="reversal-reason" value={reason} onChange={setReason} error={reasonError ?? form.fieldErrors.reason} lead={REASON_LEAD} />
          <FormError message={form.formError} />
          <RetryAfter message={form.retry.message} wait={form.retry.wait} />
          <p>
            <button type="submit" disabled={form.disabled}>
              {isAdmin ? 'Reverse entry' : 'Request reversal'}
            </button>{' '}
            <button type="button" className="button-secondary" disabled={form.busy} onClick={onCancel}>
              Cancel
            </button>
          </p>
        </form>
      )}
    </div>
  )
}
