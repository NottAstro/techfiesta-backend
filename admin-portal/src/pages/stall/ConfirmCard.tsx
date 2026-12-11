import { useEffect, useRef, useState } from 'react'
import { confirmHandover } from '../../api/redemption'
import type { ConfirmBody, HoldRow } from '../../api/redemption'
import { FormError } from '../../components/FormError'
import { RetryAfter } from '../../components/RetryAfter'
import { useApiForm } from '../../hooks/useApiForm'
import { useIdempotencyKey } from '../coins/coinShared'

/** Shown when no answer arrived: the request may or may not have been recorded, so the vendor retries the same
 *  card (the same Idempotency-Key makes a retry safe). Nothing is stored on the device (AT-RDM-20, FR-RDM-8). */
export const NOT_CONFIRMED = 'Not confirmed: check the connection and try again.'

interface CardProps {
  row: HoldRow
  /** The code the vendor typed, when this card came from "Find"; absent for a selection from the waiting list. */
  code?: string
  onConfirmed: () => void
  onDismiss: () => void
}

/** The preview card (AT-RDM-16): the participant's name, the item and the price come BEFORE the Confirm button.
 *  One Idempotency-Key per card: a retry of the same body reuses it, a changed body (another code or another
 *  redemption) gets a new one. The card is remounted for every lookup, so an edit always starts a new key. */
export function ConfirmCard({ row, code, onConfirmed, onDismiss }: CardProps) {
  const form = useApiForm(['code', 'redemption'])
  const key = useIdempotencyKey()
  const headingRef = useRef<HTMLHeadingElement>(null)
  const [done, setDone] = useState<{ replayed: boolean } | null>(null)

  useEffect(() => {
    headingRef.current?.focus()
  }, [])

  async function confirm() {
    const body: ConfirmBody = code === undefined ? { redemption: row.redemption } : { redemption: row.redemption, code }
    let replayed = false
    const ok = await form.run(
      async () => {
        replayed = (await confirmHandover(body, key.keyFor(body))).replayed
      },
      { NETWORK_ERROR: NOT_CONFIRMED },
    )
    if (ok) {
      setDone({ replayed })
      onConfirmed()
    }
  }

  const problem = form.fieldErrors.code ?? form.fieldErrors.redemption ?? null

  if (done !== null) {
    return (
      <section aria-labelledby="card-h" className="stall-card">
        <h2 id="card-h" ref={headingRef} tabIndex={-1}>
          Handed over
        </h2>
        <p role="status">
          {row.item.name} to {row.participant_name}: {row.price_coins} coins settled.
          {done.replayed ? ' This was already confirmed; nothing was repeated.' : ''}
        </p>
        <p>
          <button type="button" onClick={onDismiss}>
            Done
          </button>
        </p>
      </section>
    )
  }

  return (
    <section aria-labelledby="card-h" className="stall-card">
      <h2 id="card-h" ref={headingRef} tabIndex={-1}>
        Check the participant
      </h2>
      <dl>
        <dt>Name</dt>
        <dd>{row.participant_name}</dd>
        <dt>Item</dt>
        <dd>{row.item.name}</dd>
        <dt>Price</dt>
        <dd>{row.price_coins} coins</dd>
      </dl>
      {problem !== null && (
        <p role="alert" className="form-error">
          {problem}
        </p>
      )}
      <FormError message={form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="button" disabled={form.disabled} onClick={() => void confirm()}>
          Confirm handover
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onDismiss}>
          Not this person
        </button>
      </p>
    </section>
  )
}
