import { api } from './client'
import { buildQuery, pathId } from './query'
import type { AccountState, Page, Role, SecurityState } from './types'

// SUBJECT TO CP-Z: the Admin accounts contract (Task 10, decisions SD-70..SD-87) is not yet ratified by the
// owner. Source: backend/apps/accounts/serializers.py (account_summary) and docs/api/CONVENTIONS.md 8, 8.1.

export interface AccountSummary {
  id: number
  name: string
  email: string | null
  phone: string | null
  role: Role
  participant_type: string | null
  state: AccountState
  security_state: SecurityState
  unique_user_id: string | null
  created_at: string
  /** Server-computed: true on the actor's own row (SD-97, SD-104). */
  is_self: boolean
}

export type StaffRole = Exclude<Role, 'PARTICIPANT'>
export type Mechanism = 'SETUP_LINK' | 'TEMPORARY_PASSWORD'

export interface AccountListQuery {
  role?: string
  state?: string
  q?: string
  page?: number
  page_size?: number
}

/** Only the five accepted parameters, each once (the backend refuses nothing here, but the client never sends
 *  unknown or repeated parameters). */
export const accountsQuery = (query: AccountListQuery) =>
  buildQuery([
    ['role', query.role],
    ['state', query.state],
    ['q', query.q?.trim()],
    ['page', query.page],
    ['page_size', query.page_size],
  ])

export const listAccounts = (query: AccountListQuery) =>
  api.get<Page<AccountSummary>>(`/admin/accounts${accountsQuery(query)}`)

export interface CreateAccountBody {
  name: string
  email: string
  role: StaffRole
  phone?: string
}

export const createAccount = (body: CreateAccountBody) =>
  api.post<{ ok: true; account: AccountSummary }>('/admin/accounts', body)

export const suspendAccount = (id: number, reason: string) =>
  api.post<{ ok: true; account: AccountSummary }>(`/admin/accounts/${pathId(id)}/suspend`, { reason })

export const reinstateAccount = (id: number, reason: string) =>
  api.post<{ ok: true; account: AccountSummary }>(`/admin/accounts/${pathId(id)}/reinstate`, { reason })

export const changeRole = (id: number, role: StaffRole, reason: string) =>
  api.post<{ ok: true; account: AccountSummary }>(`/admin/accounts/${pathId(id)}/role`, { role, reason })

/** SETUP_LINK has `expires_at: null` and `validity_hours` (SD-68). TEMPORARY_PASSWORD carries the value once. */
export type CredentialResult =
  | { ok: true; mechanism: 'SETUP_LINK'; expires_at: string | null; validity_hours: number }
  | { ok: true; mechanism: 'TEMPORARY_PASSWORD'; expires_at: string | null; temporary_password: string }

export const issueCredential = (id: number, mechanism: Mechanism) =>
  api.post<CredentialResult>(`/admin/accounts/${pathId(id)}/credential-setup`, { mechanism })

/** The response carries only `{id, security_state}`, so callers merge it into the row. */
export const forcePasswordReset = (id: number, reason: string) =>
  api.post<{ ok: true; account: { id: number; security_state: SecurityState } }>(
    `/admin/accounts/${pathId(id)}/force-password-reset`,
    { reason },
  )

export type IdentityDocument = 'NMIMS_ID_CARD' | 'GOVERNMENT_PHOTO_ID'

export interface RestoreAccountBody {
  email: string
  identity_document: IdentityDocument
  reason: string
}

/** ED-C4: restores a taken-over participant account. No password, code or token comes back. */
export const restoreAccount = (id: number, body: RestoreAccountBody) =>
  api.post<{ ok: true; account: AccountSummary }>(`/admin/accounts/${pathId(id)}/recover`, body)

/** N-8 staff lookup for grantors (Admin, SideQuest Manager, Event Coordinator). `q` is 2 to 100 characters. */
export interface LookupResult {
  id: number
  name: string
  role: Role
  email: string
}

export interface LookupResponse {
  ok: true
  results: LookupResult[]
  truncated: boolean
}

export const lookupAccounts = (q: string) =>
  api.get<LookupResponse>(`/admin/accounts/lookup${buildQuery([['q', q]])}`)
