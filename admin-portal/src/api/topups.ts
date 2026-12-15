import { api } from './client'
import { buildQuery } from './query'
import type { Page } from './types'

// Slice 4.11a2 contract (docs/phase-4/SMALL-SLICES-4.6b2-4.7b2-4.11a2-4.12b2-CP0-PLAN.md §C.3): Admin and Coin
// Manager top-up exceptions view. Unique User IDs and TU-/PY- refs only (X-9: no full_name, email, mobile or SAP ID).

export type TopUpState = 'AWAITING_PAYMENT' | 'CREDITED' | 'UNFULFILLED'
export type TopUpException =
  | 'SUCCESS_NOT_APPLIED'
  | 'LATE_CAPTURE'
  | 'DUPLICATE_CAPTURE'
  | 'REFUNDED'
  | 'DISPUTED'
  | 'AMOUNT_MISMATCH'
  | 'ORDER_MISMATCH'
  | 'REVERSED'
  | 'SHORTFALL'

export interface TopUpReversalSummary {
  ref: string
  state: string
  amount: number
  recovered: number | null
  shortfall: number | null
}

export interface TopUpRow {
  ref: string
  participant: { unique_user_id: string }
  state: TopUpState
  close_reason: string | null
  amount_paise: number
  coins: number
  created_at: string
  resolved_at: string | null
  exceptions: TopUpException[]
  reversal: TopUpReversalSummary | null
}

export interface TopUpPayment {
  ref: string
  state: string
  terminal_reason: string | null
  applied_outcome: string
  amount_paise: number
  receipt_outcomes: Record<string, number>
}

export interface TopUpDetail extends TopUpRow {
  transaction_id: string | null
  payments: TopUpPayment[]
}

const TOPUP_REF = /^TU-[0-9A-HJKMNP-TV-Z]{8}$/
export const isTopUpRef = (value: string) => TOPUP_REF.test(value)
export function safeTopUpRef(ref: string): string {
  if (!TOPUP_REF.test(ref)) throw new Error('Invalid top-up reference')
  return ref
}

export const listTopUps = ({
  state = '',
  exception = '',
  participant = '',
  page = 1,
  pageSize = 25,
}: {
  state?: TopUpState | ''
  exception?: TopUpException | ''
  participant?: string
  page?: number
  pageSize?: number
}) =>
  api.get<Page<TopUpRow>>(
    `/admin/topups${buildQuery([
      ['state', state],
      ['exception', exception],
      ['participant', participant],
      ['page', page],
      ['page_size', pageSize],
    ])}`,
  )

export const getTopUp = (ref: string) => api.get<{ ok: true; topup: TopUpDetail }>(`/admin/topups/${safeTopUpRef(ref)}`)
