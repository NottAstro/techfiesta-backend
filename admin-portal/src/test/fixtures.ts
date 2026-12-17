import type { EventRecord } from '../api/events'
import type { Account } from '../api/types'

// Shape source: backend/apps/accounts/serializers.py account_payload(). All values are obviously fake (A-10).
export function fakeAccount(overrides: Partial<Account> = {}): Account {
  return {
    unique_user_id: 'TF26-FAKE-0001',
    role: 'ADMIN',
    permissions: [],
    state: 'ACTIVE',
    security_state: 'NONE',
    participant_type: 'STAFF',
    name: 'Test Admin',
    email: 'admin@example.invalid',
    sap: null,
    phone: null,
    campus: null,
    institution: null,
    city: null,
    program: null,
    year: null,
    ...overrides,
  }
}

export const FAKE_PASSWORD = 'not-a-real-password'

// Shape source: backend/apps/festival/serializers.py config_payload() (29 integer settings plus the nullable ones). Fake values.
export function fakeConfig(overrides: Record<string, number | string | boolean | null> = {}) {
  return {
    otp_validity_minutes: 10,
    otp_max_failed_verifications: 5,
    otp_cooldown_minutes: 15,
    otp_requests_per_window: 3,
    otp_request_window_minutes: 60,
    setup_link_validity_hours: 48,
    temporary_password_validity_hours: 24,
    reset_token_validity_minutes: 15,
    session_inactivity_staff_minutes: 30,
    session_inactivity_participant_minutes: 120,
    login_failures_per_account: 5,
    login_failures_per_ip: 20,
    login_failure_window_minutes: 15,
    reset_requests_per_account: 3,
    reset_requests_per_ip: 10,
    reset_request_window_minutes: 60,
    signups_per_ip: 5,
    signup_window_minutes: 60,
    id_document_max_bytes: 5242880,
    public_reads_per_ip: 6000,
    public_image_reads_per_ip: 20000,
    public_read_window_minutes: 1,
    redemption_hold_expiry_minutes: 10,
    // Slice 4.12a: the redemption limits (the backend defaults).
    redemption_scans_per_participant: 60,
    redemption_starts_per_participant: 20,
    redemption_code_misses_per_stall: 30,
    redemption_limit_window_minutes: 10,
    accommodation_submissions_per_account: 10,
    accommodation_submission_window_minutes: 60,
    team_lookups_per_account: 100,
    team_lookup_window_minutes: 15,
    payment_pending_timeout_minutes: 30,
    // Slice 4.11a: the top-up limiter pair (backend defaults).
    topup_initiations_per_participant: 10,
    topup_initiation_window_minutes: 60,
    registration_hold_minutes: 20,
    announcement_emails_per_minute: 60,
    // Slice 4.9b: the three challenge settings (backend defaults).
    challenge_min_window_minutes: 60,
    challenge_daily_allowance: 1,
    challenge_reminder_minutes: 60,
    coin_expiry_at: null as string | null,
    // ED-C32: unset means challenges are not live.
    challenges_live_since: null as string | null,
    // Slice 4.4b (plan 11.3): the approval threshold, null by default.
    manual_adjustment_approval_threshold: null as number | null,
    // Slice 4.11a: nothing is seeded; null means unset (top-ups closed, no minimum, no cap).
    topup_coins_per_rupee: null as number | null,
    topup_min_amount_paise: null as number | null,
    topup_max_total_paise: null as number | null,
    topup_closed: false,
    topup_stock_guard_margin_coins: null,
    ...overrides,
  }
}

// Shape source: plan 4.1 section 5.4 (GET /api/admin/config). Fake values.
export function fakeFestival(over: Record<string, unknown> = {}, days = 4, version = 7) {
  const start = '2027-02-18'
  const config = {
    ...fakeConfig(),
    festival_start_date: days > 0 ? start : null,
    festival_end_date: days > 0 ? `2027-02-${17 + days}` : null,
    provisional_timings: true,
    festival_name: null,
    edition: null,
    theme: null,
    tagline: null,
    former_name: null,
    host: null,
    city: null,
    contact_email: null,
    social_links: [{ label: 'Instagram', url: 'https://example.test/tf' }],
    day_labels: Array.from({ length: days }, (_, i) => (i === 0 ? 'Opening' : null)),
    ...over,
  }
  return {
    ok: true,
    config,
    days: Array.from({ length: days }, (_, i) => ({ day: i + 1, date: `2027-02-${18 + i}`, label: (config.day_labels as Array<string | null>)[i] ?? null })),
    version,
  }
}

export const fakeCatalogItem = (id: number, name: string, over: Record<string, unknown> = {}) => ({
  id,
  name,
  display_order: id,
  is_active: true,
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
  ...over,
})

// Shape source: docs/phase-4/4.3-EVENTS-CP0-PLAN.md section 6.2 (the event representation). Fake values.
export function fakeEvent(over: Record<string, unknown> = {}): EventRecord {
  return {
    id: 12,
    ref: 'EV-7K3M9Q2D',
    slug: 'code-relay',
    title: 'Code Relay',
    exhibit: { id: 3, title: 'Tech Arena', slug: 'tech-arena' },
    category: { id: 2, name: 'Competition', is_active: true },
    organising_club: '',
    description: '',
    participation_mode: 'TEAM',
    min_team_size: 2,
    max_team_size: 4,
    fee_type: 'PAID',
    fee_amount: 20000,
    capacity_limit: 30,
    places_taken: 3,
    places_reserved: 1,
    places_remaining: 26,
    base_coin_reward: 50,
    winner_coin_reward: 200,
    registration_opens_at: '2027-02-01T10:00:00+05:30',
    registration_closes_at: '2027-02-14T23:59:00+05:30',
    roster_lock_at: '2027-02-15T23:59:00+05:30',
    state: 'PUBLISHED',
    first_published_at: '2027-01-20T12:00:00+05:30',
    archived_at: null,
    cancelled_at: null,
    cancel_reason: null,
    cancellation_completed_at: null,
    requires_sidequest_linkage: false,
    option_required: false,
    options: [],
    eligibility: { participant_types: ['NMIMS', 'EXTERNAL'], years: null, campus_ids: [], programmes: null, prior_event_ids: [] },
    slots: [{ id: 5, day: 1, date: '2027-02-18', start: '10:00', end: null, venue: 'Hall B', note: null }],
    staff: [{ assignment_id: 9, account_id: 41, name: 'Cora Coordinator', kind: 'EVENT_COORDINATOR', effective: true, email: 'cora@example.invalid' }],
    config_version: 3,
    version: 9,
    created_at: '2027-01-10T10:00:00+05:30',
    updated_at: '2027-01-20T12:00:00+05:30',
    ...over,
  } as EventRecord
}
