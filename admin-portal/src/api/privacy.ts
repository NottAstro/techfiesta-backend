import { api, downloadPost } from './client'
import { buildQuery } from './query'
import type { Page } from './types'

// Slice 4.15b contract: docs/api/CONVENTIONS.md section 9af and backend/apps/privacy. Admin only
// (PURGE_PERSONAL_DATA). A refusal's plan name is `detail_code`; its message is shown as sent.

export type PurgeState = 'EXPORTED' | 'COOLING_OFF' | 'PURGING' | 'HALTED' | 'COMPLETED' | 'CANCELLED' | 'CLOSED_INCOMPLETE'
export type StatementKind = 'SD92_NO_INSTITUTIONAL_HOLD' | 'INSTITUTIONAL_PURGE_APPROVAL'
export type AttestationKind = StatementKind | 'REVOCATION'

export interface PersonRef {
  name: string
  id: number
}

export interface PurgeRun {
  ref: string
  state: PurgeState
  reason: string
  created_at: string
  created_by: PersonRef
  export_rows: number
  export_expires_at: string
  export_available: boolean
  started_by: PersonRef | null
  purge_not_before: string | null
  purged_count: number
  batch_no: number
  halt_cause: string
  halt_code: string
  skipped: { remaining?: number; unpurged?: number; blockers?: Blocker[] }
  ended_at: string | null
}

export interface Blocker {
  kind: string
  count: number
  participants: string[]
}

export interface Gate {
  id: string
  code: string
  ok: boolean
  message: string
}

export interface PurgePreview {
  ok: true
  enabled: boolean
  gates: Gate[]
  population: number
  records: Record<string, number>
  files: Record<string, { files: number; missing: number; bytes?: number }>
  held: Held[]
  blockers: Blocker[]
  due_on: string | null
}

export interface Held {
  item: string
  columns: string[]
  count: number
}

export interface Attestation {
  kind: AttestationKind
  by: PersonRef
  reason: string
  approval_reference: string
  run_ref: string
  revokes: StatementKind | ''
  created_at: string
}

const base = '/admin/privacy'
const at = (ref: string) => `${base}/purge-runs/${encodeURIComponent(ref)}`

export const getAttestations = () => api.get<{ ok: true; attestations: Attestation[]; purge_enabled: boolean; held: Held[] }>(`${base}/attestations`)
export interface NewStatement {
  kind: AttestationKind
  reason: string
  approval_reference?: string
  revokes?: StatementKind
  run_ref?: string
}
export const recordAttestation = (statement: NewStatement) => api.post<{ ok: true }>(`${base}/attestations`, statement)
export const previewPurge = () => api.post<PurgePreview>(`${base}/purge/preview`, {})
export const listRuns = (page = 1) => api.get<Page<PurgeRun>>(`${base}/purge-runs${buildQuery([['page', page]])}`)
export const createRun = (reason: string, key: string) => api.post<{ ok: true; run: PurgeRun }>(`${base}/purge-runs`, { reason }, { 'Idempotency-Key': key })
export const downloadExport = (ref: string) => downloadPost(`${at(ref)}/export`, {})
export const startPurge = (ref: string, confirmation: string, expected: number, password: string) =>
  api.post<{ ok: true; run: PurgeRun }>(`${at(ref)}/start`, { confirmation, expected_participants: expected, password })
export const changeRun = (ref: string, action: 'halt' | 'cancel' | 'close', reason: string) =>
  api.post<{ ok: true; run: PurgeRun }>(`${at(ref)}/${action}`, { reason })
export const resumeRun = (ref: string, reason: string, password: string) =>
  api.post<{ ok: true; run: PurgeRun }>(`${at(ref)}/resume`, { reason, password })
