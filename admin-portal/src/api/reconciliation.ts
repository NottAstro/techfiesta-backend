import { api, download } from './client'
import { buildQuery } from './query'
import type { Page } from './types'

// Slice 4.14b1 contract: docs/api/CONVENTIONS.md section 9u and backend/apps/reconciliation. Admin routes only
// (MANAGE_RECONCILIATION; exports need EXPORT_FESTIVAL_DATA). A refusal's plan name is `detail_code` on a 409.

export const FLOWS = ['REGISTRATION', 'TOPUP', 'ACCOMMODATION'] as const
export type Flow = (typeof FLOWS)[number]
export type RunState = 'QUEUED' | 'RUNNING' | 'DONE' | 'FAILED'
export const DISPOSITIONS = ['RESOLVED_OUTSIDE', 'REFUND_OUTSIDE_SYSTEM', 'ACCEPTED_LOSS', 'EXPLAINED'] as const
export type Disposition = (typeof DISPOSITIONS)[number]
export type CheckStatus = 'PASS' | 'FAIL' | 'NOT_BUILT' | 'STALE'
export const CLOSE_PHRASE = 'CLOSE RECONCILIATION'
export const REOPEN_PHRASE = 'REOPEN RECONCILIATION'
export const EXPORT_KINDS = ['registrations', 'participants', 'payments', 'ledger', 'predictions', 'attendance', 'attempts', 'challenges'] as const
export type ExportKind = (typeof EXPORT_KINDS)[number]

export interface Run {
  ref: string
  flow: Flow
  scope: 'FULL' | 'WINDOW'
  state: RunState
  since: string | null
  until: string | null
  counts: { by_class?: Record<string, number>; total?: number; refetch_capped?: boolean; hours?: number }
  error_code: string | null
  requested_by: string
  requested_at: string
  started_at: string | null
  finished_at: string | null
  current: boolean
}

export interface Acknowledgement {
  subject_key: string
  disposition: Disposition
  created_at: string
  note: number
}

export interface RunItem {
  class: string
  subject_key: string
  payment: string | null
  gateway_order_id: string | null
  gateway_payment_id: string | null
  system_amount_paise: number | null
  gateway_amount_paise: number | null
  acknowledgement: Acknowledgement | null
}

export interface Summary {
  flows: Record<Flow, { latest_run: Run | null; last_completed_run: string | null; unacknowledged: number }>
  orders: Record<string, { findings: number; unacknowledged: number }>
  shortfalls: { entries: number; coins: number; unacknowledged: number }
  closeout: { state: 'OPEN' | 'CLOSED'; closed_at: string | null; integrity_ok: boolean }
}

export interface OrderFinding {
  check: string
  order: string
  order_state: string
  total_paise: number
  gateway_amount_paise: number | null
  subject_key: string
  label: string
  acknowledgement: Acknowledgement | null
}

export interface Shortfall {
  entry: string
  type: string
  participant: string
  amount: number
  shortfall: number
  reversed_entry: string | null
  created_at: string
  subject_key: string
  acknowledgement: Acknowledgement | null
}

export interface VendorDivergence {
  subject_key: string
  class: string
  stall: string | null
  item: string | null
  entry: string | null
  flags: string[]
  coins_net: number | null
  expected_coins: number | null
  difference_coins: number | null
  units_dispensed: number | null
  acknowledgement: Acknowledgement | null
}

export interface Check {
  id: string
  title: string
  status: CheckStatus
  code: string
  note: string
  counts: Record<string, number>
  refs: string[]
  detail: Record<string, string>
  acknowledgeable: boolean
  sub_slice: string
}

export interface Preview {
  ok: true
  report: { computed_at: string; counts: Record<string, number> }
  report_sha256: string
  checks: Check[]
  can_close: boolean
}

export interface CloseoutEvent {
  seq: number
  kind: 'CLOSED' | 'REOPENED'
  actor: string
  reason: string
  report_sha256: string | null
  created_at: string | null
}

export interface DriftItem {
  kind: string
  id: string
  was?: string | null
  now?: string
  count?: number
  acknowledged: boolean
}

export interface CloseoutState {
  ok: true
  state: 'OPEN' | 'CLOSED'
  closed_at: string | null
  integrity_ok: boolean
  events: CloseoutEvent[]
  drift: DriftItem[]
  required_checks: { id: string; title: string; sub_slice: string }[]
}

const base = '/admin/reconciliation'
const keyed = (key: string) => ({ 'Idempotency-Key': key })

export const getSummary = async () => (await api.get<{ ok: true } & Summary>(`${base}/summary`)) as Summary
export const startRun = (flow: Flow) => api.post<{ ok: true; run: Run }>(`${base}/runs`, { flow, scope: 'FULL' })
export const getRun = (ref: string, page: number) =>
  api.get<Page<RunItem> & { run: Run }>(`${base}/runs/${encodeURIComponent(ref)}${buildQuery([['page', page]])}`)
export const getOrders = (after?: string) =>
  api.get<{ ok: true; results: OrderFinding[]; next: string | null }>(`${base}/orders${buildQuery([['after', after]])}`)
export const getShortfalls = (after?: string) =>
  api.get<{ ok: true; results: Shortfall[]; next: string | null; entries: number; coins: number }>(
    `${base}/shortfalls${buildQuery([['after', after]])}`,
  )
export const getVendors = (after?: string) =>
  api.get<{ ok: true; results: VendorDivergence[]; next: string | null }>(`${base}/vendors${buildQuery([['after', after]])}`)
export const applyMissed = (paymentRef: string, reason: string, key: string) =>
  api.post<{ ok: true; payment: string; outcome: string | null }>(
    `${base}/payments/${encodeURIComponent(paymentRef)}/apply`,
    { reason },
    keyed(key),
  )
export const acknowledge = (subjectKey: string, disposition: Disposition, reason: string, key: string) =>
  api.post<{ ok: true; acknowledgement: Acknowledgement }>(
    `${base}/acknowledgements`,
    { subject_key: subjectKey, disposition, reason },
    keyed(key),
  )
export const previewCloseout = () => api.post<Preview>(`${base}/closeout/preview`, {})
export const closeReconciliation = (reason: string, confirm: string, sha: string, key: string) =>
  api.post<{ ok: true; event: CloseoutEvent }>(
    `${base}/closeout/close`,
    { reason, confirm, report_sha256: sha },
    keyed(key),
  )
export const reopenReconciliation = (reason: string, confirm: string, key: string) =>
  api.post<{ ok: true; event: CloseoutEvent }>(`${base}/closeout/reopen`, { reason, confirm }, keyed(key))
export const getCloseout = () => api.get<CloseoutState>(`${base}/closeout`)

// `closeout_report` is downloaded from the Close-out screen (one stored report), not from the Exports screen.
export const exportFile = (kind: ExportKind | 'closeout_report', params: [string, string | undefined][]) =>
  download(`/admin/exports/${kind}${buildQuery(params)}`)

export const newKey = () => crypto.randomUUID().replace(/-/g, '')
export const rupees = (paise: number | null) => (paise === null ? '—' : `₹${(paise / 100).toLocaleString('en-IN', { minimumFractionDigits: 2 })}`)
