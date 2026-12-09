import { api } from './client'
import { buildQuery, pathId } from './query'
import type { Page } from './types'

// SUBJECT TO CP-Z: the grant contract (Task 11, committee decisions C-1..C-8, OD-33/OD-34) awaits owner
// ratification. Source: backend/apps/access/serializers.py (grant_payload) and docs/api/CONVENTIONS.md 9a.

export type GrantablePermission = 'PROCTOR' | 'SIDEQUEST_MANAGE' | 'SIDEQUEST_REVIEW'
export type GrantStatus = 'ACTIVE' | 'EXPIRED' | 'REVOKED'

export interface Grant {
  id: number
  account_id: number
  permission: GrantablePermission
  /** Always null until Phase 4.3 / 4.8 (FR-RBAC-3c, Partial). */
  scope: null
  granted_by: number | null
  granted_at: string | null
  expires_at: string | null
  revoked_by: number | null
  revoked_at: string | null
  status: GrantStatus
}

export const listGrants = (accountId: number, page: number, pageSize: number) =>
  api.get<Page<Grant>>(
    `/admin/accounts/${pathId(accountId)}/grants${buildQuery([
      ['page', page],
      ['page_size', pageSize],
    ])}`,
  )

export interface GrantBody {
  account_id: number
  permission: GrantablePermission
  expires_at?: string
}

export const grantPermission = (body: GrantBody) =>
  api.post<{ ok: true; grant: Grant }>('/admin/permissions/grant', { ...body, account_id: pathId(body.account_id) })

export const revokePermission = (grantId: number, reason?: string) =>
  api.post<{ ok: true; grant: Grant }>('/admin/permissions/revoke', {
    grant_id: pathId(grantId),
    ...(reason ? { reason } : {}),
  })
