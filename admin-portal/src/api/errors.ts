// Mirrors backend/apps/core/errors.py (ErrorCode). A drift test (errors.test.ts) compares the two.
export const BACKEND_ERROR_CODES = [
  'VALIDATION_FAILED',
  'ACCOUNT_NOT_ACTIVE',
  'OTP_INVALID',
  'OTP_EXPIRED',
  'OTP_PURPOSE_MISMATCH',
  'PASSWORD_MISMATCH',
  'RESET_TOKEN_INVALID',
  'RESET_TOKEN_EXPIRED',
  'PASSWORD_CHANGE_REQUIRED',
  'PASSWORD_SETUP_PENDING',
  'SETUP_TOKEN_INVALID',
  'SETUP_TOKEN_EXPIRED',
  'TEMPORARY_PASSWORD_EXPIRED',
  'APPROVAL_PENDING',
  'APPROVAL_REJECTED',
  'DUPLICATE_REGISTRATION',
  'EVENT_FULL',
  'CHECKOUT_BLOCKED',
  'RESERVATION_EXPIRED',
  'ORDER_ALREADY_PAID',
  'REGISTRATION_CLOSED',
  'ELIGIBILITY_FAILED',
  'TEAM_SIZE_INVALID',
  'MEMBER_NOT_FOUND',
  'MEMBER_NOT_ACTIVE',
  'MEMBER_ALREADY_ON_TEAM',
  'TEAM_TYPE_MISMATCH',
  'ROSTER_LOCKED',
  'NOT_TEAM_LEADER',
  'PAYMENT_REQUIRED',
  'PAYMENT_NOT_CONFIRMED',
  'INSUFFICIENT_COINS',
  'COIN_SPENDING_CLOSED',
  'OUT_OF_STOCK',
  'VENDOR_SUSPENDED',
  'ATTEMPT_LIMIT_REACHED',
  'OUTSIDE_OPERATING_WINDOW',
  'TERMINAL_MISMATCH',
  'DUPLICATE_SUBMISSION',
  'CHALLENGE_DEADLINE_PASSED',
  'CHALLENGE_ALREADY_RESOLVED',
  'MARKET_CLOSED',
  'STAKE_LIMIT_EXCEEDED',
  'ALREADY_ACCOMMODATED',
  'GENDER_MIX_NOT_ALLOWED',
  'FORBIDDEN',
  'RATE_LIMITED',
  'NOT_FOUND',
  'METHOD_NOT_ALLOWED',
  'AUTHENTICATION_REQUIRED',
  'SERVER_ERROR',
  'INVALID_CREDENTIALS',
] as const

export type BackendErrorCode = (typeof BACKEND_ERROR_CODES)[number]

/** Codes only the client produces: no usable envelope (network failure, non-JSON, 502) or an unlisted code. */
export type ClientErrorCode = 'NETWORK_ERROR' | 'UNKNOWN_ERROR'

export type ErrorCode = BackendErrorCode | ClientErrorCode

const KNOWN = new Set<string>(BACKEND_ERROR_CODES)

export function isBackendErrorCode(value: unknown): value is BackendErrorCode {
  return typeof value === 'string' && KNOWN.has(value)
}

export interface ApiBlocker {
  kind: string
  count: number
  message: string
  refs: string[]
  link: string | null
}

export interface ApiErrorInit {
  status: number
  code: ErrorCode
  message: string
  errors?: Record<string, string>
  blockers?: ApiBlocker[]
  retryAfter?: number
  csrfFailure?: boolean
}

export class ApiError extends Error {
  readonly status: number
  readonly code: ErrorCode
  readonly errors: Record<string, string>
  /** Blocker records attached to a 409/400 BLOCKED or PLACEMENT_NOT_LIVE refusal, when present. */
  readonly blockers: ApiBlocker[] | undefined
  /** Seconds from a Retry-After header, when the response carried one. */
  readonly retryAfter: number | undefined
  /** True for a 403 that Django refused on CSRF grounds (A-11). */
  readonly csrfFailure: boolean

  constructor(init: ApiErrorInit) {
    super(init.message)
    this.name = 'ApiError'
    this.status = init.status
    this.code = init.code
    this.errors = init.errors ?? {}
    this.blockers = init.blockers
    this.retryAfter = init.retryAfter
    this.csrfFailure = init.csrfFailure ?? false
  }
}
