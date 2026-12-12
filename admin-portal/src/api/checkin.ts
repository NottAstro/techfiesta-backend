import { api } from './client'
import { buildQuery, pathId } from './query'

// Slice 4.6e contract: backend/apps/attendance (views.py, service.py) and docs/api/CONVENTIONS.md "Check-in".
// A scan that reaches a registration answers 200 with an `outcome`; transport, scope and event-state failures
// are HTTP errors (the usual envelope). The QR payload is only ever a request value: it is never kept.

export const KEY_REASONS = ['CAMERA_UNAVAILABLE', 'QR_UNREADABLE', 'NO_QR_PRESENTED'] as const
export type KeyReason = (typeof KEY_REASONS)[number]
export const METHODS = ['QR', 'KEY', 'MANUAL'] as const
export type Method = (typeof METHODS)[number]
export type Outcome = 'CHECKED_IN' | 'ALREADY_CHECKED_IN' | 'REFUSED'

export interface CheckinEvent {
  event_id: number
  ref: string
  title: string
  state: string
}

export interface Card {
  name: string
  unique_user_id: string | null
  event: { ref: string; title: string }
  registration: { ref: string; state: string }
  account_flag: string | null
  team: { name: string; members: { name: string; unique_user_id: string | null }[] } | null
  attendance: { record: string; attended_at: string; method: Method; staff_name: string } | null
}

export interface ScanResult {
  ok: true
  /** null for a lookup that found a card (nothing was recorded). */
  outcome: Outcome | null
  reason: string | null
  card: Card | null
  method?: Method
  record?: string
  attended_at?: string
}

export interface AttendanceCounts {
  registered: number
  paid: number
  confirmed: number
  checked_in: number
  checked_in_by_method: Record<Method, number>
}

export interface AttendanceRow {
  ref: string
  participant_name: string
  unique_user_id: string | null
  method: Method
  key_reason: KeyReason | null
  attended_at: string
  staff_name: string
}

export interface AttendancePage {
  ok: true
  count: number
  next: string | null
  previous: string | null
  results: AttendanceRow[]
  counts: AttendanceCounts
  event: CheckinEvent
}

export const listCheckinEvents = () => api.get<{ ok: true; results: CheckinEvent[] }>('/staff/checkin/events')

export const lookup = (eventId: number, key: string) =>
  api.post<ScanResult>('/staff/checkin/lookup', { event_id: pathId(eventId), key })

export const scanPayload = (eventId: number, payload: string, deviceLabel?: string) =>
  api.post<ScanResult>('/staff/checkin/scan', { event_id: pathId(eventId), payload, ...(deviceLabel ? { device_label: deviceLabel } : {}) })

export const keyCheckin = (eventId: number, registration: string, keyReason: KeyReason, deviceLabel?: string) =>
  api.post<ScanResult>('/staff/checkin/scan', {
    event_id: pathId(eventId),
    registration,
    key_reason: keyReason,
    ...(deviceLabel ? { device_label: deviceLabel } : {}),
  })

export const manualCheckin = (eventId: number, registration: string, reason: string, attendedAt?: string) =>
  api.post<ScanResult>('/staff/checkin/manual', {
    event_id: pathId(eventId),
    registration,
    reason,
    ...(attendedAt ? { attended_at: attendedAt } : {}),
  })

export const getAttendance = (eventId: number, method?: Method, page?: number) =>
  api.get<AttendancePage>(`/admin/events/${pathId(eventId)}/attendance${buildQuery([['method', method], ['page', page]])}`)
