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
  capability: Capability | readonly Capability[] | null
}

export const NAV_ITEMS: readonly NavItem[] = [
  { label: 'Home', to: '/', capability: null },
  { label: 'My activity', to: '/my-activity', capability: 'VIEW_OWN_HISTORY' },
  { label: 'Events', to: '/events', capability: 'VIEW_EVENTS' },
  // Slice 4.6e (plan section 11): the check-in desk, for Admin, Coordinator and Volunteer (ED-35: a Volunteer's
  // only work screen). The Attendance tab is an Events sub-page.
  { label: 'Check-in', to: '/checkin', capability: 'CHECK_IN_PARTICIPANTS' },
  // Slice 4.8a / 4.8e: the SideQuest area, for lab operators and Mystery Quest authors (Coin Manager sees
  // Mystery Quest authoring only on /sidequest).
  { label: 'SideQuest', to: '/sidequest', capability: ['OPERATE_LAB', 'AUTHOR_MYSTERY_QUEST'] },
  { label: 'Content', to: '/content', capability: 'MANAGE_CONTENT' },
  // Slice 4.7b1 (plan section 14): the Admin's announcements (MANAGE_ANNOUNCEMENTS, Admin only).
  { label: 'Announcements', to: '/announcements', capability: 'MANAGE_ANNOUNCEMENTS' },
  { label: 'Staff accounts', to: '/accounts', capability: 'MANAGE_VOLUNTEERS' },
  { label: 'External approvals', to: '/approvals', capability: 'APPROVE_EXTERNAL' },
  // Slice 4.13a (plan section 9, integration with PR #4): ONE section item. /accommodation is its landing page, with
  // sub-navigation to the hostel requests (PR #4), the booking applications, the settings and the gender options.
  { label: 'Accommodation', to: '/accommodation', capability: 'MANAGE_ACCOMMODATION' },
  // Slice 4.4b (plan section 12): the Coins screens, for Admin and Coin Manager only.
  { label: 'Coins', to: '/coins', capability: 'VIEW_COIN_LEDGER' },
  { label: 'Coin requests', to: '/coins/requests', capability: 'ADJUST_COINS' },
  // Slice 4.11b2 (FR-TOP-20, 20a): cohort coin expiry, Admin only.
  { label: 'Coin expiry', to: '/coins/expiry', capability: 'MANAGE_COIN_EXPIRY' },
  // Slice 4.10 (plan section 12): the Admin's prediction markets (MANAGE_PREDICTIONS, Admin only: AT-PRD-13).
  { label: 'Predictions', to: '/predictions', capability: 'MANAGE_PREDICTIONS' },
  // Slice 4.12a / 4.12b2: the stall screen (Vendor, or Volunteer with live assignment), Inventory and Vendors.
  { label: 'Stall', to: '/stall', capability: ['OPERATE_STALL', 'OPERATE_ASSIGNED_STALL'] },
  { label: 'Inventory', to: '/inventory', capability: 'MANAGE_INVENTORY' },
  { label: 'Vendors', to: '/vendors', capability: 'MANAGE_INVENTORY' },
  // Slice 4.12b1: settlement and reconciliation (MANAGE_INVENTORY, as the API); the exports on it need MANAGE_VENDORS.
  { label: 'Settlement', to: '/settlement', capability: 'MANAGE_INVENTORY' },
  // Slice 4.14b1 (plan B.8): reconciliation, the close-out and the exports, Admin only.
  { label: 'Reconciliation', to: '/reconciliation', capability: 'MANAGE_RECONCILIATION' },
  { label: 'Close-out', to: '/closeout', capability: 'MANAGE_RECONCILIATION' },
  { label: 'Exports', to: '/exports', capability: 'EXPORT_FESTIVAL_DATA' },
  // Slice 4.15b: the personal-data export and purge, Admin only.
  { label: 'Data retention', to: '/data-retention', capability: 'PURGE_PERSONAL_DATA' },
  {
    label: 'Permissions',
    to: '/permissions',
    capability: 'GRANT_PROCTOR',
  },
  // Slice 4.14a1 (plan A.8): the Admin's Reports section (VIEW_ANALYTICS, Admin only).
  { label: 'Reports', to: '/reports', capability: 'VIEW_ANALYTICS' },
  { label: 'Audit log', to: '/audit', capability: 'VIEW_FULL_AUDIT' },
  { label: 'Settings', to: '/settings', capability: 'CONFIGURE_PLATFORM' },
]

export function navItemsFor(role: Role): NavItem[] {
  return NAV_ITEMS.filter((item) => {
    if (item.capability === null) return true
    return Array.isArray(item.capability)
      ? item.capability.some((cap) => can(role, cap))
      : can(role, item.capability as Capability)
  })
}
