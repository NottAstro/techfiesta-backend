import { api } from './client'
import { buildQuery } from './query'
import type { Page } from './types'

// Slice 4.13a Admin routes: docs/phase-4/4.13-ACCOMMODATION-CP0-PLAN.md section 8 (capability MANAGE_ACCOMMODATION).
// Applications are addressed by their public AC- ref, gender options by their immutable code.
// Where the plan is silent the shapes below are assumptions, listed in the slice report.

export const APPLICATION_STATES = ['SUBMITTED', 'PENDING_PAYMENT', 'PAID', 'CONFIRMED', 'REJECTED', 'EXPIRED', 'COMPLETED'] as const
export type ApplicationState = (typeof APPLICATION_STATES)[number]

export type OpenBlocker = 'NO_GENDER_OPTIONS' | 'CHARGE_UNSET' | 'NIGHTS_UNSET'

export interface AccommodationSettings {
  open: boolean
  charge_per_person_paise: number | null
  first_night: string | null
  last_night: string | null
  opens_at: string | null
  closes_at: string | null
  capacity: number | null
  nmims_eligible: boolean
  instructions: string
  review_required: boolean
  version: number
  places_held: number
  active_gender_options: number
  open_blockers: OpenBlocker[]
}

/** The keys a settings PATCH may carry (besides `version` and `reason`). */
export type SettingsChanges = Partial<
  Pick<
    AccommodationSettings,
    | 'open'
    | 'charge_per_person_paise'
    | 'first_night'
    | 'last_night'
    | 'opens_at'
    | 'closes_at'
    | 'capacity'
    | 'nmims_eligible'
    | 'instructions'
    | 'review_required'
  >
>

export interface GenderOption {
  code: string
  label: string
  display_order: number
  active: boolean
  version: number
}

export interface PersonRef {
  id: number
  full_name: string
  unique_user_id: string | null
}

export interface ApplicationRow {
  ref: string
  state: ApplicationState
  applicant: PersonRef
  occupant_count: number
  total_paise: number
  arrival_date: string
  departure_date: string
  created_at: string
  paid_at: string | null
  confirmed_at: string | null
  hold_expires_at: string | null
}

export interface CapacitySummary {
  capacity: number | null
  booked: number
  held: number
  free: number | null
}

export interface ApplicationPage extends Page<ApplicationRow> {
  /** Assumed: the list may carry the capacity summary; the page falls back to the settings route. */
  capacity?: CapacitySummary
}

export interface ApplicationPerson {
  account_id: number
  full_name: string
  unique_user_id: string | null
  sap_id: string | null
  participant_type: string
  college: string | null
  mobile: string | null
  email: string | null
  is_applicant: boolean
  identity_kind: string
  recorded_gender_source: string | null
  id_document?: { available: boolean }
}

export interface ApplicationPayment {
  ref: string
  state: string
  amount_paise: number
  terminal_reason: string | null
  applied_outcome: string | null
  created_at: string
}

export interface ApplicationDetail extends ApplicationRow {
  gender: { code: string; label: string }
  people: ApplicationPerson[]
  charge_per_person_paise: number
  nights: number
  covered: { first_night: string; last_night: string; nights?: number }
  settings_version: number
  consent: { notice_version: number; consented_at: string }
  payments: ApplicationPayment[]
  confirmed_by: string | null
  rejection: { reason: string; by: string; at: string } | null
  review_required: boolean
  /** Assumed optional: the plan's detail names no expiry or completion time. */
  expired_at?: string | null
  completed_at?: string | null
}

const BASE = '/admin/accommodation'
const seg = (text: string) => encodeURIComponent(text)

export const getAccommodationSettings = async (): Promise<AccommodationSettings> =>
  (await api.get<{ ok: true; settings: AccommodationSettings }>(`${BASE}/settings`)).settings

export const patchAccommodationSettings = async (body: { version: number; reason: string } & SettingsChanges): Promise<AccommodationSettings> =>
  (await api.patch<{ ok: true; settings: AccommodationSettings }>(`${BASE}/settings`, body)).settings

export const listGenderOptions = async (): Promise<GenderOption[]> =>
  (await api.get<{ ok: true; results: GenderOption[] }>(`${BASE}/gender-options`)).results

export const createGenderOption = async (body: { code: string; label: string; display_order: number }): Promise<GenderOption> =>
  (await api.post<{ ok: true; option: GenderOption }>(`${BASE}/gender-options`, body)).option

export const patchGenderOption = async (code: string, body: { version: number; label?: string; display_order?: number; active?: boolean }): Promise<GenderOption> =>
  (await api.patch<{ ok: true; option: GenderOption }>(`${BASE}/gender-options/${seg(code)}`, body)).option

export interface ApplicationQuery {
  page?: number
  page_size?: number
  q?: string
  state?: string
  payment_state?: string
}

export const listApplications = (q: ApplicationQuery) =>
  api.get<ApplicationPage>(
    `${BASE}/applications${buildQuery([['page', q.page], ['page_size', q.page_size], ['q', q.q], ['state', q.state], ['payment_state', q.payment_state]])}`,
  )

export const getApplication = async (ref: string): Promise<ApplicationDetail> =>
  (await api.get<{ ok: true; application: ApplicationDetail }>(`${BASE}/applications/${seg(ref)}`)).application

export const confirmApplication = (ref: string) => api.post<{ ok: true; replayed?: boolean }>(`${BASE}/applications/${seg(ref)}/confirm`, {})

export const rejectApplication = (ref: string, reason: string) =>
  api.post<{ ok: true; replayed?: boolean }>(`${BASE}/applications/${seg(ref)}/reject`, { reason })
