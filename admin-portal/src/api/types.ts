// Shapes of backend payloads. Source: backend/apps/accounts/serializers.py (account_payload) and
// backend/apps/access/selectors.py (permission_entries).
export type Role =
  | 'ADMIN'
  | 'COIN_MANAGER'
  | 'SIDEQUEST_MANAGER'
  | 'EVENT_COORDINATOR'
  | 'VOLUNTEER'
  | 'VENDOR'
  | 'PARTICIPANT'

export type AccountState = 'PENDING_OTP' | 'PENDING_APPROVAL' | 'ACTIVE' | 'REJECTED' | 'SUSPENDED'

export type SecurityState =
  | 'NONE'
  | 'PENDING_PASSWORD_SETUP'
  | 'MUST_CHANGE_PASSWORD'
  | 'FORCE_PASSWORD_RESET'

export interface PermissionEntry {
  permission: string
  expires_at: string | null
}

export interface Account {
  unique_user_id: string
  role: Role
  permissions: PermissionEntry[]
  state: AccountState
  security_state: SecurityState
  participant_type: string | null
  name: string
  email: string | null
  sap: string | null
  phone: string | null
  campus: string | null
  institution: string | null
  city: string | null
  program: string | null
  year: string | null
}

export interface AccountResponse {
  ok: true
  account: Account
}

export interface OkResponse {
  ok: true
}

export interface Page<T> {
  ok: true
  count: number
  next: string | null
  previous: string | null
  results: T[]
}
