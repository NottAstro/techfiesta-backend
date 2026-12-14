import { api } from './client'
import type { RegistrationState } from './registrations'

// Slice 4.6d2 (plan 4.6d section 8; ED-08, ED-09): Admin team roster interventions.
// Participant identity is limited to name and Unique User ID only (ED-08, NFR-PRIV-1).

export const TEAM_REF = /^TM-[0-9A-HJKMNP-TV-Z]{8}$/
export const MEMBER_REF = /^IV-[0-9A-HJKMNP-TV-Z]{8}$/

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
  state: RegistrationState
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
