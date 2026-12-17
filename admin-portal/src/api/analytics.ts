import { api } from './client'
import { buildQuery } from './query'

// Slice 4.14a1 contract: docs/api/CONVENTIONS.md section 9w and backend/apps/analytics. Eight GET routes (4.14a2 added oversight), Admin
// only (VIEW_ANALYTICS). Aggregates only: the portal shows what the server sends and computes no figure itself.

export const GROUP_KEYS = [
  'registrations',
  'orders',
  'revenue',
  'coins',
  'predictions',
  'vendors',
  'accommodation',
  'accounts',
  'health',
  'teams',
  'attendance',
  'sidequest',
  'challenges',
] as const
export type GroupKey = (typeof GROUP_KEYS)[number]

export const GROUP_TITLES: Record<GroupKey, string> = {
  registrations: 'Registrations',
  orders: 'Orders',
  revenue: 'Revenue',
  coins: 'Coin economy',
  predictions: 'Predictions',
  vendors: 'Vendors',
  accommodation: 'Accommodation',
  accounts: 'Accounts',
  health: 'Operational health',
  teams: 'Teams',
  attendance: 'Attendance',
  sidequest: 'SideQuest',
  challenges: 'Challenges',
}

export interface Drill {
  route: string
  params: Record<string, string>
}
export type Unit = 'count' | 'coins' | 'paise' | 'ratio' | 'percent'
export interface Figure {
  key: string
  label: string
  /** A number, or the text "<5" for a suppressed small cell. */
  value: number | string | null
  unit: Unit
  /** false: the source module is not built yet ("no data yet"); the value is not a measurement. */
  available: boolean
  drill: Drill | null
}
export interface GroupAnswer {
  ok: true
  group: GroupKey
  computed_at: string
  figures: Figure[]
  available: boolean
  /** The coins group only: false when the circulation report does not balance (FR-ANL-13). */
  balanced?: boolean
}

const base = '/admin/analytics'
export const getGroup = (group: GroupKey) => api.get<GroupAnswer>(`${base}/dashboard/${group}`)

export interface Stage { key: string; label: string; count: number; available: boolean }
export interface DropOff { from: string; to: string; label: string; count: number; percent: number | null; available: boolean }
export interface TeamBlock {
  paid: number
  confirmed: number
  waiting: number
  voided: number
  reasons: { invitations_outstanding: number; accounts_not_activated: number; below_minimum: number; other: number }
  unconfirmed: Array<{ team: string; status: 'WAITING' | 'VOIDED'; reasons: string[] }>
}
export interface FunnelEvent { event: { ref: string; title: string }; stages: Stage[]; drop_off: DropOff[]; teams: TeamBlock | null }
export const getFunnel = (event?: string) =>
  api.get<{ ok: true; computed_at: string; events: FunnelEvent[] }>(`${base}/funnel${buildQuery([['event', event]])}`)

export interface Line { key: string; label: string; side: 'ISSUED' | 'REMOVED' | 'ZERO'; entries: number; coins: number }
export interface Circulation {
  ok: true
  computed_at: string
  lines: Line[]
  issued_total: number
  removed_total: number
  in_circulation: number
  held: number
  spendable: number
  purchased: number
  earned: number
  balanced: boolean
  checks: { issued_minus_removed: number; balances_sum: number; entries_effect_sum: number }
  differences: Record<string, number>
  unmapped: Array<{ type: string; direction: string | null; entries: number; coins: number }>
  inventory_value: number
  circulation_exceeds_inventory: boolean
  excess_over_inventory: number
  rounding_surplus: { available: boolean; coins: number }
}
export const getCirculation = () => api.get<Circulation>(`${base}/circulation`)

export const HOLD_KINDS = ['PREDICTION', 'REDEMPTION'] as const
export interface HoldRow {
  cursor: number
  ref: string
  kind: string
  unique_user_id: string | null
  amount: number
  age_seconds: number
  created_at: string
  expires_at: string | null
  source: { type: string; ref: string | null }
}
export interface HoldTotals {
  count: number
  coins: number
  by_kind: Array<{ kind: string; count: number; coins: number; age_buckets: Record<string, number> }>
}
export interface HoldsAnswer {
  ok: true
  computed_at: string
  totals: HoldTotals
  unresolved_markets: number
  results: HoldRow[]
  next_after: number | null
}
export const getHolds = (f: { kind?: string; older_than_minutes?: string; after?: number }) =>
  api.get<HoldsAnswer>(`${base}/holds${buildQuery([['kind', f.kind], ['older_than_minutes', f.older_than_minutes], ['after', f.after]])}`)

export interface ActorRef { id: number; name: string; role: string }
export interface StaffRow { actor: ActorRef; total: number; actions: Array<{ action: string; count: number }> }
export const getStaffActivity = (f: { from?: string; to?: string }) =>
  api.get<{ ok: true; computed_at: string; window: { from: string; to: string }; results: StaffRow[] }>(
    `${base}/staff-activity${buildQuery([['from', f.from], ['to', f.to]])}`,
  )

export interface Tally { count: number; value: number }
export interface ManagerRow {
  actor: ActorRef
  manual_credit: Tally
  manual_debit: Tally
  adjustment_credit: Tally
  adjustment_debit: Tally
  reversal: Tally
  approvals_requested: number
  approvals_granted: number
  approvals_refused: number
  pending: number
  cancelled: number
}
export interface CoinManagersAnswer {
  ok: true
  computed_at: string
  window: { from: string; to: string }
  coin_managers: ManagerRow[]
  admins: ManagerRow[]
  decisions: Array<{ actor: ActorRef; granted: number; refused: number }>
}
export const getCoinManagers = (f: { from?: string; to?: string }) =>
  api.get<CoinManagersAnswer>(`${base}/coin-managers${buildQuery([['from', f.from], ['to', f.to]])}`)

export interface OversightRow {
  actor: ActorRef
  started: number
  handled: number
  decided: number
  approved: number
  flagged: number
  /** Lab attempts started or flagged: the flag-rate denominator and what makes an account a peer. */
  proctored: number
  lab_flagged: number
  /** Mystery completions verified and approved in one step; in neither decided nor approved. */
  verified: number
  flag_rate: number | null
  approval_rate: number | null
  outlier: string[]
}
export interface OversightAnswer {
  ok: true
  computed_at: string
  window: { from: string; to: string }
  minimum_volume: number
  medians: { flag_rate: number | null; approval_rate: number | null }
  results: OversightRow[]
}
export const getOversight = (f: { from?: string; to?: string }) =>
  api.get<OversightAnswer>(`${base}/oversight${buildQuery([['from', f.from], ['to', f.to]])}`)

export const INDICATOR_KINDS = [
  'refused_redemptions',
  'stall_concentration',
  'topup_velocity',
  'terminal_mismatch',
  'lookup_keys',
  'proctor_outliers',
] as const
export type IndicatorKind = (typeof INDICATOR_KINDS)[number]
export interface IndicatorResult {
  kind: IndicatorKind
  label: string
  period: 'day' | 'hour' | 'period'
  threshold: number
  default_threshold: number
  status: 'OK' | 'NOT_AVAILABLE'
  rows: Array<{
    unique_user_id: string | null
    stall: string | null
    period: string
    count: number
    /** proctor_outliers only: the staff account and what deviates. */
    actor?: ActorRef
    deviates?: string[]
  }>
}
export const getIndicators = (f: { kind?: IndicatorKind; threshold?: string; from?: string; to?: string }) =>
  api.get<{ ok: true; computed_at: string; defaults: Record<string, number>; results: IndicatorResult[] }>(
    `${base}/indicators${buildQuery([['kind', f.kind], ['threshold', f.threshold], ['from', f.from], ['to', f.to]])}`,
  )
