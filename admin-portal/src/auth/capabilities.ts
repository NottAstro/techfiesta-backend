import data from './capabilities.json'
import type { Role } from '../api/types'

export type Capability = keyof typeof data.CAPABILITY_ROLES

const table: Record<string, readonly string[]> = data.CAPABILITY_ROLES

/** Hiding a control is not access control (FR-RBAC-3): the backend enforces every capability. */
export function can(role: Role, capability: Capability): boolean {
  return table[capability]?.includes(role) ?? false
}

export interface NavItem {
  label: string
  to: string
  capability: Capability | null
  /** Roles shown no link despite holding the capability (plan section 12: no account-lookup route yet). */
  blockedRoles?: readonly Role[]
}

export const NAV_ITEMS: readonly NavItem[] = [
  { label: 'Home', to: '/', capability: null },
  { label: 'My activity', to: '/my-activity', capability: 'VIEW_OWN_HISTORY' },
  { label: 'Staff accounts', to: '/accounts', capability: 'MANAGE_VOLUNTEERS' },
  { label: 'External approvals', to: '/approvals', capability: 'APPROVE_EXTERNAL' },
  {
    label: 'Permissions',
    to: '/permissions',
    capability: 'GRANT_PROCTOR',
    blockedRoles: ['SIDEQUEST_MANAGER'],
  },
  { label: 'Audit log', to: '/audit', capability: 'VIEW_FULL_AUDIT' },
  { label: 'Settings', to: '/settings', capability: 'CONFIGURE_PLATFORM' },
]

export function navItemsFor(role: Role): NavItem[] {
  return NAV_ITEMS.filter(
    (item) =>
      (item.capability === null || can(role, item.capability)) && !(item.blockedRoles?.includes(role) ?? false),
  )
}
