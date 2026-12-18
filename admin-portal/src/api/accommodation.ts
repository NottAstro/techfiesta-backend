import { api, downloadPost } from './client'
import type { Download } from './client'
import { listAudit } from './audit'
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
  by_gender: Record<'MALE' | 'FEMALE', number>
  by_room_type: Record<'AC' | 'NON_AC', number>
}

export interface StayFilters {
  status: string
  room_type: string
  q: string
}

export const listStays = (page: number, pageSize: number, f: StayFilters) =>
  api.get<Page<HostelRequest>>(
    `/admin/accommodation/requests${buildQuery([
      ['status', f.status || undefined],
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
  travelling_from: string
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

// ---- Slice 4.13a: the booking (free since 4.13d) (applications, settings, gender options), appended to PR #4's module ----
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
  | 'NIGHTS_UNSET'
  | 'WINDOW_UNSET'
  | 'CAPACITY_UNSET'

export interface AccommodationSettings {
  intake_mode: IntakeMode
  /** ED-33: the institutional privacy-approval reference (free text, for example a memo number). */
  privacy_approval_ref: string
  /** ED-33: days after the covered period's end before welfare data is purged; null until set. */
  welfare_retention_days: number | null
  first_night: string | null
  last_night: string | null
  opens_at: string | null
  closes_at: string | null
  /** 4.13d: university students (eligible only when on) and the campuses an Admin chose for them. */
  nmims_eligible: boolean
  eligible_campus_ids: number[]
  campuses: Array<{ id: number; name: string; is_active: boolean }>
  /** 4.13d: the totals over the offered genders; each limit is set on the gender option. */
  capacity_summary: CapacitySummary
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
    | 'first_night'
    | 'last_night'
    | 'opens_at'
    | 'closes_at'
    | 'nmims_eligible'
    | 'eligible_campus_ids'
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
  /** 4.13d: the most people of this gender who can be accepted; null accepts nobody. */
  capacity: number | null
  held: number
  free: number | null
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
  /** Null on every application made since 4.13d: the portal computes no amount. */
  total_paise: number | null
  arrival_date: string
  departure_date: string
  created_at: string
  paid_at: string | null
  confirmed_at: string | null
  hold_expires_at: string | null
  /** The booking list row carries no gender (it is shown on the detail page only). */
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
  /** 4.13c A3: the city the person travels from; null on declarations made before it was asked. */
  travelling_from?: string | null
}

export interface ApplicationDetail extends ApplicationRow {
  gender: { code: string; label: string }
  people: ApplicationPerson[]
  charge_per_person_paise: number | null
  nights: number
  /** 4.13c A1 and A2: "HH:MM" (null on applications made before times were asked) and the server's day count. */
  arrival_time?: string | null
  departure_time?: string | null
  days?: number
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

export const createGenderOption = async (body: { code: string; label: string; display_order: number; capacity?: number }): Promise<GenderOption> =>
  (await api.post<{ ok: true; option: GenderOption }>(`${BASE}/gender-options`, body)).option

export interface GenderOptionChanges {
  version: number
  label?: string
  display_order?: number
  active?: boolean
  capacity?: number
  /** Required when the capacity changes. */
  reason?: string
}

export const patchGenderOption = async (code: string, body: GenderOptionChanges): Promise<GenderOption> =>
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

/** 4.13d (owner decision D5): the offline emergency sheet. It carries welfare data; Admin only, a reason, audited. */
export const downloadEmergencySheet = (reason: string): Promise<Download> => downloadPost('/admin/accommodation/emergency-sheet', { reason })

export const emergencySheetFilename = (now = new Date()) => {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `emergency-sheet-${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}.xlsx`
}

export const exportFilename = (scope: ExportScope, now = new Date()) => {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `warden-export-${scope.toLowerCase()}-${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}.xlsx`
}

export interface CompleteFestivalOutcome {
  ok: true
  completed: number
  left_paid: number
}

export const completeFestivalAccommodation = (reason: string) =>
  api.post<CompleteFestivalOutcome>('/admin/accommodation/complete', { reason: reason.trim() })

// --- Slice 4.13e: the cash record of the hostel warden's money (owner decisions ED-C49, ED-C51) -------------------
// Source: backend/apps/accommodation/cash_views.py. An Admin records, on the warden's behalf, the amount the warden
// confirmed; the portal never calculates or suggests an amount. University participants are 0 rupees.

export type CashKind = 'COLLECTION' | 'REFUND'
export type CashStatus = 'NOT_COLLECTED' | 'COLLECTED' | 'RECORDED' | 'CANCELLED'

export interface CashEntry {
  ref: string
  application: string
  kind: CashKind
  status: CashStatus
  amount_paise: number
  collection_date: string | null
  warden_name: string
  responsible_name: string | null
  reason: string | null
  corrects: string | null
  person: { full_name: string; unique_user_id: string | null; category: string }
  recorded_by: string
  recorded_at: string
  cancelled: { at: string; by: string; reason: string } | null
}

export interface CashPerson {
  position: number
  full_name: string
  unique_user_id: string | null
  category: string
  charge_paise: number | null
  held_paise: number
  entries: CashEntry[]
}

export interface ApplicationCash {
  application: string
  state: string
  people: CashPerson[]
}

export interface CashQuery {
  page?: number
  page_size?: number
  q?: string
  status?: string
  kind?: string
}

export interface CashRecordBody {
  occupant: number
  kind: CashKind
  amount_paise: number
  status?: 'NOT_COLLECTED' | 'COLLECTED'
  collection_date?: string
  warden_name: string
  warden_confirmed: true
  responsible_name?: string
  reason?: string
  corrects?: string
}

export const CASH_STATUS_LABEL: Record<CashStatus, string> = {
  NOT_COLLECTED: 'Not collected',
  COLLECTED: 'Collected',
  RECORDED: 'Recorded',
  CANCELLED: 'Cancelled',
}

/** Rupees typed by an Admin ("1500" or "1500.50") to paise, or null when it is not a positive amount. */
export function rupeesToPaise(text: string): number | null {
  const match = /^(\d{1,7})(?:\.(\d{1,2}))?$/.exec(text.trim())
  if (match === null) return null
  const paise = Number(match[1]) * 100 + Number((match[2] ?? '').padEnd(2, '0') || 0)
  return paise > 0 ? paise : null
}

export const listCash = (q: CashQuery) =>
  api.get<Page<CashEntry>>(`${BASE}/cash${buildQuery([['page', q.page], ['page_size', q.page_size], ['q', q.q], ['status', q.status], ['kind', q.kind]])}`)

export const getApplicationCash = (ref: string) => api.get<{ ok: true } & ApplicationCash>(`${BASE}/applications/${seg(ref)}/cash`)

export const recordCash = async (ref: string, body: CashRecordBody): Promise<string> =>
  (await api.post<{ ok: true; ref: string }>(`${BASE}/applications/${seg(ref)}/cash`, body)).ref

export const markCashCollected = (ref: string, collectionDate: string) =>
  api.post<{ ok: true }>(`${BASE}/cash/${seg(ref)}/collected`, { collection_date: collectionDate, warden_confirmed: true })

export const cancelCash = (ref: string, reason: string) => api.post<{ ok: true }>(`${BASE}/cash/${seg(ref)}/cancel`, { reason })
