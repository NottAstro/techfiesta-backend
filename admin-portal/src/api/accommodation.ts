import { api } from './client'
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
