import type { AccountSummary, Mechanism, StaffRole } from '../api/accounts'
import type { Role } from '../api/types'

// SUBJECT TO CP-Z (Task 10, SD-70..SD-87). A UI convenience only: the backend is authoritative and its 403 is
// shown when it disagrees. Mirrors docs/api/CONVENTIONS.md section 8.

export type AccountAction = 'suspend' | 'reinstate' | 'role' | 'credential' | 'force-reset' | 'reissue-link' | 'restore'

export const STAFF_ROLES: readonly StaffRole[] = [
  'ADMIN',
  'COIN_MANAGER',
  'SIDEQUEST_MANAGER',
  'EVENT_COORDINATOR',
  'VOLUNTEER',
  'VENDOR',
]

const isStaff = (a: AccountSummary) => a.participant_type === 'STAFF'

/** Whether the actor may manage this row at all: an Admin any account, nobody else (ED-C16, SD-122). */
export function canManage(actor: Role, _target: AccountSummary): boolean {
  return actor === 'ADMIN'
}

export function actionsFor(actor: Role, target: AccountSummary): AccountAction[] {
  if (!canManage(actor, target)) return []
  const out: AccountAction[] = []
  if (target.state === 'ACTIVE' && !target.is_self) out.push('suspend')
  if (target.state === 'SUSPENDED') out.push('reinstate')
  // SD-97/SD-104: the actor's own row offers no suspend and no role change (the backend refuses them too).
  if (actor === 'ADMIN' && isStaff(target) && !target.is_self) out.push('role')
  // credential-setup needs an ACTIVE staff account. One action: a pending-setup account is offered its setup
  // link again (SD-82), anything else the general credential dialog.
  const pending = target.security_state === 'PENDING_PASSWORD_SETUP'
  if (isStaff(target) && target.state === 'ACTIVE') out.push(pending ? 'reissue-link' : 'credential')
  // force-reset: refused for a pending-setup account (SD-82), so it is not offered there.
  if (actor === 'ADMIN' && isStaff(target) && !pending && (target.state === 'ACTIVE' || target.state === 'SUSPENDED')) {
    out.push('force-reset')
  }
  // ED-C4: an ACTIVE participant account only; staff recovery is out of scope.
  if (actor === 'ADMIN' && !isStaff(target) && target.state === 'ACTIVE' && !target.is_self) out.push('restore')
  return out
}

/** Own row: a setup link only, never a temporary password (SD-97/SD-104). */
export function mechanismsFor(actor: Role, self = false): Mechanism[] {
  return actor === 'ADMIN' && !self ? ['SETUP_LINK', 'TEMPORARY_PASSWORD'] : ['SETUP_LINK']
}

export function creatableRoles(actor: Role): StaffRole[] {
  return actor === 'ADMIN' ? [...STAFF_ROLES] : [] // ED-C16 (SD-122): only an Admin creates accounts
}
