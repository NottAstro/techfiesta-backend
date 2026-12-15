import { api } from './client'
import { buildQuery } from './query'
import type { Page } from './types'

// Slice 4.4b contract (docs/phase-4/4.4b-ADJUSTMENTS-CP0-PLAN.md sections 6.1 and 6.2), staff only. Public
// references only: Unique User IDs, TX- transaction ids and AJ-/RV- request refs. No internal id is used.

export type RequestTable = 'adjustments' | 'reversals'
export type RequestKind = 'MANUAL_CREDIT' | 'MANUAL_DEBIT' | 'ADJUSTMENT'
export type RequestState = 'PENDING_APPROVAL' | 'APPLIED' | 'REJECTED' | 'CANCELLED'
export type GatewayReason = 'DUPLICATE_CHARGE' | 'CHARGEBACK' | 'GATEWAY_REVERSAL'

export interface ParticipantRef {
  unique_user_id: string
  full_name: string
  state: string
}

/** The request object of every write and every list row (plan 6.2). `kind` is null on a reversal row only if the
 *  backend omits it: the portal derives the table from the `RV-` prefix of `id`. */
export interface CorrectionRequest {
  id: string
  kind: string | null
  participant: ParticipantRef
  amount: number
  direction: 'CREDIT' | 'DEBIT' | null
  linked_transaction_id: string | null
  target_transaction_id: string | null
  reason: string
  state: RequestState
  approval_required: boolean
  requested_by: { name: string; role_at_request: string; still_permitted: boolean }
  created_at: string
  decided_by: { name: string } | string | null
  decided_at: string | null
  decision_reason: string
  transaction_id: string | null
  shortfall: number | null
  gateway_reason?: GatewayReason | null
  evidence_payment?: string | null
}

export interface RequestWrite {
  ok: true
  request: CorrectionRequest
  replayed: boolean
}

export interface ParticipantView {
  ok: true
  participant: ParticipantRef
  balance: { confirmed_balance: number; active_holds: number; available_balance: number }
  holds: Array<{ hold_id: string; kind: string; amount: number; created_at: string; expires_at: string | null }>
  open_requests: { adjustments: string[]; reversals: string[] }
}

export type NotReversibleBecause =
  | 'REVERSAL'
  | 'NO_BALANCE_EFFECT'
  | 'TOPUP_LATER'
  | 'EXPIRY_LATER'
  | 'REVERSAL_OPEN'
  | 'ALREADY_REVERSED'

/** `GET /api/admin/coins/entries/:transaction_id` answers the entry's fields at the top level of the envelope
 * (the history row plus the reversal facts), like the participant lookup. */
export interface EntryDetail {
  transaction_id: string
  type: string
  amount: number
  created_at: string
  reason?: string | null
  participant: ParticipantRef
  reversible: boolean
  not_reversible_because: NotReversibleBecause | null
  reversal_request: string | null
  preview: { amount: number; would_recover: number; shortfall: number } | null
}
export type EntryView = { ok: true } & EntryDetail

export const isReversalRef = (ref: string) => ref.startsWith('RV-')
export const tableOf = (ref: string): RequestTable => (isReversalRef(ref) ? 'reversals' : 'adjustments')

/** A ref goes into a path only after this pattern check (plan 9). */
const REF = /^(AJ|RV)-[0-9A-HJKMNP-TV-Z]{8}$/
export function safeRef(ref: string): string {
  if (!REF.test(ref)) throw new Error('Invalid request reference')
  return ref
}
const UID = /^TF26-[0-9A-HJKMNP-TV-Z]{8}$/
const TX = /^TX-[0-9A-HJKMNP-TV-Z]{8}$/
export const isUniqueUserId = (value: string) => UID.test(value)
export const isTransactionId = (value: string) => TX.test(value)

export const lookupParticipant = (uniqueUserId: string) => {
  if (!UID.test(uniqueUserId)) throw new Error('Invalid Unique User ID')
  return api.get<ParticipantView>(`/admin/coins/participants/${uniqueUserId}`)
}

export const lookupEntry = (transactionId: string) => {
  if (!TX.test(transactionId)) throw new Error('Invalid transaction id')
  return api.get<EntryView>(`/admin/coins/entries/${transactionId}`)
}

export interface AdjustBody {
  unique_user_id: string
  kind: RequestKind
  amount: number
  reason: string
  direction?: 'CREDIT' | 'DEBIT'
  linked_transaction_id?: string
}

/** `idempotencyKey` is required by the backend (AJ-12): one per form instance, reused for a retry of the same body. */
export const createAdjustment = (body: AdjustBody, idempotencyKey: string) =>
  api.post<RequestWrite>('/admin/coins/adjust', body, { 'Idempotency-Key': idempotencyKey })

export interface ReversalBody {
  transaction_id: string
  reason: string
  gateway_reason?: GatewayReason
  evidence_payment?: string
}

export const createReversal = (body: ReversalBody, idempotencyKey: string) =>
  api.post<RequestWrite>('/admin/coins/reversals', body, { 'Idempotency-Key': idempotencyKey })

export const listRequests = (table: RequestTable, state: RequestState | '', page: number, pageSize: number) =>
  api.get<Page<CorrectionRequest>>(
    `/admin/coins/${table}${buildQuery([
      ['state', state],
      ['page', page],
      ['page_size', pageSize],
    ])}`,
  )

export type RequestAction = 'approve' | 'reject' | 'cancel'

/** Approve takes an optional `note`; reject and cancel take a required `reason` (plan 6.2). */
export const decideRequest = (ref: string, action: RequestAction, text: string) => {
  const body = action === 'approve' ? (text === '' ? {} : { note: text }) : { reason: text }
  return api.post<RequestWrite>(`/admin/coins/${tableOf(ref)}/${safeRef(ref)}/${action}`, body)
}
