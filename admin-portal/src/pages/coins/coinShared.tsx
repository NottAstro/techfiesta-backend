import { useEffect, useRef } from 'react'
import type { GatewayReason, NotReversibleBecause, RequestKind, RequestState } from '../../api/coins'

// Slice 4.4b + 4.11a2 (plan sections 6 and 12; owner answer SD-116).

export const GATEWAY_REASON_OPTIONS: ReadonlyArray<{ value: '' | GatewayReason; label: string }> = [
  { value: '', label: 'Select a gateway reason…' },
  { value: 'DUPLICATE_CHARGE', label: 'Duplicate charge' },
  { value: 'CHARGEBACK', label: 'Chargeback' },
  { value: 'GATEWAY_REVERSAL', label: 'Gateway reversal' },
]

export const GATEWAY_REASON_LABEL: Record<GatewayReason, string> = {
  DUPLICATE_CHARGE: 'Duplicate charge',
  CHARGEBACK: 'Chargeback',
  GATEWAY_REVERSAL: 'Gateway reversal',
}

/** SD-116: the staff reason on a correction entry is shown to the participant, so every reason field says so. */
export const PARTICIPANT_SEES_REASON = 'The participant sees this reason'
export const REASON_LEAD = `Required. ${PARTICIPANT_SEES_REASON}.`
/** Rejection and cancellation notes (and the approval note) are never shown to the participant (SD-116). */
export const NOTE_NOT_SHOWN = 'This note is not shown to the participant.'
export const NOTE_LEAD = `Required. ${NOTE_NOT_SHOWN}`
export const OPTIONAL_NOTE_LEAD = `Optional. ${NOTE_NOT_SHOWN}`

export const MAX_AMOUNT = 1_000_000_000

export const STATE_LABEL: Record<RequestState, string> = {
  PENDING_APPROVAL: 'Waiting for approval',
  APPLIED: 'Applied',
  REJECTED: 'Rejected',
  CANCELLED: 'Cancelled',
}

export const KIND_LABEL: Record<RequestKind, string> = {
  MANUAL_CREDIT: 'Manual credit',
  MANUAL_DEBIT: 'Manual debit',
  ADJUSTMENT: 'Linked correction',
}

export const NOT_REVERSIBLE: Record<NotReversibleBecause, string> = {
  REVERSAL: 'This entry is itself a reversal.',
  NO_BALANCE_EFFECT: 'This entry did not change the balance.',
  TOPUP_LATER: 'A top-up reversal cannot itself be reversed; use an adjustment to correct it.',
  EXPIRY_LATER: 'Expiry entries cannot be reversed yet.',
  REVERSAL_OPEN: 'A reversal request for this entry is already waiting for approval.',
  ALREADY_REVERSED: 'This entry has already been reversed.',
}

/** The amount rule of plan section 9: a whole number from 1 to 1,000,000,000. Returns the number or null. */
export function parseAmount(text: string): number | null {
  const t = text.trim()
  if (!/^[0-9]{1,10}$/.test(t)) return null
  const n = Number(t)
  return n >= 1 && n <= MAX_AMOUNT ? n : null
}
export const AMOUNT_ERROR = 'Enter a whole number of coins from 1 to 1,000,000,000.'

export const newKey = () => crypto.randomUUID().replace(/-/g, '')

/** One Idempotency-Key per form instance: reused for a retry of the same body, regenerated when it changes. */
export function useIdempotencyKey() {
  const state = useRef<{ signature: string; key: string } | null>(null)
  return {
    keyFor(body: unknown): string {
      const signature = JSON.stringify(body)
      if (state.current === null || state.current.signature !== signature) state.current = { signature, key: newKey() }
      return state.current.key
    },
    reset() {
      state.current = null
    },
  }
}

/** The "another Admin decided first" notice: it takes focus when it appears (like the settings ConflictNotice). */
export function StaleNotice({ text }: { text: string }) {
  const ref = useRef<HTMLParagraphElement>(null)
  useEffect(() => {
    ref.current?.focus()
  }, [text])
  return (
    <div role="alert" className="form-error">
      <p ref={ref} tabIndex={-1}>
        {text}
      </p>
    </div>
  )
}
