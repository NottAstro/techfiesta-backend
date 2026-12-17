import { api } from './client'
import { buildQuery } from './query'

// Slice 4.8a contract: docs/api/CONVENTIONS.md section 9v and backend/apps/sidequest (views.py, payloads.py).
// Admin configuration under /admin/sidequest, the lab desk under /staff/sidequest. A session is addressed by its
// public `LS-` reference, an attempt by `AT-`, a check-in by `LC-`. A refusal at the desk carries the plan's own
// name in `reason` and never a name, a SAP ID or a Unique User ID (SQ-8). Every value shown comes from the server.

export const SESSION_REF = /^LS-[0-9A-HJKMNP-TV-Z]{8}$/
export const DIMENSIONS = ['DAY', 'ACTIVITY', 'TIER', 'FESTIVAL_TOTAL'] as const
export type Dimension = (typeof DIMENSIONS)[number]
export type ProposalState = 'PENDING_APPROVAL' | 'APPROVED' | 'REJECTED' | 'SUPERSEDED'

export interface SideQuestSettings {
  default_daily_limit: number
  festival_total_cap: number | null
  result_upload_window_minutes: number
  lookup_limit_per_window: number
  lookup_window_minutes: number
  result_file_max_bytes: number
  result_file_max_rows: number
  evidence_max_bytes: number
  first_completion_reward_coins: number
  version: number
  config_version: number
}
export interface Activity {
  id: number
  quest_type: 'TYPING' | 'MYSTERY'
  event_id: number
  event_ref: string
  title: string
  active: boolean
  version: number
}
export interface Tier {
  id: number
  activity_id: number
  code: string
  label: string
  sort: number
  daily_limit: number | null
  active: boolean
  version: number
  reward_coins: number
  min_score: string | null
  min_speed: string | null
  min_accuracy: string | null
}
export interface Terminal {
  id: number
  code: string
  label: string
  status: 'AVAILABLE' | 'OUT_OF_SERVICE'
  occupied: boolean
  version: number
}
export interface DayWindow {
  day_number: number
  opens_local: string
  closes_local: string
  version: number
}
export interface LimitRule {
  id: number
  dimension: Dimension
  activity_id: number | null
  tier_id: number | null
  day_number: number | null
  limit: number
  state: ProposalState
  proposal_reason: string
  decision_reason: string
  proposed_at: string | null
  decided_at: string | null
}
export interface Override {
  id: number
  participant_id: number
  activity_id: number
  day_number: number
  extra_attempts: number
  reason: string
  state: ProposalState
  requested_at: string | null
  decision_reason: string
}
export interface LabSession {
  ref: string
  activity_id: number
  quest_type: string | null
  event_ref: string
  day_number: number
  label: string
  opened_at: string | null
  closed_at: string | null
  is_open: boolean
}
export interface TierState {
  code: string
  label: string
  attempted_today: boolean
  remaining: number | null
  limit: string | null
}
export interface Card {
  name: string
  unique_user_id: string
  sap_id: string | null
  registration: { ref: string; state: string }
  eligibility: { eligible: boolean }
  lab_open: boolean
  attempts: { used_today: number; remaining: number | null; limit_reached: boolean; limit: string | null; override_extra: number }
  tiers: TierState[]
  restrictions: { under_review_attempts: number; flagged_attempts: number }
  external_handle: string | null
}
export interface AttemptView {
  ref: string
  state: string
  tier: string
  terminal: string
  festival_day: number
  attempt_number_for_day: number
  started_at: string | null
  completed_at: string | null
  config_version: number
  is_retrospective: boolean
  session_ref: string | null
}
export interface BoardTerminal extends Terminal {
  attempt: { ref: string; started_at: string; tier: string; in_this_session: boolean } | null
}

const A = '/admin/sidequest'
const S = '/staff/sidequest'
const list = <T,>(path: string) => api.get<{ ok: true; results: T[] }>(path).then((r) => r.results)

export const getSettings = () => api.get<{ ok: true; settings: SideQuestSettings }>(`${A}/settings`).then((r) => r.settings)
export const patchSettings = (body: Record<string, unknown>) => api.patch<{ ok: true; settings: SideQuestSettings }>(`${A}/settings`, body).then((r) => r.settings)
export const listActivities = () => list<Activity>(`${A}/activities`)
export const createActivity = (body: { quest_type: 'TYPING'; event_id: number; title: string }) => api.post<{ ok: true; activity: Activity }>(`${A}/activities`, body)
export const listTiers = () => list<Tier>(`${A}/tiers`)
export const createTier = (body: Record<string, unknown>) => api.post<{ ok: true; tier: Tier }>(`${A}/tiers`, body)
export const patchTier = (id: number, body: Record<string, unknown>) => api.patch<{ ok: true; tier: Tier }>(`${A}/tiers/${id}`, body)
export const listTerminals = () => list<Terminal>(`${A}/terminals`)
export const createTerminal = (body: { code: string; label?: string }) => api.post<{ ok: true; terminal: Terminal }>(`${A}/terminals`, body)
export const patchTerminal = (id: number, body: Record<string, unknown>) => api.patch<{ ok: true; terminal: Terminal }>(`${A}/terminals/${id}`, body)
export const listWindows = () => list<DayWindow>(`${A}/windows`)
export const putWindow = (day: number, body: { opens_local: string; closes_local: string; version?: number }) => api.put<{ ok: true; window: DayWindow }>(`${A}/windows/${day}`, body)
export const listLimits = (state?: ProposalState) => list<LimitRule>(`${A}/limits${buildQuery([['state', state]])}`)
export const proposeLimit = (body: Record<string, unknown>) => api.post<{ ok: true; limit: LimitRule }>(`${A}/limits`, body)
export const decideLimit = (id: number, approve: boolean, reason: string) => api.post<{ ok: true; limit: LimitRule }>(`${A}/limits/${id}/${approve ? 'approve' : 'reject'}`, { reason })
export const listOverrides = (state?: ProposalState) => list<Override>(`${A}/overrides${buildQuery([['state', state]])}`)
export const requestOverride = (body: Record<string, unknown>) => api.post<{ ok: true; override: Override }>(`${A}/overrides`, body)
export const decideOverride = (id: number, approve: boolean, reason: string) => api.post<{ ok: true; override: Override }>(`${A}/overrides/${id}/${approve ? 'approve' : 'reject'}`, { reason })
export const putHandle = (uid: string, external_handle: string) => api.put<{ ok: true }>(`${A}/handles/${encodeURIComponent(uid)}`, { external_handle })

export const listSessions = () => list<LabSession>(`${S}/sessions`)
export const openSession = (body: { activity_id: number; day_number: number; label: string }) => api.post<{ ok: true; session: LabSession }>(`${S}/sessions`, body)
export const closeSession = (ref: string) => api.post<{ ok: true; session: LabSession }>(`${S}/sessions/${ref}/close`, {})
export const getBoard = (ref: string) => api.get<{ ok: true; session: LabSession; terminals: BoardTerminal[] }>(`${S}/sessions/${ref}/board`)

export type DeskKey = { sap_id: string } | { unique_user_id: string }
/** A SAP ID is 8 to 12 digits; anything else is sent as a Unique User ID so the server names the problem. */
export function keyFrom(text: string): DeskKey {
  const t = text.trim()
  return /^\d{8,12}$/.test(t) ? { sap_id: t } : { unique_user_id: t.toUpperCase() }
}
export const lookup = (session: string, key: DeskKey) => api.post<{ ok: true; card: Card }>(`${S}/lookup`, { session, ...key })
export const checkIn = (session: string, key: DeskKey) =>
  api.post<{ ok: true; checkin: { ref: string; created: boolean }; card: Card }>(`${S}/checkin`, { session, ...key })
export const startAttempt = (body: { checkin: string; terminal: string; tier: string; external_handle?: string }, idempotencyKey: string) =>
  api.post<{ ok: true; attempt: AttemptView; replayed: boolean }>(`${S}/attempts`, body, { 'Idempotency-Key': idempotencyKey })
export const finishAttempt = (ref: string) => api.post<{ ok: true; attempt: AttemptView }>(`${S}/attempts/${ref}/finish`, {})
export const recordRetrospective = (body: Record<string, unknown>) => api.post<{ ok: true; attempt: AttemptView }>(`${S}/attempts/retrospective`, body)

/** A fresh key for one start (the same key replays it, so a double tap starts one attempt). */
export function newKey(): string {
  const bytes = new Uint8Array(12)
  crypto.getRandomValues(bytes)
  return `sq-${Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')}`
}

// Slice 4.8b contract: docs/api/CONVENTIONS.md section 9x and backend/apps/sidequest (views_results.py,
// results.py). A result file is addressed by its public `RF-` reference. No row carries a participant's name, SAP
// ID or Unique User ID; only an unmatched row shows the external handle a manager needs to bind it.

export const RESULT_FILE_REF = /^RF-[0-9A-HJKMNP-TV-Z]{8}$/
export type RowOutcome = 'APPLIED' | 'REVIEW_REQUIRED' | 'REJECTED_ROW' | 'UNMATCHED' | 'DUPLICATE'
export interface ResultRow {
  id: number
  row_number: number
  outcome: RowOutcome
  check_failed: string
  message: string
  attempt_ref: string | null
  bound: boolean
  handle?: string
  attempt_number?: number | null
  tier?: string
  accuracy?: string | null
  time_taken_ms?: number | null
}
export interface ResultFile {
  ref: string
  session_ref: string
  source_kind: string
  uploaded_at: string
  original_filename_display: string
  row_count: number
  raw_retained: boolean
  counts?: Record<RowOutcome, number>
}
export interface ResultReport {
  result_file: ResultFile
  replayed: boolean
  rows: ResultRow[]
  limitation_notice: string
}
export interface UnmatchedRow extends ResultRow {
  session_ref: string
  result_file_ref: string
}
export interface OpenAttempt {
  ref: string
  attempt_number: number
  tier: string
  terminal: string
  state: string
  started_at: string
}

/** The upload: one `.xlsx` and its session, as multipart. The key makes a retry replay, not repeat, the import. */
export function uploadResults(session: string, file: File, idempotencyKey: string) {
  const form = new FormData()
  form.append('session', session)
  form.append('file', file)
  return api.post<{ ok: true } & ResultReport>(`${S}/results/import`, form, { 'Idempotency-Key': idempotencyKey })
}
export const listResultFiles = () =>
  api.get<{ ok: true; results: ResultFile[]; limitation_notice: string }>(`${S}/results`)
export const getResultFile = (ref: string) => api.get<{ ok: true } & ResultReport>(`${S}/results/${ref}`)
export const listUnmatched = () =>
  api.get<{ ok: true; results: UnmatchedRow[]; open_attempts: Record<string, OpenAttempt[]> }>(`${S}/results/unmatched`)
export const bindRow = (id: number, attempt: string, reason: string) =>
  api.post<{ ok: true; row: ResultRow; attempt: { ref: string; state: string } }>(`${S}/results/rows/${id}/bind`, { attempt, reason })
/** The raw file is downloaded by the browser as an attachment; it is never rendered in the portal (FR-SQ-33). */
export const resultDownloadUrl = (ref: string) => `/api${S}/results/${ref}/download`

// Slice 4.8c contract: flags, notes, evidence, review, force-settle and reversals due.
export const ATTEMPT_REF = /^AT-[0-9A-HJKMNP-TV-Z]{8}$/
export const FLAG_REF = /^PF-[0-9A-HJKMNP-TV-Z]{8}$/
export const REVERSAL_DUE_REF = /^RD-[0-9A-HJKMNP-TV-Z]{8}$/
export const OBSERVATIONS = [
  'PHONE',
  'SECOND_PERSON',
  'CHANGED_TERMINAL',
  'SHARED_TERMINAL',
  'SWAPPED_SEATS',
  'OUTSIDE_ASSISTANCE',
  'OTHER',
] as const
export type FlagObservation = (typeof OBSERVATIONS)[number]
export type ReviewDecisionKind = 'APPROVE' | 'REJECT' | 'DISQUALIFY' | 'ESCALATE'
export type NoteKind = 'NOTE' | 'EVIDENCE' | 'REASON_CODE' | 'TERMINAL_INFO' | 'OBSERVED_BEHAVIOUR'

export interface FlagItem {
  ref: string
  attempt_ref: string
  attempt_state: string
  event_ref: string
  session_ref: string | null
  day_number: number
  observation: FlagObservation
  reason: string
  recommended_outcome: 'DISQUALIFY' | null
  terminal_code: string
  is_post_reward: boolean
  created_at: string | null
  resolved: boolean
  evidence_refs?: string[]
}

export interface ReviewQueueItem {
  ref: string
  state: string
  version: number
  event_ref: string
  session_ref: string | null
  festival_day: number
  attempt_number_for_day: number
  quest_type?: 'TYPING' | 'MYSTERY'
  activity_kind?: string | null
  mystery_ref?: string | null
  mystery_title?: string | null
  mystery_photo_ref?: string | null
  tier: string
  tier_label: string
  terminal: string | null
  terminal_reported: string | null
  review_reason: string | null
  review_reasons: string[]
  open_flags: number
  escalated: boolean
  is_retrospective: boolean
  accuracy: string | null
  time_taken_ms: number | null
  score: string | null
  speed: string | null
  started_at: string
  completed_at: string | null
  submitted_at: string | null
}

export interface AttemptDetailFlag {
  ref: string
  observation: FlagObservation
  reason: string
  recommended_outcome: 'DISQUALIFY' | null
  terminal_code: string
  is_post_reward: boolean
  created_at: string | null
  own: boolean
  resolution: {
    kind: string
    decision: string
    resolved_at: string
    reason: string
  } | null
}

export interface AttemptDetailNote {
  id: number
  kind: NoteKind
  text: string
  flag_ref: string | null
  created_at: string | null
  own: boolean
  evidence_ref?: string
}

export interface AttemptDetail {
  visibility: 'FULL' | 'LIMITED'
  ref: string
  state: string
  version: number
  event_ref: string
  session_ref: string | null
  festival_day: number
  attempt_number_for_day: number
  quest_type?: 'TYPING' | 'MYSTERY'
  activity_kind?: string | null
  mystery_ref?: string | null
  mystery_version?: number | null
  mystery_title?: string | null
  mystery_photo_ref?: string | null
  tier: {
    code: string
    label: string
    reward_coins?: number
    min_score?: string | null
    min_speed?: string | null
    min_accuracy?: string | null
  }
  terminal_assigned: string | null
  started_at: string
  completed_at: string | null
  is_retrospective: boolean
  flags: AttemptDetailFlag[]
  notes: AttemptDetailNote[]
  participant?: { full_name: string; unique_user_id: string }
  result?: {
    result_file_ref: string | null
    terminal_reported: string | null
    accuracy: string | null
    time_taken_ms: number | null
    score: string | null
    speed: string | null
    error_count: number | null
    external_result_id: string | null
    submitted_at: string | null
  } | null
  review_reason?: string | null
  review_reasons?: string[]
  escalated_at?: string | null
  review_decision?: string | null
  review_notes?: string
  reviewed_at?: string | null
  reward_entry_ref?: string | null
  first_completion_entry_ref?: string | null
  is_first_completion?: boolean
  decisions?: Array<{
    decision: ReviewDecisionKind
    reason_code: string | null
    notes: string
    decided_at: string
    forced: boolean
    threshold_unmet: string | null
  }>
  allowed_decisions?: ReviewDecisionKind[]
  can_force_settle?: boolean
}

export interface BulkApproveOutcome {
  ref: string
  status: 'approved' | 'rejected' | 'skipped' | 'refused' | 'forbidden'
  state?: string
  reason?: string
  message?: string
  reward_entry_ref?: string | null
  first_completion_entry_ref?: string | null
}

export interface ReversalDueItem {
  ref: string
  status: 'OPEN' | 'FILED' | 'REJECTED' | 'WAIVED'
  attempt_ref: string
  attempt_state: string
  flag_ref: string | null
  transaction_id: string
  amount: number
  raised_at: string | null
  reason: string
  reversal_request_ref: string | null
  filed_at: string | null
  waived_at: string | null
  waive_reason: string | null
}

export function flagAttempt(
  ref: string,
  body: { observation: FlagObservation; reason: string; recommended_outcome?: 'DISQUALIFY' | ''; evidence?: File[] },
) {
  if (body.evidence && body.evidence.length > 0) {
    const form = new FormData()
    form.append('observation', body.observation)
    form.append('reason', body.reason)
    if (body.recommended_outcome) form.append('recommended_outcome', body.recommended_outcome)
    for (const file of body.evidence) form.append('evidence', file)
    return api.post<{ ok: true; flag: FlagItem; attempt: { ref: string; state: string; version: number }; evidence_count: number }>(
      `${S}/attempts/${ref}/flag`,
      form,
    )
  }
  const payload: Record<string, string> = { observation: body.observation, reason: body.reason }
  if (body.recommended_outcome) payload.recommended_outcome = body.recommended_outcome
  return api.post<{ ok: true; flag: FlagItem; attempt: { ref: string; state: string; version: number }; evidence_count: number }>(
    `${S}/attempts/${ref}/flag`,
    payload,
  )
}

export function addAttemptNote(ref: string, body: { kind: NoteKind; text: string; evidence?: File[] }) {
  if (body.evidence && body.evidence.length > 0) {
    const form = new FormData()
    form.append('kind', 'EVIDENCE')
    if (body.text) form.append('text', body.text)
    for (const file of body.evidence) form.append('evidence', file)
    return api.post<{ ok: true; notes: AttemptDetailNote[] }>(`${S}/attempts/${ref}/notes`, form)
  }
  return api.post<{ ok: true; notes: AttemptDetailNote[] }>(`${S}/attempts/${ref}/notes`, { kind: body.kind, text: body.text })
}

export const listReviewQueue = (
  filters: { state?: string; review_reason?: string; day?: number; session?: string; flagged?: boolean; quest_type?: 'TYPING' | 'MYSTERY' } = {},
) =>
  list<ReviewQueueItem>(
    `${S}/review${buildQuery([
      ['state', filters.state],
      ['review_reason', filters.review_reason],
      ['day', filters.day],
      ['session', filters.session],
      ['flagged', filters.flagged === undefined ? undefined : String(filters.flagged)],
      ['quest_type', filters.quest_type],
    ])}`,
  )

export const getAttemptDetail = (ref: string) =>
  api.get<{ ok: true; attempt: AttemptDetail }>(`${S}/attempts/${ref}`).then((d) => d.attempt)

export const reviewAttempt = (
  ref: string,
  body: { decision: ReviewDecisionKind; reason_code?: string; notes?: string; version: number },
) =>
  api.post<{
    ok: true
    attempt: { ref: string; state: string; version: number }
    decision: { decision: string; threshold_unmet?: string | null; flags_resolved: number; decided_at: string }
  }>(`${S}/attempts/${ref}/review`, body)

export const bulkApprove = (attempts: string[], notes = '') =>
  api.post<{ ok: true; results: BulkApproveOutcome[] }>(`${S}/review/bulk-approve`, { attempts, notes })

export const forceSettleAttempt = (ref: string, body: { outcome: 'APPROVE' | 'DENY'; reason: string }) =>
  api.post<{ ok: true; attempt: { ref: string; state: string; version: number } }>(`${S}/attempts/${ref}/force-settle`, body)

export const listUnresolvedFlags = (day?: number) =>
  list<FlagItem>(`${S}/flags/unresolved${buildQuery([['day', day]])}`)

export const listDecidedFlags = () => list<FlagItem>(`${S}/flags/decided`)

export const resolveFlag = (flagRef: string, body: { resolution: 'DISMISS' | 'DISQUALIFY'; reason: string }) =>
  api.post<{ ok: true; resolution: { flag_ref: string; kind: string; decision: string }; reversals_due: ReversalDueItem[] }>(
    `${S}/flags/${flagRef}/resolve`,
    body,
  )

export const listReversalsDue = (all = false) =>
  list<ReversalDueItem>(`${S}/reversals-due${buildQuery([['all', all ? 'true' : undefined]])}`)

export const fileReversalDue = (ref: string, reason: string) =>
  api.post<{ ok: true; reversal_due: ReversalDueItem; reversal_request_ref: string; applied: boolean }>(
    `${S}/reversals-due/${ref}/file`,
    { reason },
    { 'Idempotency-Key': `sqrd-${ref}` },
  )

export const waiveReversalDue = (ref: string, reason: string) =>
  api.post<{ ok: true; reversal_due: ReversalDueItem }>(`${S}/reversals-due/${ref}/waive`, { reason })

export const evidenceDownloadUrl = (storedFileRef: string) => `/api${S}/evidence/${storedFileRef}`
