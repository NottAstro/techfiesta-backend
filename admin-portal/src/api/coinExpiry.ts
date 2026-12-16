import { api } from './client'
import { buildQuery } from './query'
import type { Page } from './types'

// Slice 4.11b contract (docs/api/CONVENTIONS.md section 9r; backend/apps/ledger/expiry_views.py). Admin only
// (MANAGE_COIN_EXPIRY). Cohorts are stored attributes, never a list of people (ED-C6).

export type CohortType = 'NMIMS' | 'EXTERNAL'
export type RunState = 'RUNNING' | 'DONE' | 'SUPERSEDED'

export interface Cohort {
  id: string
  name: string
  participant_type: CohortType | null
  campus_id: number | null
  created_at: string
}

export interface ExpiryRun {
  id: string
  kind: 'GLOBAL' | 'COHORT'
  state: RunState
  expiry_at: string | null
  cohort_id: string | null
  reason: string
  dry_run_count: number | null
  dry_run_total: number | null
  affected_count: number | null
  total_expired: number | null
  created_at: string
  completed_at: string | null
}

export interface DryRun {
  count: number
  total: number
}

export interface CohortBody {
  name: string
  participant_type?: CohortType
  campus_id?: number
}

const base = '/admin/coins/expiry'
const cohortPath = (ref: string) => `${base}/cohorts/${encodeURIComponent(ref)}`

export const listCohorts = (page: number, pageSize: number) =>
  api.get<Page<Cohort>>(`${base}/cohorts${buildQuery([['page', page], ['page_size', pageSize]])}`)
export const createCohort = (body: CohortBody) => api.post<{ ok: true; cohort: Cohort }>(`${base}/cohorts`, body)
export const dryRunCohort = (ref: string) =>
  api.get<{ ok: true; cohort: Cohort; dry_run: DryRun }>(`${cohortPath(ref)}/dry-run`, { cache: 'no-store' })
export const applyCohort = (ref: string, reason: string, figures: DryRun, idempotencyKey: string) =>
  api.post<{ ok: true; run: ExpiryRun }>(
    `${cohortPath(ref)}/apply`,
    { reason, confirm_count: figures.count, confirm_total: figures.total },
    { 'Idempotency-Key': idempotencyKey },
  )
export const listRuns = (page: number, pageSize: number) =>
  api.get<Page<ExpiryRun>>(`${base}/runs${buildQuery([['page', page], ['page_size', pageSize]])}`)
