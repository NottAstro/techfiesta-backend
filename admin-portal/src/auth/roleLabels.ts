import type { Role } from '../api/types'

export const ROLE_LABELS: Record<Role, string> = {
  ADMIN: 'Admin',
  COIN_MANAGER: 'Coin Manager',
  SIDEQUEST_MANAGER: 'SideQuest Manager',
  EVENT_COORDINATOR: 'Event Coordinator',
  VOLUNTEER: 'Volunteer',
  VENDOR: 'Vendor',
  PARTICIPANT: 'Participant',
}

export const STATE_LABELS: Record<string, string> = {
  ACTIVE: 'Active',
  SUSPENDED: 'Suspended',
  PENDING_OTP: 'Pending OTP',
  PENDING_APPROVAL: 'Pending approval',
  REJECTED: 'Rejected',
}

export const SECURITY_LABELS: Record<string, string> = {
  NONE: 'Normal',
  PENDING_PASSWORD_SETUP: 'Setup pending',
  MUST_CHANGE_PASSWORD: 'Must change password',
  FORCE_PASSWORD_RESET: 'Password reset required',
}

/** A timestamp in Asia/Kolkata, the zone the backend reports in. Falls back to the raw text. */
export function formatInstant(iso: string): string {
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' }) + ' IST'
}
