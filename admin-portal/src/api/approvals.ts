import { api, download } from './client'
import { buildQuery, pathId } from './query'
import type { Page } from './types'

// Owner-accepted contract (Task 8, FR-TEAM-11). Source: backend/apps/accounts/serializers.py
// (external_request_payload, DecisionSerializer) and docs/api/CONVENTIONS.md 9.

export interface ExternalRequest {
  id: number
  name: string
  email: string | null
  phone: string | null
  institution: string | null
  city: string | null
  year: string | null
  program: string | null
  state: string
  submitted_at: string
  /** The download path, or null when no document is stored. Never used as a URL: the SPA builds its own. */
  id_document: string | null
}

export const listExternal = (page: number, pageSize: number) =>
  api.get<Page<ExternalRequest>>(
    `/admin/accounts/external${buildQuery([
      ['page', page],
      ['page_size', pageSize],
    ])}`,
  )

export const fetchIdDocument = (accountId: number) => download(`/admin/accounts/${pathId(accountId)}/id-document`)

export type Decision = 'APPROVE' | 'REJECT'

export const decideExternal = (accountId: number, decision: Decision, reason: string) =>
  api.post<{ ok: true; account: { id: number; state: string; unique_user_id: string | null } }>(
    `/admin/accounts/external/${pathId(accountId)}/decision`,
    { decision, reason },
  )
