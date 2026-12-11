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
}

export const NAV_ITEMS: readonly NavItem[] = [
  { label: 'Home', to: '/', capability: null },
  { label: 'My activity', to: '/my-activity', capability: 'VIEW_OWN_HISTORY' },
  { label: 'Events', to: '/events', capability: 'VIEW_EVENTS' },
  { label: 'Content', to: '/content', capability: 'MANAGE_CONTENT' },
  { label: 'Staff accounts', to: '/accounts', capability: 'MANAGE_VOLUNTEERS' },
  { label: 'External approvals', to: '/approvals', capability: 'APPROVE_EXTERNAL' },
  // Slice 4.4b (plan section 12): the Coins screens, for Admin and Coin Manager only.
  { label: 'Coins', to: '/coins', capability: 'VIEW_COIN_LEDGER' },
  { label: 'Coin requests', to: '/coins/requests', capability: 'ADJUST_COINS' },
  // Slice 4.13a (plan section 9): the Accommodation screens, Admin only (MANAGE_ACCOMMODATION).
  { label: 'Accommodation', to: '/accommodation', capability: 'MANAGE_ACCOMMODATION' },
  {
    label: 'Permissions',
    to: '/permissions',
    capability: 'GRANT_PROCTOR',
  },
  { label: 'Audit log', to: '/audit', capability: 'VIEW_FULL_AUDIT' },
  { label: 'Settings', to: '/settings', capability: 'CONFIGURE_PLATFORM' },
]

export function navItemsFor(role: Role): NavItem[] {
  return NAV_ITEMS.filter((item) => item.capability === null || can(role, item.capability))
}
