import { api } from './client'
import { buildQuery } from './query'
import type { Page } from './types'

// Slice 4.10 contract: docs/api/CONVENTIONS.md section 9j and backend/apps/predictions (serializers.py,
// service.py), Admin routes only (MANAGE_PREDICTIONS). A market is addressed by its public `PM-` reference; the
// event of a market is addressed by its internal id (`event_id`, I-8). Rates are two-decimal STRINGS, never
// numbers (OD-07). Every amount shown comes from the server.

export const MARKET_STATES = ['DRAFT', 'OPEN', 'CLOSED', 'SETTLED', 'VOIDED'] as const
export type MarketState = (typeof MARKET_STATES)[number]

export const MARKET_REF = /^PM-[0-9A-HJKMNP-TV-Z]{8}$/

export interface MarketEvent {
  /** The internal id, the value of `event_id` and of the `event` filter. */
  id: number
  ref: string
  title: string
  state: string
}

export interface MarketProgress {
  stakes: number
  active: number
}

export interface MarketOutcome {
  /** The 1-based position, the value of `winning_outcome`. */
  outcome: number
  label: string
  bonus_rate: string
  stakes: number
  participants: number
  total_staked: number
  if_wins: { winners: number; bonus_total: number }
}

export interface MarketResolution {
  kind: 'OUTCOME' | 'VOID'
  winning_outcome: number | null
  reason: string
  by: string | null
  at: string | null
}

export interface Market {
  id: string
  event: MarketEvent
  question: string
  description: string
  outcomes: MarketOutcome[]
  min_stake: number
  max_stake: number
  opens_at: string
  closes_at: string
  multiple_outcomes: boolean
  exclude_registered: boolean
  show_totals: boolean
  state: MarketState
  basis_version: number
  revision: number
  has_stakes: boolean
  progress: MarketProgress
  resolution: MarketResolution | null
  created_at: string
  opened_at: string | null
  closed_at: string | null
  completed_at: string | null
}

/** A list row (admin_row): enough to find a market and see how far its resolution has come. */
export interface MarketRow {
  id: string
  event: MarketEvent
  question: string
  state: MarketState
  opens_at: string
  closes_at: string
  revision: number
  progress: MarketProgress
  resolution: 'OUTCOME' | 'VOID' | null
}

export interface MarketWrite {
  ok: true
  market: Market
  replayed: boolean
  /** Present on a 202 (settle or void with stakes). */
  progress?: MarketProgress
}

export interface MarketFilters {
  state?: string
  event?: string
  unresolved?: boolean
  page?: number
  page_size?: number
}

export interface OutcomeInput {
  label: string
  bonus_rate: string
}

export interface MarketInput {
  event_id: number | string
  question: string
  description: string
  min_stake: number | string
  max_stake: number | string
  opens_at: string
  closes_at: string
  multiple_outcomes: boolean
  exclude_registered: boolean
  show_totals: boolean
  outcomes: OutcomeInput[]
}

/** PATCH: the changed fields, `revision`, and `reason` outside DRAFT. While OPEN `outcomes` is a list of
 *  `{outcome, bonus_rate}` (a rate change); in DRAFT it is the full `{label, bonus_rate}` list. */
export type MarketPatch = Partial<Omit<MarketInput, 'event_id' | 'outcomes'>> & {
  revision: number
  reason?: string
  outcomes?: Array<OutcomeInput | { outcome: number; bonus_rate: string }>
}

const base = '/admin/predictions/markets'
const at = (ref: string) => `${base}/${encodeURIComponent(ref)}`

export const listMarkets = (f: MarketFilters) =>
  api.get<Page<MarketRow>>(
    `${base}${buildQuery([
      ['state', f.state],
      ['event', f.event],
      ['unresolved', f.unresolved ? 'true' : undefined],
      ['page', f.page],
      ['page_size', f.page_size],
    ])}`,
  )

export const getMarket = async (ref: string): Promise<Market> => (await api.get<{ ok: true; market: Market }>(at(ref))).market

export const createMarket = (body: MarketInput) => api.post<MarketWrite>(base, body)
export const updateMarket = (ref: string, body: MarketPatch) => api.patch<MarketWrite>(at(ref), body)
export const openMarket = (ref: string, revision: number) => api.post<MarketWrite>(`${at(ref)}/open`, { revision })
export const closeMarket = (ref: string, revision: number, reason: string) => api.post<MarketWrite>(`${at(ref)}/close`, { revision, reason })
export const settleMarket = (ref: string, revision: number, winning_outcome: number, note: string) =>
  api.post<MarketWrite>(`${at(ref)}/settle`, note === '' ? { revision, winning_outcome } : { revision, winning_outcome, note })
export const voidMarket = (ref: string, revision: number, reason: string) => api.post<MarketWrite>(`${at(ref)}/void`, { revision, reason })
