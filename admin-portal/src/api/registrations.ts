import { api } from './client'
import { buildQuery, pathId } from './query'
import type { Page } from './types'

// Slice 4.6a2: the staff registration reads (docs/api/CONVENTIONS.md section 9k). Read only. The participant
// is shown by name and Unique User ID only (NFR-PRIV-1); there is no email, mobile or SAP ID to display.

export const REGISTRATION_STATES = ['PENDING_PAYMENT', 'PENDING_TEAM_CONFIRMATION', 'CONFIRMED', 'CHECKED_IN', 'CANCELLED', 'VOID'] as const
export type RegistrationState = (typeof REGISTRATION_STATES)[number]

export interface StaffParticipant {
  name: string
  unique_user_id: string | null
}

export interface StaffRegistrationRow {
  registration_id: string
  participant: StaffParticipant
  state: RegistrationState
  option: string | null
  is_paid: boolean
  void_reason: string | null
  order_id: string
  created_at: string | null
}

export interface RegistrationEventSummary {
  id: number
  ref: string
  slug: string
  title: string
  capacity_limit: number | null
  places_taken: number
  places_reserved: number
  /** null when the event has no limit. */
  places_remaining: number | null
}

export interface StaffRegistrationPage extends Page<StaffRegistrationRow> {
  event: RegistrationEventSummary
}

export interface StaffRegistrationDetail {
  registration_id: string
  event: { id: number; ref: string; slug: string; title: string }
  participant: StaffParticipant
  state: RegistrationState
  option: string | null
  is_paid: boolean
  fee_amount: number
  mode: string
  void_reason: string | null
  created_at: string | null
  paid_at: string | null
  voided_at: string | null
  /** Slice 4.6d1: an Admin's cancellation (FR-REG-35); the token is kept but its QR is dead (RL-8). */
  cancelled_at: string | null
  cancellation_reason: string | null
  qr_invalidated_at: string | null
  order: {
    order_id: string
    state: string
    reservation_expires_at: string | null
    created_at: string | null
    expired_at: string | null
    payment: { payment_id: string; state: string } | null
    state_history: Array<{ from: string | null; to: string; at: string | null }>
  }
}

export interface RegistrationQuery {
  state?: string
  q?: string
  page?: number
  page_size?: number
}

export const listEventRegistrations = (eventId: number, q: RegistrationQuery) =>
  api.get<StaffRegistrationPage>(
    `/admin/events/${pathId(eventId)}/registrations${buildQuery([
      ['state', q.state],
      ['q', q.q?.trim()],
      ['page', q.page],
      ['page_size', q.page_size],
    ])}`,
  )

const REF = /^RG-[0-9A-HJKMNP-TV-Z]{8}$/

export const getRegistration = async (ref: string): Promise<StaffRegistrationDetail> => {
  if (!REF.test(ref)) throw new Error('Invalid reference')
  return (await api.get<{ ok: true; registration: StaffRegistrationDetail }>(`/admin/registrations/${ref}`)).registration
}

// Slice 4.6d1 (plan 4.6d section 8, RL-9): an Admin cancels one registration. The reason is shown to the
// participant (B-5). 200 with `replayed`, the registration, the reversal of its reward (null when it had none)
// and whether a place came back. A team row needs `scope: "TEAM"` (a later release).
export interface CancelResult {
  ok: true
  replayed: boolean
  registration: StaffRegistrationDetail
  reversal: { reversal_id: string; amount: number; recovered: number; shortfall: number } | null
  place_returned: boolean
}

export const cancelRegistration = (ref: string, body: { reason: string }) =>
  api.post<CancelResult>(`/admin/registrations/${ref}/cancel`, body)
