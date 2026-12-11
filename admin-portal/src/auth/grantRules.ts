import type { AccountSummary } from '../api/accounts'
import type { GrantablePermission } from '../api/grants'
import type { Role } from '../api/types'
import { can } from './capabilities'

// SUBJECT TO CP-Z (committee decisions C-1..C-8, OD-33/34). A UI convenience mirroring
// backend/apps/access/capabilities.py (HOLDER_ROLES, grantable_by, in_authority) and CONVENTIONS 9a. The
// backend is authoritative and its 403 / 400 is shown when it disagrees.

export const PERMISSION_LABELS: Record<GrantablePermission, string> = {
  PROCTOR: 'Proctor',
  SIDEQUEST_MANAGE: 'SideQuest manage',
  SIDEQUEST_REVIEW: 'SideQuest review',
}

export const HOLDER_ROLES: Record<GrantablePermission, readonly Role[]> = {
  PROCTOR: ['SIDEQUEST_MANAGER', 'EVENT_COORDINATOR', 'VOLUNTEER'],
  SIDEQUEST_MANAGE: ['EVENT_COORDINATOR'],
  SIDEQUEST_REVIEW: ['EVENT_COORDINATOR'],
}

/** The permissions the actor may grant and revoke: an Admin every one, nobody else (ED-C17, SD-123). */
export function grantableBy(actor: Role): GrantablePermission[] {
  if (can(actor, 'GRANT_ANY')) return ['PROCTOR', 'SIDEQUEST_MANAGE', 'SIDEQUEST_REVIEW']
  return can(actor, 'GRANT_PROCTOR') ? ['PROCTOR'] : []
}

/** Whether the actor's authority reaches this role: an Admin every account, an Event Coordinator Volunteers. */
export function inAuthority(actor: Role, target: Role): boolean {
  if (actor === 'ADMIN') return true
  if (actor === 'EVENT_COORDINATOR') return target === 'VOLUNTEER'
  if (actor === 'SIDEQUEST_MANAGER') return HOLDER_ROLES.PROCTOR.includes(target)
  return false
}

/** Whether the accounts list offers the permissions view for this row (staff accounts only). */
export function canManageGrants(actor: Role, target: AccountSummary): boolean {
  return target.participant_type === 'STAFF' && inAuthority(actor, target.role) && grantableBy(actor).length > 0
}

/** The permissions to offer in the grant form for this actor and target role. */
export function offeredPermissions(actor: Role, target: Role): GrantablePermission[] {
  return grantableBy(actor).filter((p) => HOLDER_ROLES[p].includes(target))
}
