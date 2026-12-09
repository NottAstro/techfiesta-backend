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

// Shape source: backend/apps/festival/serializers.py config_payload() (19 integer settings). Fake values.
export function fakeConfig(overrides: Record<string, number> = {}) {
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
    ...overrides,
  }
}
