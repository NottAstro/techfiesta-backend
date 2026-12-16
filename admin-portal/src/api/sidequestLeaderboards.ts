import { api } from './client'

// Slice 4.8d contract: docs/api/CONVENTIONS.md section 9aa and backend/apps/sidequest/leaderboard_views.py.

export type BoardScope = 'PER_TIER' | 'COMBINED'
export type TieBreaker = 'EARLIER_COMPLETION' | 'SHARED_RANK'
export type TiePayout = 'SHARE' | 'DUPLICATE'

export interface LeaderboardAmendment {
  kind: string
  attempt_ref: string
  entry_ref?: string
  reversal_request_ref?: string | null
  flag_ref?: string
  recorded_at?: string | null
}

export interface BoardEntry {
  rank: number
  tied_count: number
  attempt_ref: string
  display_name: string
  accuracy: string
  time_taken_ms: number
  completed_at: string
  reward_coins: number
  amended?: boolean
  amendments?: LeaderboardAmendment[]
  state?: string
  provisional?: boolean
  participant_ref?: string
  participant_name?: string
  reward_entry_ref?: string | null
}

export interface LeaderboardBoard {
  activity_id: number
  activity_title: string
  scope: BoardScope
  tier_id: number | null
  tier_code: string | null
  tier_label: string | null
  config_version: number
  entry_count: number
  entries: BoardEntry[]
  provisional_entries?: BoardEntry[]
  amendments: LeaderboardAmendment[]
}

export interface StaffLeaderboardsResponse {
  day: number
  name_display: 'NONE' | 'FIRST_NAME_INITIAL'
  settled: boolean
  settlement: {
    ref: string
    mode: 'MANUAL' | 'AUTO'
    settled_at: string
    standing_count: number
    payout_count: number
    payout_coins: number
  } | null
  boards: LeaderboardBoard[]
  late_results?: Array<{
    kind: string
    attempt_ref: string
    activity_id: number
    tier_id: number | null
    state: string
    recorded_at: string | null
  }>
}

export interface RankReward {
  rank: number
  coins: number
}

export interface LeaderboardConfigItem {
  id: number
  ref: string
  scope: BoardScope
  activity_id: number
  activity_title: string
  tier_id: number | null
  tier_code: string | null
  tier_label: string | null
  prizes_enabled: boolean
  rewarded_ranks: number
  rewards: RankReward[]
  tie_breaker: TieBreaker
  tie_payout: TiePayout
  min_participation: number
  settlement_local_time: string | null
  version: number
  updated_at: string | null
}

export interface UnconfiguredTier {
  activity_id: number
  activity_title: string
  tier_id: number
  tier_code: string
  tier_label: string
}

export interface DaySettlementPreview {
  day: number
  settled: boolean
  settlement_ref: string | null
  can_settle: boolean
  blockers: {
    unresolved_flags: string[]
    flagged_attempts: string[]
    unreviewed_submitted: string[]
    recent_incomplete: string[]
    excluded_incomplete: string[]
    held: string[]
  }
  totals: {
    standings: number
    payout_count: number
    payout_coins: number
  }
  boards: Array<{
    activity_id: number
    activity_title: string
    scope: BoardScope
    tier_id: number | null
    tier_code: string | null
    config_version: number
    entry_count: number
    payout_count: number
    payout_coins: number
  }>
}

export interface DayAmendmentItem extends LeaderboardAmendment {
  activity_id: number
  activity_title: string
  scope: BoardScope
  tier_code: string | null
  rank: number | null
}

export function getStaffLeaderboards(day: number) {
  return api.get<StaffLeaderboardsResponse>(`/staff/sidequest/leaderboards?day=${day}`)
}

export function listLeaderboardConfigs() {
  return api.get<{ configs: LeaderboardConfigItem[]; unconfigured_tiers: UnconfiguredTier[] }>(
    '/admin/sidequest/leaderboards/config',
  )
}

export function saveLeaderboardConfig(payload: {
  activity_id: number
  scope: BoardScope
  tier_id: number | null
  prizes_enabled: boolean
  rewards: RankReward[]
  tie_breaker: TieBreaker
  tie_payout: TiePayout
  min_participation: number
  settlement_local_time: string | null
  reason: string
  version: number | null
  day?: number
}) {
  return api.put<{ config: LeaderboardConfigItem }>('/admin/sidequest/leaderboards/config/save', payload)
}

export function getDaySettlementPreview(day: number) {
  return api.get<{ preview: DaySettlementPreview }>(`/staff/sidequest/days/${day}/settlement`)
}

export function settleDay(day: number, body: { confirm_total: number; reason?: string }) {
  return api.post<{
    settlement: {
      ref: string
      day: number
      mode: 'MANUAL' | 'AUTO'
      settled_at: string
      standing_count: number
      payout_count: number
      payout_coins: number
      replayed: boolean
      excluded_incomplete: string[]
    }
  }>(`/staff/sidequest/days/${day}/settle`, body)
}

export function getDayAmendments(day: number) {
  return api.get<{ day: number; settled: boolean; settlement_ref: string | null; amendments: DayAmendmentItem[] }>(
    `/staff/sidequest/days/${day}/amendments`,
  )
}
