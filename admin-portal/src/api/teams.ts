import { api } from './client'
import { buildQuery, pathId } from './query'
import type { RegistrationEventSummary, RegistrationState } from './registrations'
import type { Page } from './types'

// Slice 4.6c2 & 4.6d2 (plan 4.6c §21, 4.6d §8; ED-08, ED-09): Staff team rosters, at-risk report,
// Admin review flags, and Admin team roster interventions.
// Participant identity is limited to name and Unique User ID only (ED-08, NFR-PRIV-1).

export const TEAM_REF = /^TM-[0-9A-HJKMNP-TV-Z]{8}$/
export const MEMBER_REF = /^IV-[0-9A-HJKMNP-TV-Z]{8}$/
export const REVIEW_FLAG_REF = /^RF-[0-9A-HJKMNP-TV-Z]{8}$/

export const TEAM_STATES = ['AWAITING_PAYMENT', 'PENDING_CONFIRMATION', 'CONFIRMED', 'ENDED'] as const
export type TeamState = (typeof TEAM_STATES)[number]

export const HELD_REASONS = [
  'OUTSTANDING_INVITATIONS',
  'TEAM_SIZE',
  'ACCOUNT_NOT_ACTIVE',
  'INELIGIBLE',
  'ROSTER_LOCKED',
  'LOCK_SET_STALE',
  'EVENT_CLOSED',
] as const
export type HeldReason = (typeof HELD_REASONS)[number]

export type ReviewFlagState = 'OPEN' | 'RESOLVED'

export interface AtRiskMember {
  member_id: string
  name: string | null
  unique_user_id: string | null
  account_state?: string
  messages?: string[]
}

export interface AtRiskReason {
  code: string
  count?: number
  current?: number
  min?: number
  shortfall?: number
  members?: AtRiskMember[]
  message: string
}

export interface AtRiskTeam {
  team_id: string
  name: string
  state: TeamState | RegistrationState
  held_reason: string | null
  ready_to_confirm: boolean
  size: { accepted: number; current: number; min: number; max: number }
  reasons: AtRiskReason[]
}

export interface AtRiskResponse {
  ok: true
  event: RegistrationEventSummary
  roster_lock_at: string | null
  roster_locked: boolean
  count: number
  results: AtRiskTeam[]
}

export interface ReviewFlag {
  flag_id: string
  state: ReviewFlagState
  event: { id: number; ref: string; slug: string; title: string }
  registration_id: string
  registration_state: RegistrationState
  participant: { name: string | null; unique_user_id: string | null }
  changed_fields: string[]
  reasons: Array<{ constraint: string; field: string; message: string }>
  created_at: string
  resolved_at: string | null
  resolved_by: { name: string } | null
  resolution_reason: string | null
}

export type TeamMemberRole = 'LEADER' | 'MEMBER'
export type InvitationState = 'INVITED' | 'ACCEPTED' | 'DECLINED' | 'REMOVED' | 'EXPIRED'

export interface AdminTeamMember {
  member_id: string
  role: TeamMemberRole
  name: string | null
  unique_user_id: string | null
  is_leader?: boolean
  account_state: string
  invitation_state: InvitationState
  registration_id?: string | null
  registration_state?: RegistrationState | null
}

export interface AdminTeam {
  team_id: string
  name: string
  event?: { id: number; ref: string; slug: string; title: string }
  order_id?: string
  state: TeamState | RegistrationState
  held_reason?: string | null
  roster_lock_at?: string | null
  roster_locked?: boolean
  roster_locked_at?: string | null
  leader_changed_at?: string | null
  leader_member_id?: string | null
  size?: {
    current: number
    min: number
    max: number
    slots_open: number
  }
  members: AdminTeamMember[]
}

export interface TeamInterventionOutcome {
  ok: true
  replayed: boolean
  team: AdminTeam
  reversal?: { reversal_id: string; amount: number; recovered: number; shortfall: number } | null
  place_returned?: boolean
}

function assertRef(pattern: RegExp, ref: string, label: string): string {
  if (!pattern.test(ref)) throw new Error(`Invalid ${label} reference`)
  return ref
}

/** Remove a member or open invitation from a team (MANAGE_TEAM_ROSTERS; Admin only). */
export async function removeTeamMember(
  teamRef: string,
  memberRef: string,
  body: { reason: string },
): Promise<TeamInterventionOutcome> {
  const safeTeam = assertRef(TEAM_REF, teamRef, 'team')
  const safeMember = assertRef(MEMBER_REF, memberRef, 'member')
  return api.post<TeamInterventionOutcome>(`/admin/teams/${safeTeam}/members/${safeMember}/remove`, body)
}

/** Transfer team leadership to an accepted member (MANAGE_TEAM_ROSTERS; Admin only). */
export async function transferTeamLeader(
  teamRef: string,
  body: { member_id: string; reason: string },
): Promise<TeamInterventionOutcome> {
  const safeTeam = assertRef(TEAM_REF, teamRef, 'team')
  assertRef(MEMBER_REF, body.member_id, 'member')
  return api.post<TeamInterventionOutcome>(`/admin/teams/${safeTeam}/leader`, body)
}

/** Cancel an entire team and return its place (CANCEL_REGISTRATIONS; Admin only). */
export async function cancelTeam(
  teamRef: string,
  body: { reason: string },
): Promise<TeamInterventionOutcome> {
  const safeTeam = assertRef(TEAM_REF, teamRef, 'team')
  return api.post<TeamInterventionOutcome>(`/admin/teams/${safeTeam}/cancel`, body)
}

/** Paged team roster for an event (VIEW_TEAM_ROSTERS; Admin and assigned Coordinators). */
export function listEventTeams(
  eventId: number,
  params: { state?: string; held_reason?: string; page?: number; page_size?: number } = {},
) {
  const qs = buildQuery([
    ['state', params.state],
    ['held_reason', params.held_reason],
    ['page', params.page],
    ['page_size', params.page_size],
  ])
  return api.get<Page<AdminTeam> & { event: RegistrationEventSummary }>(`/admin/events/${pathId(eventId)}/teams${qs}`)
}

/** Full minimal-identity detail for one team (VIEW_TEAM_ROSTERS). */
export async function getAdminTeam(teamRef: string): Promise<AdminTeam> {
  const safeTeam = assertRef(TEAM_REF, teamRef, 'team')
  const r = await api.get<{ ok: true; team: AdminTeam }>(`/admin/teams/${safeTeam}`)
  return r.team
}

/** Pre-lock pending teams with all live readiness blockers (FR-TEAM-45; VIEW_TEAM_ROSTERS). */
export function getEventTeamsAtRisk(eventId: number) {
  return api.get<AtRiskResponse>(`/admin/events/${pathId(eventId)}/teams/at-risk`)
}

/** Admin eligibility review flags queue (FR-TEAM-51; MANAGE_TEAM_ROSTERS). */
export function listReviewFlags(params: { state?: ReviewFlagState | ''; page?: number; page_size?: number } = {}) {
  const qs = buildQuery([
    ['state', params.state],
    ['page', params.page],
    ['page_size', params.page_size],
  ])
  return api.get<Page<ReviewFlag>>(`/admin/registrations/review-flags${qs}`)
}

/** Resolve an eligibility review flag with a required reason (FR-TEAM-51; Admin only). */
export function resolveReviewFlag(flagRef: string, body: { reason: string }) {
  const safeFlag = assertRef(REVIEW_FLAG_REF, flagRef, 'review flag')
  return api.post<{ ok: true; replayed: boolean; flag: ReviewFlag }>(
    `/admin/registrations/review-flags/${safeFlag}/resolve`,
    body,
  )
}
