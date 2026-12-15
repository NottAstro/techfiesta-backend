import { api } from './client'
import { buildQuery, pathId } from './query'
import type { Page } from './types'

// Slice 4.3 contract: docs/phase-4/4.3-EVENTS-CP0-PLAN.md section 6 (events, schedule, lifecycle, staff,
// exhibits). Admin endpoints carry no `error` or `field` keys. Written against the plan while the backend is
// built in parallel; where the plan is silent the assumption is named in a comment.

export const EVENT_STATES = [
  'DRAFT',
  'PUBLISHED',
  'REGISTRATION_OPEN',
  'REGISTRATION_CLOSED',
  'LIVE',
  'RESULTS_PENDING',
  'ADMIN_FINALIZED',
  'SETTLED',
] as const
export type EventState = (typeof EVENT_STATES)[number]

export interface EventOption {
  id?: number
  title: string
  display_order: number
  is_active: boolean
}

export interface EventEligibility {
  participant_types: string[]
  /** null = any year. */
  years: string[] | null
  campus_ids: number[]
  /** null = any programme. */
  programmes: string[] | null
  prior_event_ids: number[]
}

export interface EventSlot {
  id: number
  day: number
  date: string
  start: string
  /** null = "onwards". */
  end: string | null
  venue: string | null
  note: string | null
}

export type StaffKind = 'EVENT_COORDINATOR' | 'VOLUNTEER'

export interface EventStaffEntry {
  /** Absent on a co-Coordinator's entry seen by a Coordinator: name and kind only (plan 6.2, TD-40). */
  assignment_id?: number
  account_id?: number
  name: string
  kind: StaffKind
  /** Admin only (plan 6.2). */
  email?: string
  effective?: boolean
}

export interface EventRecord {
  id: number
  ref: string
  slug: string
  title: string
  exhibit: { id: number; title: string; slug: string } | null
  category: { id: number; name: string; is_active: boolean } | null
  organising_club: string
  description: string
  participation_mode: 'SOLO' | 'TEAM'
  min_team_size: number | null
  max_team_size: number | null
  fee_type: 'FREE' | 'PAID'
  fee_amount: number
  capacity_limit: number | null
  places_taken: number
  places_reserved: number
  places_remaining: number | null
  base_coin_reward: number
  winner_coin_reward: number
  registration_opens_at: string | null
  registration_closes_at: string | null
  roster_lock_at: string | null
  state: EventState
  first_published_at: string | null
  archived_at: string | null
  /** Slice 4.6d1 (ED-10): the terminal cancellation marker. `cancel_reason` is staff-only text. */
  cancelled_at: string | null
  cancel_reason: string | null
  cancellation_completed_at: string | null
  requires_sidequest_linkage: boolean
  option_required: boolean
  options: EventOption[]
  eligibility: EventEligibility
  slots: EventSlot[]
  staff: EventStaffEntry[]
  config_version: number
  version: number
  created_at: string
  updated_at: string
}

export interface EventQuery {
  state?: string
  exhibit?: string
  category?: string
  archived?: string
  q?: string
  page?: number
  page_size?: number
}

/** Assumption: list rows are the full representation of plan 6.2 (the plan does not give a row shape). */
export const listEvents = (q: EventQuery) =>
  api.get<Page<EventRecord>>(
    `/admin/events${buildQuery([
      ['state', q.state],
      ['exhibit', q.exhibit],
      ['category', q.category],
      ['archived', q.archived],
      ['q', q.q?.trim()],
      ['page', q.page],
      ['page_size', q.page_size],
    ])}`,
  )

export const getEvent = async (id: number): Promise<EventRecord> => (await api.get<{ ok: true; event: EventRecord }>(`/admin/events/${pathId(id)}`)).event

export const createEvent = async (body: { title: string; slug: string }): Promise<EventRecord> =>
  (await api.post<{ ok: true; event: EventRecord }>('/admin/events', body)).event

/** The write fields of plan 6.2. Only changed keys are sent, plus `version`. */
export type EventPatch = Record<string, unknown> & { version: number }

export const patchEvent = async (id: number, body: EventPatch): Promise<EventRecord> =>
  (await api.patch<{ ok: true; event: EventRecord }>(`/admin/events/${pathId(id)}`, body)).event

export interface SlotBody {
  id?: number
  day: number
  start: string
  end: string | null
  venue: string | null
  note: string | null
}

export const putSchedule = async (id: number, body: { version: number; reason?: string; slots: SlotBody[] }): Promise<EventRecord> =>
  (await api.put<{ ok: true; event: EventRecord }>(`/admin/events/${pathId(id)}/schedule`, body)).event

export const transitionEvent = async (id: number, body: { to: EventState; expected_state: EventState; reason: string }): Promise<EventRecord> =>
  (await api.post<{ ok: true; event: EventRecord }>(`/admin/events/${pathId(id)}/transition`, body)).event

export const archiveEvent = async (id: number, body: { version: number; reason: string }): Promise<EventRecord> =>
  (await api.post<{ ok: true; event: EventRecord }>(`/admin/events/${pathId(id)}/archive`, body)).event

export const restoreEvent = async (id: number, body: { version: number; reason: string }): Promise<EventRecord> =>
  (await api.post<{ ok: true; event: EventRecord }>(`/admin/events/${pathId(id)}/restore`, body)).event

// Slice 4.6d1 (plan 4.6d section 8): cancelling an event. One route: `dry_run: true` returns the counts and
// writes nothing; the real call needs the reason, the event's own slug typed back, and the event's version.
export interface CancelCounts {
  registrations: Record<string, number>
  participants: number
  teams: number
  open_orders: number
  coins_to_reverse: number
  expected_shortfall_participants: number
  markets: { open: number; closed: number; voided: number; active_stakes: number }
  dependent_events: string[]
}

export interface CancelPreview {
  ok: true
  dry_run: true
  event: { id: string; slug: string; state: EventState; version: number }
  counts: CancelCounts
}

export interface CancellationBlocked {
  ref: string
  code: string
  message: string
}

export interface CancellationProgress {
  cancelled_at: string
  cancelled_by: string
  reason: string
  completed_at: string | null
  remaining: { open_orders: number; registrations: number; teams: number }
  blocked: CancellationBlocked[]
  markets_voided: number
}

export const previewEventCancellation = (id: number) => api.post<CancelPreview>(`/admin/events/${pathId(id)}/cancel`, { dry_run: true })

export const cancelEvent = async (id: number, body: { reason: string; confirm: string; expected_version: number }): Promise<CancellationProgress> =>
  (await api.post<{ ok: true; replayed: boolean; cancellation: CancellationProgress }>(`/admin/events/${pathId(id)}/cancel`, body)).cancellation

/** `null` while the event is not cancelled. */
export const getEventCancellation = async (id: number): Promise<CancellationProgress | null> =>
  (await api.get<{ ok: true; cancellation: CancellationProgress | null }>(`/admin/events/${pathId(id)}/cancellation`)).cancellation

export interface Blocker {
  kind: string
  count: number
  message: string
  refs: string[]
  link: string | null
}

/** `target` defaults to ADMIN_FINALIZED on the server when omitted. */
export const getBlockers = async (id: number, target?: 'ADMIN_FINALIZED' | 'SETTLED'): Promise<{ target: string; blockers: Blocker[] }> => {
  const qs = target ? `?target=${target}` : ''
  const r = await api.get<{ ok: true; target: string; blockers: Blocker[] }>(`/admin/events/${pathId(id)}/blockers${qs}`)
  return { target: r.target, blockers: r.blockers }
}

export interface Assignment {
  assignment_id: number
  account_id: number
  name: string
  kind: StaffKind
  assigned_at: string
  effective: boolean
}

export const assignStaff = async (id: number, body: { account_id: number; reason?: string }): Promise<Assignment> =>
  (await api.post<{ ok: true; assignment: Assignment }>(`/admin/events/${pathId(id)}/staff`, { ...body, account_id: pathId(body.account_id) })).assignment

export const removeStaff = (id: number, assignmentId: number, reason?: string) =>
  api.post<{ ok: true }>(`/admin/events/${pathId(id)}/staff/${pathId(assignmentId)}/remove`, reason ? { reason } : {})

// Exhibits. The plan gives the exhibit's fields (3.1) but no JSON representation (6.2 covers events only):
// assumed to be the model fields, under the response key `exhibit`.
export interface Exhibit {
  id: number
  title: string
  slug: string
  description: string
  display_order: number
  version: number
  archived_at: string | null
  created_at?: string
  updated_at?: string
}

export interface ExhibitQuery {
  q?: string
  archived?: string
  page?: number
  page_size?: number
}

export const listExhibits = (q: ExhibitQuery) =>
  api.get<Page<Exhibit>>(
    `/admin/exhibits${buildQuery([
      ['q', q.q?.trim()],
      ['archived', q.archived],
      ['page', q.page],
      ['page_size', q.page_size],
    ])}`,
  )

export const createExhibit = async (body: { title: string; slug: string; description?: string; display_order?: number }): Promise<Exhibit> =>
  (await api.post<{ ok: true; exhibit: Exhibit }>('/admin/exhibits', body)).exhibit

export const patchExhibit = async (id: number, body: Record<string, unknown> & { version: number }): Promise<Exhibit> =>
  (await api.patch<{ ok: true; exhibit: Exhibit }>(`/admin/exhibits/${pathId(id)}`, body)).exhibit

export const archiveExhibit = async (id: number, body: { version: number; reason: string }): Promise<Exhibit> =>
  (await api.post<{ ok: true; exhibit: Exhibit }>(`/admin/exhibits/${pathId(id)}/archive`, body)).exhibit

export const restoreExhibit = async (id: number, body: { version: number; reason: string }): Promise<Exhibit> =>
  (await api.post<{ ok: true; exhibit: Exhibit }>(`/admin/exhibits/${pathId(id)}/restore`, body)).exhibit
