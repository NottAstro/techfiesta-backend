import { api } from './client'
import { buildQuery } from './query'

export const MYSTERY_KINDS = [
  'SPONSOR_BOOTH',
  'CLUE',
  'PHOTO',
  'SESSION_ATTENDANCE',
  'PHYSICAL',
  'MANUAL',
  'FILE_RESULT',
] as const
export type MysteryActivityKind = (typeof MYSTERY_KINDS)[number]

export const MYSTERY_STATES = ['DRAFT', 'PENDING_APPROVAL', 'APPROVED', 'ACTIVE', 'RETIRED'] as const
export type MysteryConfigState = (typeof MYSTERY_STATES)[number]

export interface MysteryLevel {
  id: number
  activity_id: number
  event_ref: string
  code: string
  label: string
  sort: number
  reward_coins: number
  daily_limit: number | null
  active: boolean
  version: number
}

export interface MysteryConfig {
  ref: string
  activity_id: number
  event_ref: string
  festival_day: number
  title: string
  description: string
  level: {
    id: number
    code: string
    label: string
    reward_coins: number
  }
  opens_local: string
  closes_local: string
  attempt_limit: number | null
  eligibility_rules: Record<string, unknown>
  completion_rules: Record<string, unknown>
  evidence_required: boolean
  evidence_constraints: Record<string, unknown>
  activity_kind: MysteryActivityKind
  verification_method: 'IN_SYSTEM' | 'STAFF_VERIFIED' | 'FILE_IMPORT'
  has_expected_answer: boolean
  target_event_id: number | null
  target_event_ref: string | null
  coin_reward: number
  version: number
  state: MysteryConfigState
  created_by_id: number
  created_by_uid?: string
  created_at: string | null
  submitted_at: string | null
  approved_by_id: number | null
  approved_at: string | null
  rejected_at: string | null
  rejection_reason: string
  activated_at: string | null
  retired_at: string | null
}

const ADMIN = '/admin/sidequest/mystery'
const STAFF = '/staff/sidequest/mystery'

export const listMysteryLevels = () => api.get<{ ok: true; levels: MysteryLevel[] }>(`${ADMIN}/levels`).then((d) => d.levels)

export const createMysteryLevel = (body: {
  event_id?: number | null
  code: string
  label: string
  sort?: number
  reward_coins?: number
  daily_limit?: number | null
}) => api.post<{ ok: true; level: MysteryLevel }>(`${ADMIN}/levels`, body).then((d) => d.level)

export const listMysteryConfigs = (filters: { day?: number; state?: MysteryConfigState } = {}) =>
  api
    .get<{ ok: true; configs: MysteryConfig[] }>(
      `${ADMIN}${buildQuery([
        ['day', filters.day],
        ['state', filters.state],
      ])}`,
    )
    .then((d) => d.configs)

export const createMysteryConfig = (body: {
  festival_day: number
  title: string
  description: string
  level_id: number
  opens_local: string
  closes_local: string
  attempt_limit?: number | null
  activity_kind: MysteryActivityKind
  expected_answer?: string
  target_event_id?: number | null
  coin_reward?: number
  evidence_required?: boolean
}) => api.post<{ ok: true; config: MysteryConfig }>(ADMIN, body).then((d) => d.config)

export const submitMysteryConfig = (ref: string, version?: number) =>
  api.post<{ ok: true; config: MysteryConfig }>(`${ADMIN}/${ref}/submit`, version ? { version } : {}).then((d) => d.config)

export const approveMysteryConfig = (ref: string, body: { version?: number; activate?: boolean } = {}) =>
  api.post<{ ok: true; config: MysteryConfig }>(`${ADMIN}/${ref}/approve`, body).then((d) => d.config)

export const rejectMysteryConfig = (ref: string, body: { reason: string; version?: number }) =>
  api.post<{ ok: true; config: MysteryConfig }>(`${ADMIN}/${ref}/reject`, body).then((d) => d.config)

export const activateMysteryConfig = (ref: string, version?: number) =>
  api.post<{ ok: true; config: MysteryConfig }>(`${ADMIN}/${ref}/activate`, version ? { version } : {}).then((d) => d.config)

export const retireMysteryConfig = (ref: string, version?: number) =>
  api.post<{ ok: true; config: MysteryConfig }>(`${ADMIN}/${ref}/retire`, version ? { version } : {}).then((d) => d.config)

export const verifyMysteryCompletion = (body: {
  identifier_type: 'qr' | 'sap_id' | 'unique_user_id'
  identifier: string
  reason: string
  quest_ref?: string
  approve?: boolean
}) =>
  api.post<{
    ok: true
    attempt: {
      ref: string
      state: string
      version: number
      activity_kind: string
      reward_entry_ref: string | null
      first_completion_entry_ref: string | null
    }
    approved: boolean
  }>(`${STAFF}/verify`, body)

export const importMysteryResults = (ref: string, file: File, idempotencyKey: string) => {
  const form = new FormData()
  form.append('file', file)
  return api.post<{ ok: true; result_file_ref: string; session_ref: string; replayed: boolean; counts: Record<string, number>; row_count: number }>(
    `${STAFF}/${ref}/import`,
    form,
    { 'Idempotency-Key': idempotencyKey },
  )
}
