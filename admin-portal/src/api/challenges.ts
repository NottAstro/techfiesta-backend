import { api, download } from './client'
import type { Page } from './types'

// Slice 4.9a contract: docs/api/CONVENTIONS.md and backend/apps/challenges. A pool and a challenge are
// addressed by their public `CP-` and `CD-` references. Every write sends the pool version last read, so an
// approval never covers terms the Admin has not seen.

export type PoolState = 'DRAFT' | 'PENDING_APPROVAL' | 'APPROVED' | 'ACTIVE' | 'RETIRED'
export const METHODS = ['AUTOMATIC', 'STAFF_VERIFIED', 'EVIDENCE_REVIEWED'] as const
export type VerificationMethod = (typeof METHODS)[number]

export interface PoolSummary {
  ref: string
  name: string
  festival_day: number
  state: PoolState
  version: number
  rejection_reason: string
}

export interface Challenge {
  ref: string
  name: string
  description: string
  failure_conditions: string
  eligibility_rules: Record<string, unknown>
  acceptance_offset_minutes: number
  completion_offset_minutes: number
  required_event_id: number | null
  /** Every participant-facing term as [label, text], from the server. */
  described?: [string, string][]
  requires_registration: boolean
  requires_payment: boolean
  requires_evidence: boolean
  verification_method: VerificationMethod
  is_free: boolean | null
  acceptance_fee: number | null
  reward_coins: number
  active: boolean
}

export interface Pool extends PoolSummary {
  definitions: Challenge[]
  /** What stops approval, keyed `definitions.<ref>`, `definitions` or `festival_day`. */
  problems: Record<string, string>
  last_approved: { version: number; definitions: Challenge[] } | null
  /** What differs from the last approved package, in words. */
  changes: string[]
}

export type ChallengeFields = Partial<Omit<Challenge, 'ref' | 'described'>>

const BASE = '/admin/sidequest/pools'
type One = { ok: true; pool: Pool }
const pool = (d: One) => d.pool

export const listPools = () => api.get<{ ok: true; pools: PoolSummary[] }>(BASE).then((d) => d.pools)
export const getPool = (ref: string) => api.get<One>(`${BASE}/${ref}`).then(pool)
export const createPool = (body: { name: string; festival_day: number }) => api.post<One>(BASE, body).then(pool)
export const addChallenge = (ref: string, version: number, fields: ChallengeFields) =>
  api.post<One>(`${BASE}/${ref}/definitions`, { ...fields, version }).then(pool)
export const updateChallenge = (ref: string, challenge: string, version: number, fields: ChallengeFields) =>
  api.patch<One>(`${BASE}/${ref}/definitions/${challenge}`, { ...fields, version }).then(pool)
export const applyFee = (ref: string, version: number, is_free: boolean, acceptance_fee?: number) =>
  api.post<One>(`${BASE}/${ref}/apply-fee`, { version, is_free, acceptance_fee }).then(pool)
export const poolAction = (ref: string, version: number, action: 'submit' | 'approve' | 'activate' | 'retire') =>
  api.post<One>(`${BASE}/${ref}/${action}`, { version }).then(pool)
export const rejectPool = (ref: string, version: number, reason: string) =>
  api.post<One>(`${BASE}/${ref}/reject`, { version, reason }).then(pool)

// Slice 4.9c: the assignment monitor, the review queue, the decision and the evidence view (backend
// apps/challenges/monitor.py and verification.py). Another role's scope reads as not found.

export interface AssignmentSummary {
  ref: string
  participant: string | null
  festival_day: number
  state: string
  name: string
  verification_method: VerificationMethod
  assigned_at: string
  completion_deadline: string
  evidence_ref: string | null
  evidence_submitted_at: string | null
  reward_coins: number
  reward_blocked_reason: string
  sweep_deferred_at: string | null
}

export interface EvidenceFile {
  file_ref: string
  position: number
  type: 'jpg' | 'png'
  size_bytes: number
  removed: boolean
}

export interface Assignment extends AssignmentSummary {
  description: string
  failure_conditions: string
  challenge_ref: string
  definition_version: number
  requires_registration: boolean
  requires_payment: boolean
  requires_evidence: boolean
  unmet: string[]
  accepted_at: string | null
  acceptance_deadline: string
  registration_ref: string | null
  registration_confirmed_at: string | null
  payment_ref: string | null
  payment_confirmed_at: string | null
  completed_at: string | null
  closed_at: string | null
  failure_reason: string
  verified_by: string | null
  verification_reason: string
  reward_entry_ref: string | null
  evidence: EvidenceFile[]
  can_review: boolean
}

export type AssignmentPage = Page<AssignmentSummary> & {
  counts: { states: Record<string, number>; skipped?: Record<string, number> }
}

export interface AssignmentFilters {
  state?: string
  day?: string
  participant?: string
  blocked?: boolean
  deferred?: boolean
  page?: number
}

const ASSIGNMENTS = '/staff/challenges/assignments'

export function listAssignments(filters: AssignmentFilters) {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined && value !== '' && value !== false) query.set(key, String(value))
  }
  const text = query.toString()
  return api.get<AssignmentPage>(text ? `${ASSIGNMENTS}?${text}` : ASSIGNMENTS)
}

type OneAssignment = { ok: true; assignment: Assignment }
export const getAssignment = (ref: string) => api.get<OneAssignment>(`${ASSIGNMENTS}/${ref}`).then((d) => d.assignment)
export const decideAssignment = (ref: string, decision: 'COMPLETE' | 'FAIL', reason: string) =>
  api.post<OneAssignment>(`${ASSIGNMENTS}/${ref}/verify`, { decision, reason }).then((d) => d.assignment)
export const downloadEvidence = (ref: string, fileRef: string) => download(`${ASSIGNMENTS}/${ref}/evidence/${fileRef}`)
