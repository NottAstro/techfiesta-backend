import { api } from './client'
import { buildQuery, pathId } from './query'
import type { GrantScope, Page } from './types'

// SUBJECT TO CP-Z: the grant contract (Task 11, committee decisions C-1..C-8, OD-33/OD-34) awaits owner
// ratification. Source: backend/apps/access/serializers.py (grant_payload) and docs/api/CONVENTIONS.md 9a.

export type GrantablePermission = 'PROCTOR' | 'SIDEQUEST_MANAGE' | 'SIDEQUEST_REVIEW'
export type GrantStatus = 'ACTIVE' | 'EXPIRED' | 'REVOKED'

export interface Grant {
  id: number
  account_id: number
  permission: GrantablePermission
  /** Slice 4.3 (plan 6.4): null, or an event scope. A lab-session scope (4.8a) names the session. */
  scope: GrantScope | null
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
  /** ED-C17 (SD-123): required; recorded in the audit log. */
  reason: string
  expires_at?: string
  /** Plan 6.4: omit for the whole platform (Admin only); an Event Coordinator must always send one. */
  scope?: { type: 'EVENT'; event_id: number } | { type: 'LAB_SESSION'; session_ref: string }
}

export const grantPermission = (body: GrantBody) =>
  api.post<{ ok: true; grant: Grant }>('/admin/permissions/grant', {
    ...body,
    account_id: pathId(body.account_id),
    ...(body.scope
      ? { scope: body.scope.type === 'EVENT' ? { type: 'EVENT', event_id: pathId(body.scope.event_id) } : { type: 'LAB_SESSION', session_ref: body.scope.session_ref } }
      : {}),
  })

export const revokePermission = (grantId: number, reason: string) =>
  api.post<{ ok: true; grant: Grant }>('/admin/permissions/revoke', {
    grant_id: pathId(grantId),
    reason,
  })
