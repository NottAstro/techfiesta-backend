import type { Figure } from './analytics'
import { api, downloadPost } from './client'
import type { Download } from './client'

// Slice 4.14d (C-1, C-2): the caller's own scoped figures, and an Event Coordinator's export of an assigned event.
// The server chooses the scope from the account; nothing here names a role, module or stall.

export interface AssignedEvent {
  ref: string
  title: string
  state: string
  registered: number
  confirmed: number
  checked_in: number
}
export interface StaffDashboard {
  ok: true
  role: string
  computed_at: string
  figures: Figure[]
  events: AssignedEvent[]
}
export const getStaffDashboard = () => api.get<StaffDashboard>('/admin/staff-dashboard')

/** Prepare, then download with the short-lived token: the server checks the assignment at both steps. */
export async function exportEventRoster(ref: string): Promise<Download> {
  const base = `/admin/event-exports/${encodeURIComponent(ref)}`
  const prepared = await api.post<{ ok: true; export: { token: string } }>(base, {})
  return downloadPost(`${base}/download`, { token: prepared.export.token })
}
