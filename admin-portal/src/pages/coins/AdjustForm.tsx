import { useState } from 'react'
import type { FormEvent } from 'react'
import { createAdjustment, isTransactionId } from '../../api/coins'
import type { AdjustBody, ParticipantRef, RequestKind, RequestWrite } from '../../api/coins'
import { Dialog } from '../../components/Dialog'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { useApiForm } from '../../hooks/useApiForm'
import { AMOUNT_ERROR, KIND_LABEL, REASON_LEAD, parseAmount, useIdempotencyKey } from './coinShared'

const KINDS: RequestKind[] = ['MANUAL_CREDIT', 'MANUAL_DEBIT', 'ADJUSTMENT']

/** The plain-language result of a write: 201 applied, 202 waiting for an Admin (plan 6.1, section 12). */
export function resultText(result: RequestWrite): string {
  const r = result.request
  const again = result.replayed ? ' This was already submitted; nothing was repeated.' : ''
  if (r.state === 'PENDING_APPROVAL') return `Sent for Admin approval: ${r.id}. This request waits for an Admin; no coins have moved.${again}`
  // A replay returns the request as it is now, which may since have been rejected or cancelled.
  if (r.state === 'REJECTED') return `${r.id} was rejected by an Admin; no coins moved.${again}`
  if (r.state === 'CANCELLED') return `${r.id} was cancelled; no coins moved.${again}`
  return `Applied: ${r.transaction_id ?? r.id}.${again}`
}

/** Create a manual credit, a manual debit or a linked correction for one looked-up participant. The Unique User
 *  ID comes from the lookup, so it is never typed twice. */
export function AdjustForm({ participant, onResult }: { participant: ParticipantRef; onResult: (result: RequestWrite) => void }) {
  const form = useApiForm(['amount', 'reason', 'kind', 'direction', 'linked_transaction_id', 'unique_user_id'])
  const key = useIdempotencyKey()
  const [kind, setKind] = useState<RequestKind>('MANUAL_CREDIT')
  const [direction, setDirection] = useState<'CREDIT' | 'DEBIT'>('CREDIT')
  const [link, setLink] = useState('')
  const [amount, setAmount] = useState('')
  const [reason, setReason] = useState('')
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [confirm, setConfirm] = useState<AdjustBody | null>(null)

  function onSubmit(event: FormEvent) {
    event.preventDefault()
    const next: Record<string, string> = {}
    const n = parseAmount(amount)
    if (n === null) next.amount = AMOUNT_ERROR
    const text = reason.trim()
    if (text === '') next.reason = 'A reason is required.'
    const tx = link.trim().toUpperCase()
    if (kind === 'ADJUSTMENT' && !isTransactionId(tx)) next.linked_transaction_id = 'Enter the transaction id of the entry, like TX-ABCD2345.'
    setErrors(next)
    if (Object.keys(next).length > 0) {
      form.clearErrors()
      window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
      return
    }
    const body: AdjustBody = { unique_user_id: participant.unique_user_id, kind, amount: n as number, reason: text }
    if (kind === 'ADJUSTMENT') {
      body.direction = direction
      body.linked_transaction_id = tx
    }
    setConfirm(body)
  }

  async function send(body: AdjustBody) {
    let result: RequestWrite | undefined
    const ok = await form.run(async () => {
      result = await createAdjustment(body, key.keyFor(body))
    })
    setConfirm(null)
    if (ok && result !== undefined) {
      key.reset()
      setAmount('')
      setReason('')
      setLink('')
      onResult(result)
    }
  }

  const err = (name: string) => errors[name] ?? form.fieldErrors[name]
  const sign = (b: AdjustBody) => (b.kind === 'MANUAL_CREDIT' || b.direction === 'CREDIT' ? 'Credit' : 'Debit')

  return (
    <>
      <form ref={form.formRef} onSubmit={onSubmit} noValidate aria-label="Coin correction">
        <SelectField
          id="adjust-kind"
          label="Type"
          value={kind}
          onChange={(v) => setKind(v as RequestKind)}
          options={KINDS.map((k) => ({ value: k, label: KIND_LABEL[k] }))}
          error={err('kind')}
        />
        {kind === 'ADJUSTMENT' && (
          <>
            <SelectField
              id="adjust-direction"
              label="Direction"
              value={direction}
              onChange={(v) => setDirection(v as 'CREDIT' | 'DEBIT')}
              options={[
                { value: 'CREDIT', label: 'Credit' },
                { value: 'DEBIT', label: 'Debit' },
              ]}
              error={err('direction')}
            />
            <Field id="adjust-link" label="Linked transaction id" value={link} onChange={setLink} error={err('linked_transaction_id')} hint="The entry this correction belongs to, for example TX-ABCD2345. It must be this participant's entry." />
          </>
        )}
        <Field id="adjust-amount" label="Amount (coins)" value={amount} onChange={setAmount} inputMode="numeric" error={err('amount')} hint="A whole number of coins, always positive. The type or direction sets credit or debit." />
        <ReasonField id="adjust-reason" value={reason} onChange={setReason} error={err('reason')} lead={REASON_LEAD} />
        <FormError message={form.formError} />
        <RetryAfter message={form.retry.message} wait={form.retry.wait} />
        <p>
          <button type="submit" disabled={form.disabled}>
            Review correction
          </button>
        </p>
      </form>
      <Dialog open={confirm !== null} title="Confirm correction" onClose={() => { if (!form.busy) setConfirm(null) }} dismissOnBackdrop={!form.busy} dismissOnEscape={!form.busy}>
        {confirm && (
          <div>
            <p>
              {sign(confirm)} {confirm.amount} coins {confirm.kind === 'MANUAL_CREDIT' ? 'to' : confirm.kind === 'MANUAL_DEBIT' ? 'from' : 'for'} {participant.full_name} ({participant.unique_user_id}).
            </p>
            <p>Reason: {confirm.reason}</p>
            <p>
              <button type="button" disabled={form.disabled} onClick={() => void send(confirm)}>
                Confirm
              </button>{' '}
              <button type="button" className="button-secondary" disabled={form.busy} onClick={() => setConfirm(null)}>
                Back
              </button>
            </p>
          </div>
        )}
      </Dialog>
    </>
  )
}
