import { api } from './client'
import { buildQuery, pathId } from './query'
import type { Page } from './types'

// Source: backend/apps/accommodation/views.py (staff_payload, StaffSummaryView, StaffDecisionView).

export type StayStatus = 'PENDING' | 'APPROVED' | 'WAITLISTED' | 'REJECTED'

export interface HostelRequest {
  id: number
  room_type: 'AC' | 'NON_AC'
  check_in: string
  check_out: string
  nights: number
  arrival: string
  travel_mode: string
  travelling_from: string
  food: 'VEG' | 'JAIN'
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
  /** Optional since the owner audit (CADO-05): the staff summary may no longer break down by gender. */
  by_gender?: Record<'MALE' | 'FEMALE', number>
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

export const showStayWelfare = async (id: number, access: WelfareAccess): Promise<HostelWelfare> =>
  (await api.post<{ ok: true; request: HostelWelfare }>(`/admin/accommodation/requests/${pathId(id)}/welfare`, access, undefined, { cache: 'no-store' })).request

export const staySummary = () => api.get<StaySummary>('/admin/accommodation/summary')

/** Owner audit CADO-05 (hardening of Jay Naik's HostelRequests page): the staff list carries no gender, medical,
 *  accessibility or emergency contact; they come from one audited, uncached read per request. */
export interface HostelWelfare {
  id: number
  gender: string
  medical: string
  accessibility: string
  emergency_name: string
  emergency_relation: string
  emergency_phone: string
}

/** The decision needs a non-empty note (the reason). */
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

// ---- Slice 4.13a: the paid booking (applications, settings, gender options), appended to PR #4's module ----
// Slice 4.13a Admin routes: docs/phase-4/4.13-ACCOMMODATION-CP0-PLAN.md section 8 (capability MANAGE_ACCOMMODATION).
// Applications are addressed by their public AC- ref, gender options by their immutable code.
// Where the plan is silent the shapes below are assumptions, listed in the slice report.

/** The stored application states. PENDING_PAYMENT is not stored (awaiting payment is derived), and UNDER_REVIEW
 *  exists only as the participant's derived "my state" (a PAID application while review is on), so neither is here. */
export const APPLICATION_STATES = ['SUBMITTED', 'PAID', 'CONFIRMED', 'REJECTED', 'EXPIRED', 'COMPLETED'] as const
export type ApplicationState = (typeof APPLICATION_STATES)[number]

/** ED-34: which intake the participant API answers. CLOSED is the default; opening either needs the owner's approval. */
export type IntakeMode = 'CLOSED' | 'REQUESTS' | 'BOOKING'

/** Why BOOKING cannot open yet (ED-33 launch gate, ED-C5, FR-ACM-10). The server returns only the missing ones. */
export type BookingBlocker =
  | 'NO_GENDER_OPTIONS'
  | 'PRIVACY_APPROVAL_UNSET'
  | 'RETENTION_UNSET'
  | 'CHARGE_UNSET'
  | 'NIGHTS_UNSET'
  | 'WINDOW_UNSET'
  | 'CAPACITY_UNSET'

export interface AccommodationSettings {
  intake_mode: IntakeMode
  /** ED-33: the institutional privacy-approval reference (free text, for example a memo number). */
  privacy_approval_ref: string
  /** ED-33: days after the covered period's end before welfare data is purged; null until set. */
  welfare_retention_days: number | null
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
  booking_blockers: BookingBlocker[]
  /** Why REQUESTS mode cannot open (CADO-06): PRIVACY_APPROVAL_UNSET and/or RETENTION_UNSET. */
  requests_blockers: BookingBlocker[]
}

/** The keys a settings PATCH may carry (besides `version` and `reason`). */
export type SettingsChanges = Partial<
  Pick<
    AccommodationSettings,
    | 'intake_mode'
    | 'privacy_approval_ref'
    | 'welfare_retention_days'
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
  /** Optional: Admin-only data the list may carry. */
  gender?: { code: string; label: string }
  payment_state?: string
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
  /** SELF, ADMIN or DECLARED_ON_APPLICATION. */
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

/** ED-33: one occupant's welfare declaration. Only the dedicated, audited endpoint returns it. */
export interface WelfareDeclaration {
  account_id: number
  medical: { status: 'NONE' | 'DECLARED'; description: string | null }
  accessibility: { status: 'NONE' | 'DECLARED'; description: string | null }
  emergency_contact: { name: string; relationship: string; phone: string }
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

/** Why the Admin is reading welfare information (required) and an optional note of at most 300 characters. */
export type WelfarePurpose = 'EMERGENCY' | 'ACCOMMODATION_OPERATIONS'
export const WELFARE_PURPOSES: ReadonlyArray<{ value: WelfarePurpose; label: string }> = [
  { value: 'EMERGENCY', label: 'Emergency' },
  { value: 'ACCOMMODATION_OPERATIONS', label: 'Accommodation operations' },
]
export interface WelfareAccess {
  purpose: WelfarePurpose
  note: string
}

/** A POST so the reason never travels in a URL. Every call is audited by the server (accommodation.welfare_viewed)
 *  and answered with no-store; callers keep the result in component state only, never in web storage. */
export const getApplicationWelfare = async (ref: string, access: WelfareAccess): Promise<WelfareDeclaration[]> =>
  (await api.post<{ ok: true; welfare: WelfareDeclaration[] }>(`${BASE}/applications/${seg(ref)}/welfare`, access, undefined, { cache: 'no-store' })).welfare

export interface LookupWelfare extends WelfareDeclaration {
  application_ref: string
  application_state: ApplicationState
}

/** Emergency lookup: exactly one Unique User ID per call; the person's current declarations from active applications. */
export const lookupWelfare = async (uid: string, access: WelfareAccess): Promise<LookupWelfare[]> =>
  (await api.post<{ ok: true; welfare: LookupWelfare[] }>(`${BASE}/welfare/lookup`, { uid, ...access }, undefined, { cache: 'no-store' })).welfare

/** An audit-only record that information was shared outside the system (for example with a Hostel Warden). */
export const recordDisclosure = (body: { subject_uid: string; purpose: WelfarePurpose; disclosed_to: string; note?: string }) =>
  api.post<{ ok: true }>(`${BASE}/welfare/disclosures`, body)

export const correctGender = (accountId: number, body: { gender: string; reason: string }) =>
  api.post<{ ok: true }>(`${BASE}/participants/${pathId(accountId)}/gender`, body)

export const confirmApplication = (ref: string) => api.post<{ ok: true; replayed?: boolean }>(`${BASE}/applications/${seg(ref)}/confirm`, {})

export const rejectApplication = (ref: string, reason: string) =>
  api.post<{ ok: true; replayed?: boolean }>(`${BASE}/applications/${seg(ref)}/reject`, { reason })
