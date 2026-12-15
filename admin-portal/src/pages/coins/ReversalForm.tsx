import { useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import { createReversal } from '../../api/coins'
import type { EntryDetail, GatewayReason, ReversalBody, RequestWrite } from '../../api/coins'
import type { TopUpPayment } from '../../api/topups'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { useApiForm } from '../../hooks/useApiForm'
import { GATEWAY_REASON_OPTIONS, NOT_REVERSIBLE, REASON_LEAD, useIdempotencyKey } from './coinShared'

const PY_PATTERN = /^PY-[0-9A-HJKMNP-TV-Z]{8}$/

/** The reversal request for one looked-up entry (4.4b + 4.11a2 top-up mode): previews recovery/shortfall, shows
 *  why an entry cannot be reversed, and for TOPUP_CREDIT collects gateway_reason and evidence_payment. */
export function ReversalForm({
  entry,
  isAdmin,
  evidencePayments,
  onCancel,
  onResult,
  onBusy,
}: {
  entry: EntryDetail
  isAdmin: boolean
  evidencePayments?: TopUpPayment[]
  onCancel: () => void
  onResult: (result: RequestWrite) => void
  onBusy: (busy: boolean) => void
}) {
  const isTopup = entry.type === 'TOPUP_CREDIT' || evidencePayments !== undefined
  const successPayments = useMemo(
    () => (evidencePayments ?? []).filter((p) => p.state === 'SUCCESS'),
    [evidencePayments],
  )
  const form = useApiForm(['reason', 'transaction_id', 'gateway_reason', 'evidence_payment'])
  const key = useIdempotencyKey()
  const [reason, setReason] = useState('')
  const [gatewayReason, setGatewayReason] = useState<'' | GatewayReason>('')
  const [evidencePayment, setEvidencePayment] = useState(() => {
    const first = successPayments[0]
    return successPayments.length === 1 && first !== undefined ? first.ref : ''
  })
  const [localErrors, setLocalErrors] = useState<{
    reason?: string
    gateway_reason?: string
    evidence_payment?: string
  }>({})

  useEffect(() => {
    onBusy(form.busy)
    return () => onBusy(false)
  }, [form.busy, onBusy])

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    const nextErrors: typeof localErrors = {}
    const text = reason.trim()
    const py = evidencePayment.trim().toUpperCase()
    if (isTopup) {
      if (gatewayReason === '') nextErrors.gateway_reason = 'Select a gateway reason.'
      if (!PY_PATTERN.test(py)) nextErrors.evidence_payment = 'Select or enter a payment reference like PY-ABCD2345.'
    }
    if (text === '') nextErrors.reason = 'A reason is required.'
    if (Object.keys(nextErrors).length > 0) {
      form.clearErrors()
      setLocalErrors(nextErrors)
      if (nextErrors.gateway_reason) document.getElementById('reversal-gateway-reason')?.focus()
      else if (nextErrors.evidence_payment) document.getElementById('reversal-evidence-payment')?.focus()
      else document.getElementById('reversal-reason')?.focus()
      return
    }
    setLocalErrors({})
    const body: ReversalBody = isTopup
      ? {
          transaction_id: entry.transaction_id,
          reason: text,
          gateway_reason: gatewayReason as GatewayReason,
          evidence_payment: py,
        }
      : { transaction_id: entry.transaction_id, reason: text }
    let result: RequestWrite | undefined
    const ok = await form.run(async () => {
      result = await createReversal(body, key.keyFor(body))
    })
    if (ok && result !== undefined) onResult(result)
  }

  const why = entry.not_reversible_because
  const paymentOptions = [
    { value: '', label: 'Select a SUCCESS payment…' },
    ...successPayments.map((p) => ({
      value: p.ref,
      label: `${p.ref} (${(p.amount_paise / 100).toFixed(2)} INR, ${p.applied_outcome})`,
    })),
  ]

  return (
    <div>
      <p>
        {entry.transaction_id}: {entry.type}, {entry.amount} coins, for{' '}
        {entry.participant.full_name === entry.participant.unique_user_id
          ? entry.participant.unique_user_id
          : `${entry.participant.full_name} (${entry.participant.unique_user_id})`}
        .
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
              {entry.preview.shortfall > 0 ? `; the shortfall is ${entry.preview.shortfall}` : ''}. The Admin decision
              judges this again.
            </p>
          )}
          {!isAdmin && (
            <p>
              {isTopup
                ? "A Coin Manager's request waits for an Admin."
                : 'Waits for Admin approval: no coins move until an Admin approves.'}
            </p>
          )}
          {isTopup && (
            <>
              <SelectField
                id="reversal-gateway-reason"
                label="Gateway reason"
                value={gatewayReason}
                onChange={(v) => setGatewayReason(v as '' | GatewayReason)}
                options={GATEWAY_REASON_OPTIONS}
                error={localErrors.gateway_reason ?? form.fieldErrors.gateway_reason}
              />
              {evidencePayments !== undefined ? (
                <SelectField
                  id="reversal-evidence-payment"
                  label="Evidence payment"
                  value={evidencePayment}
                  onChange={setEvidencePayment}
                  options={paymentOptions}
                  error={localErrors.evidence_payment ?? form.fieldErrors.evidence_payment}
                />
              ) : (
                <Field
                  id="reversal-evidence-payment"
                  label="Evidence payment"
                  value={evidencePayment}
                  onChange={setEvidencePayment}
                  error={localErrors.evidence_payment ?? form.fieldErrors.evidence_payment}
                  hint="Enter a PY- reference of a successful payment on this top-up."
                  autoComplete="off"
                />
              )}
            </>
          )}
          <ReasonField
            id="reversal-reason"
            value={reason}
            onChange={setReason}
            error={localErrors.reason ?? form.fieldErrors.reason}
            lead={REASON_LEAD}
          />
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
