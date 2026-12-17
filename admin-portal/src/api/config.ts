import { api } from './client'

// Owner-accepted contract (Task 4, SD-35..SD-46). Source: backend/apps/festival/{serializers,views}.py and
// docs/api/CONVENTIONS.md 7.

export const SETTING_KEYS = [
  'otp_validity_minutes',
  'otp_max_failed_verifications',
  'otp_cooldown_minutes',
  'otp_requests_per_window',
  'otp_request_window_minutes',
  'setup_link_validity_hours',
  'temporary_password_validity_hours',
  'reset_token_validity_minutes',
  'session_inactivity_staff_minutes',
  'session_inactivity_participant_minutes',
  'login_failures_per_account',
  'login_failures_per_ip',
  'login_failure_window_minutes',
  'reset_requests_per_account',
  'reset_requests_per_ip',
  'reset_request_window_minutes',
  'signups_per_ip',
  'signup_window_minutes',
  'id_document_max_bytes',
  // Slice 4.2a (CS-9, review M-4): the public-site read limits.
  'public_reads_per_ip',
  'public_image_reads_per_ip',
  'public_read_window_minutes',
  // Slice 4.4a (plan 4.4 LG-13): the redemption hold expiry joins SETTING_FIELDS (22 -> 23).
  'redemption_hold_expiry_minutes',
  // Slice 4.6a1 (plan CK-13): how long places stay reserved for an unpaid order (29 settings in all).
  'registration_hold_minutes',
  // Slice 4.13a (plan AC-16): the accommodation submission limit per account and its window (29 -> 31).
  'accommodation_submissions_per_account',
  'accommodation_submission_window_minutes',
  // Slice 4.6c1 (plan TM-9, NFR-SEC-10): the team-member lookup budget per account and its window (31 -> 33).
  'team_lookups_per_account',
  'team_lookup_window_minutes',
  // Slice 4.12a (adoption H-2): the three fail-closed redemption limits and their window (23 -> 27).
  'redemption_scans_per_participant',
  'redemption_starts_per_participant',
  'redemption_code_misses_per_stall',
  'redemption_limit_window_minutes',
  // Slice 4.5 (plan PY-18): how long a started payment may stay unconfirmed (23 -> 24).
  'payment_pending_timeout_minutes',
  // Slice 4.11a (plan TU-15): the top-up initiation limit per participant and its window (28 -> 30).
  'topup_initiations_per_participant',
  'topup_initiation_window_minutes',
  // Slice 4.7b1 (plan AN-9): announcement emails queued per minute, 1 to 100 (24 -> 25).
  'announcement_emails_per_minute',
  // Slice 4.9b (ED-14, FR-CHL-14): the challenge minimum window, daily allowance and reminder lead.
  'challenge_min_window_minutes',
  'challenge_daily_allowance',
  'challenge_reminder_minutes',
] as const

export type SettingKey = (typeof SETTING_KEYS)[number]
export type Settings = Record<SettingKey, number>

/** Slice 4.4a (plan 4.4 LG-13, section 7): the one non-integer setting, in its own tuple on the backend
 *  (COIN_SETTING_FIELDS). ISO 8601 with an offset, or null for "no expiry". */
export const COIN_SETTING_KEYS = [
  'coin_expiry_at',
  'manual_adjustment_approval_threshold',
  'topup_coins_per_rupee',
  'topup_min_amount_paise',
  'topup_max_total_paise',
  'topup_closed',
  'topup_stock_guard_margin_coins',
] as const
export interface CoinSettings {
  coin_expiry_at: string | null
  /** Slice 4.4b (plan 3.4, AJ-15): whole coins 0 to 1,000,000,000, or null (every Coin Manager adjustment waits). */
  manual_adjustment_approval_threshold: number | null
  /** Slice 4.11a (plan TU-4, FR-TOP-1 to 3): whole coins per rupee, 1 to 10,000, or null (top-ups are closed). */
  topup_coins_per_rupee: number | null
  /** Slice 4.11a (TU-6): whole rupees in paise (100 to 1,000,000,000, a multiple of 100), or null (no minimum). */
  topup_min_amount_paise: number | null
  /** Slice 4.11a (TU-6): the same, the most one participant may buy in total, or null (no limit). */
  topup_max_total_paise: number | null
  /** Slice 4.11b2 (FR-TOP-6c): the Admin's manual close. The rate is kept. */
  topup_closed: boolean
  /** Slice 4.11b2 (FR-TOP-6b): the stock guard's margin, whole coins 0 to 1,000,000,000, or null (the guard is off). */
  topup_stock_guard_margin_coins: number | null
}
/** Slice 4.15b (PG-5): how long personal data is kept after the close-out, in days (1 to 3,650), or null
 *  (unset: every purge is refused). PRIVACY_SETTING_FIELDS on the backend. */
export interface PrivacySettings {
  personal_data_retention_days: number | null
}
/** ED-C32 (backend CHALLENGE_SETTING_FIELDS). ISO 8601 with an offset, or null: challenges are not live. */
export const CHALLENGE_SETTING_KEYS = ['challenges_live_since'] as const
export interface ChallengeSettings {
  /** No challenge is issued while null, or for an approval before it. The server refuses a new value more
   *  than 5 minutes in the past. */
  challenges_live_since: string | null
}
export type ConfigValues = Settings & CoinSettings & PrivacySettings & ChallengeSettings

export interface ConfigResponse {
  ok: true
  config: ConfigValues
  version: number
}

/** Slice 4.11b2 (FR-TOP-6b): why top-ups are closed, for an Admin, with the stock guard's figures. */
export interface TopupAvailability {
  ok: true
  topups: {
    open: boolean
    closed_reason: string | null
    stock_guard: { margin_coins: number | null; spendable_coins: number; stock_value_coins: number }
  }
}
export const getTopupAvailability = () => api.get<TopupAvailability>('/admin/topups/availability')

export const getConfig = () => api.get<ConfigResponse>('/admin/config')

/** `version` is the one that was loaded; `changes` holds only the keys that differ. */
export const patchConfig = (version: number, reason: string, changes: Partial<ConfigValues>) =>
  api.patch<ConfigResponse>('/admin/config', { version, reason, ...changes })
