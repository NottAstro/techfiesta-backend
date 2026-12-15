import { api } from './client'
import { buildQuery, pathId } from './query'
import type { EventState } from './events'
import type { Page } from './types'

// Slice 4.6f contract: docs/api/CONVENTIONS.md section 9y & docs/phase-4/4.6f-RESULTS-CP0-PLAN.md.

export interface PersonSummary {
  name: string
  unique_user_id: string
}

export interface TeamMemberRow {
  registration: string
  participant: PersonSummary
  state: string
  checked_in: boolean
}

export interface ResultPlacementRow {
  position: number
  registration?: string
  participant?: PersonSummary
  team?: string
  team_name?: string
  leader?: PersonSummary
  members?: TeamMemberRow[]
  member_count?: number
  registration_state: string | null
  still_live: boolean
  checked_in: boolean
  checked_in_at_submission: boolean
}

export interface ResultRevisionSummary {
  ref: string
  revision: number
  notes: string
  reason: string
  submitted_at: string
  submitted_by: { name: string }
  superseded_at: string | null
}

export interface CurrentResult extends ResultRevisionSummary {
  placements: ResultPlacementRow[]
}

export interface FinalisationAwardRow {
  position: number
  registration: string
  team: string | null
  participant: PersonSummary
  team_size: number
  share: number
  entry: string | null
  reversal_entry: string | null
}

export interface EventFinalisationDetail {
  ref: string
  finalised_at: string
  reward: number
  config_version: number
  rewarded_positions: string
  reason: string
  reversed_at: string | null
  reversal_reason: string | null
  awards: FinalisationAwardRow[]
}

export interface RecipientPreviewRow {
  position: number
  registration: string
  participant: PersonSummary
  share: number
  team_size?: number
  team?: string
  team_name?: string
}

export interface EventResultsPayload {
  event: {
    id: number
    ref: string
    title: string
    state: EventState
    version: number
    participation_mode: 'SOLO' | 'TEAM'
    winner_coin_reward: number
  }
  current: CurrentResult | null
  history: ResultRevisionSummary[]
  finalisation: EventFinalisationDetail | null
  reversed_finalisations: EventFinalisationDetail[]
  recipients_preview: RecipientPreviewRow[]
  total_preview: number
  settled_markets: string[]
}

export interface ResultCandidate {
  registration?: string
  team?: string
  team_name?: string
  participant: PersonSummary
  member_count?: number
  members?: TeamMemberRow[]
  state: string
  checked_in: boolean
}

export type SubmitPlacement = { position: number; registration: string } | { position: number; team: string }

export interface SubmitResultsResponse {
  result: { ref: string; revision: number }
  event: { id: number; ref: string; state: EventState; version: number }
}

export interface FinaliseResponse {
  replayed: boolean
  finalisation: { ref: string; reward: number; config_version: number; reversed: boolean }
  total_issued: number
  event: { id: number; ref: string; state: EventState; version: number }
}

export interface UnfinaliseResponse {
  finalisation: { ref: string; reward: number; config_version: number; reversed: boolean }
  reversals: Array<{
    position: number
    amount: number
    recovered: number
    shortfall: number
    already_reversed: boolean
  }>
  shortfall_total: number
  settled_markets: string[]
  event: { id: number; ref: string; state: EventState; version: number }
}

export const getEventResults = (eventId: number) =>
  api.get<{ ok: true } & EventResultsPayload>(`/admin/events/${pathId(eventId)}/results`)

export const getResultCandidates = (eventId: number, q: { q?: string; page?: number } = {}) =>
  api.get<Page<ResultCandidate>>(
    `/admin/events/${pathId(eventId)}/results/candidates${buildQuery([
      ['q', q.q?.trim()],
      ['page', q.page],
    ])}`,
  )

export const submitEventResults = (
  eventId: number,
  body: { expected_revision: number; placements: SubmitPlacement[]; notes: string; reason: string },
) => api.post<{ ok: true } & SubmitResultsResponse>(`/admin/events/${pathId(eventId)}/results`, body)

export const finaliseEvent = (
  eventId: number,
  body: { expected_revision: number; expected_reward: number; reason: string },
) => api.post<{ ok: true } & FinaliseResponse>(`/admin/events/${pathId(eventId)}/finalize`, body)

export const unfinaliseEvent = (eventId: number, body: { reason: string }) =>
  api.post<{ ok: true } & UnfinaliseResponse>(`/admin/events/${pathId(eventId)}/unfinalize`, body)

export const settleEvent = (eventId: number, body: { reason: string }) =>
  api.post<{ ok: true; event: { id: number; ref: string; state: EventState; version: number } }>(
    `/admin/events/${pathId(eventId)}/settle`,
    body,
  )

export const unsettleEvent = (eventId: number, body: { reason: string }) =>
  api.post<{ ok: true; event: { id: number; ref: string; state: EventState; version: number } }>(
    `/admin/events/${pathId(eventId)}/unsettle`,
    body,
  )
