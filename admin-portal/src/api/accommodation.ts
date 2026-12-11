import { api, downloadPost } from './client'
import type { Download } from './client'
import { listAudit } from './audit'
import { buildQuery, pathId } from './query'
import type { Page } from './types'

// Source: backend/apps/accommodation/views.py (staff_payload, StaffSummaryView, StaffDecisionView).

export type StayStatus = 'PENDING' | 'APPROVED' | 'WAITLISTED' | 'REJECTED'

export interface HostelRequest {
  id: number
  gender: 'MALE' | 'FEMALE'
  room_type: 'AC' | 'NON_AC'
  check_in: string
  check_out: string
  nights: number
  arrival: string
  travel_mode: string
  travelling_from: string
  emergency_name: string
  emergency_relation: string
  emergency_phone: string
  food: 'VEG' | 'JAIN'
  medical: string
  accessibility: string
  roommates: string
  status: StayStatus
  decision_note: string
  created_at: string
  updated_at: string
  decided_at: string | null
  decided_by: string | null
  participant: {
    id: number
    unique_user_id: string | null
    name: string
    email: string
    mobile: string
    sap_id: string | null
    participant_type: string
    campus: string
    institution: string
    city: string
    programme: string
    year_of_study: string
  }
}

export interface StaySummary {
  ok: true
  total: number
  by_status: Record<StayStatus, number>
  by_gender: Record<'MALE' | 'FEMALE', number>
  by_room_type: Record<'AC' | 'NON_AC', number>
}

export interface StayFilters {
  status: string
  gender: string
  room_type: string
  q: string
}

export const listStays = (page: number, pageSize: number, f: StayFilters) =>
  api.get<Page<HostelRequest>>(
    `/admin/accommodation/requests${buildQuery([
      ['status', f.status || undefined],
      ['gender', f.gender || undefined],
      ['room_type', f.room_type || undefined],
      ['q', f.q || undefined],
      ['page', page],
      ['page_size', pageSize],
    ])}`,
  )

export const staySummary = () => api.get<StaySummary>('/admin/accommodation/summary')

export const decideStay = (id: number, status: StayStatus, note: string) =>
  api.patch<{ ok: true; request: HostelRequest }>(`/admin/accommodation/requests/${pathId(id)}`, { status, note })

export const STATUS_LABEL: Record<StayStatus, string> = {
  PENDING: 'Waiting for review',
  APPROVED: 'Approved',
  WAITLISTED: 'Waitlisted',
  REJECTED: 'Not approved',
}
export const ROOM_LABEL: Record<string, string> = { AC: 'AC', NON_AC: 'Non-AC' }
export const GENDER_LABEL: Record<string, string> = { MALE: 'Male', FEMALE: 'Female' }
export const FOOD_LABEL: Record<string, string> = { VEG: 'Vegetarian', JAIN: 'Jain' }
export const TRAVEL_LABEL: Record<string, string> = { BUS: 'Bus', TRAIN: 'Train', OWN_VEHICLE: 'Own vehicle', OTHER: 'Other' }
export const ARRIVAL_LABEL: Record<string, string> = {
  MORNING: 'Morning (before 12 PM)',
  AFTERNOON: 'Afternoon (12–5 PM)',
  EVENING: 'Evening (5–9 PM)',
  NIGHT: 'Late night (after 9 PM)',
}

// Slice 4.13b: the warden export. Source: backend/apps/accommodation/export_views.py (POST, Admin only). The file
// is the response; the audit row is committed before it is released. Nothing welfare-related is in it.

export type ExportScope = 'FULL' | 'DELTA'
export interface ExportRequest {
  scope: ExportScope
  /** ISO 8601 with an offset; a DELTA only. */
  since?: string
  reason: string
}

/** The exact POST body: `since` is sent for a DELTA only. */
export const exportBody = (r: ExportRequest) => (r.scope === 'DELTA' ? { scope: r.scope, since: r.since, reason: r.reason } : { scope: r.scope, reason: r.reason })

export const exportForWarden = (r: ExportRequest): Promise<Download> => downloadPost('/admin/accommodation/exports', exportBody(r))

/** The overlap the portal subtracts from the last export's snapshot, so a confirmation that committed just after
 *  that snapshot is not missed (plan WX-9). */
export const DELTA_OVERLAP_MINUTES = 10

export interface RecentExport {
  at: string
  actor: string
  scope: string
  rows: number | null
  snapshotAt: string | null
}

const asNumber = (v: unknown) => (typeof v === 'number' ? v : null)

/** The last exports, from the audit list (no new route): newest first. */
export async function recentExports(limit = 10): Promise<RecentExport[]> {
  const page = await listAudit({ action: 'accommodation.warden_exported' }, 1, limit)
  return page.results.map((row) => {
    const m = (typeof row.metadata === 'object' && row.metadata !== null ? row.metadata : {}) as Record<string, unknown>
    return {
      at: row.created_at,
      actor: row.actor.role === 'ADMIN' ? `Admin ${row.actor.id ?? ''}`.trim() : row.actor.role,
      scope: typeof m.scope === 'string' ? m.scope : '',
      rows: asNumber(m.rows),
      snapshotAt: typeof m.snapshot_at === 'string' ? m.snapshot_at : null,
    }
  })
}

/** The date-time to pre-fill: the last export's snapshot minus the overlap, as a local `YYYY-MM-DDTHH:mm`. */
export function suggestedSince(last: RecentExport | undefined): string {
  if (!last?.snapshotAt) return ''
  const when = new Date(new Date(last.snapshotAt).getTime() - DELTA_OVERLAP_MINUTES * 60_000)
  if (Number.isNaN(when.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${when.getFullYear()}-${pad(when.getMonth() + 1)}-${pad(when.getDate())}T${pad(when.getHours())}:${pad(when.getMinutes())}`
}

/** A local `datetime-local` value as ISO 8601 with the browser's offset (the API requires an offset). */
export function withOffset(local: string): string | null {
  const when = new Date(local)
  if (Number.isNaN(when.getTime())) return null
  return when.toISOString()
}

export const exportFilename = (scope: ExportScope, now = new Date()) => {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `warden-export-${scope.toLowerCase()}-${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}.xlsx`
}
