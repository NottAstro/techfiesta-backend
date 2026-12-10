import { describe, expect, it } from 'vitest'
import { ApiError } from './errors'
import type { ErrorCode } from './errors'
import { presentError } from './messages'
import type { ErrorAction } from './messages'

function err(code: ErrorCode, status: number, extra: Partial<ConstructorParameters<typeof ApiError>[0]> = {}) {
  return new ApiError({ code, status, message: 'server text', ...extra })
}

// One row per branch of presentError (plan section 6).
const table: Array<[string, ApiError, ErrorAction, string | RegExp]> = [
  ['401 AUTHENTICATION_REQUIRED', err('AUTHENTICATION_REQUIRED', 401), 'session-ended', /session ended/i],
  ['401 INVALID_CREDENTIALS', err('INVALID_CREDENTIALS', 401), 'field', /incorrect/i],
  ['401 PASSWORD_SETUP_PENDING', err('PASSWORD_SETUP_PENDING', 401), 'form', 'Use the setup link emailed to you.'],
  ['401 TEMPORARY_PASSWORD_EXPIRED', err('TEMPORARY_PASSWORD_EXPIRED', 401), 'form', 'Ask an Admin for a new credential.'],
  ['403 PASSWORD_CHANGE_REQUIRED', err('PASSWORD_CHANGE_REQUIRED', 403), 'refetch-me', /change your password/i],
  ['403 ACCOUNT_NOT_ACTIVE', err('ACCOUNT_NOT_ACTIVE', 403), 'clear-auth', /not active/i],
  ['403 FORBIDDEN', err('FORBIDDEN', 403), 'no-access', /do not have access/i],
  ['403 FORBIDDEN (CSRF)', err('FORBIDDEN', 403, { csrfFailure: true }), 'form', /Try again/],
  ['429 RATE_LIMITED', err('RATE_LIMITED', 429, { retryAfter: 5 }), 'rate-limited', /Too many/],
  ['400 VALIDATION_FAILED', err('VALIDATION_FAILED', 400), 'field', /highlighted/],
  ['500 SERVER_ERROR', err('SERVER_ERROR', 500), 'retry', /server had a problem/i],
  ['NETWORK_ERROR', err('NETWORK_ERROR', 0), 'retry', /Could not reach/],
  ['409 other code', err('CHECKOUT_BLOCKED', 409), 'form', 'server text'],
  ['429 other code', err('UNKNOWN_ERROR', 429), 'rate-limited', /Too many/],
  ['503 other code', err('UNKNOWN_ERROR', 503), 'retry', /unavailable/i],
  ['fallback', err('NOT_FOUND', 404), 'form', 'server text'],
]

describe('presentError', () => {
  it.each(table)('%s', (_name, error, action, message) => {
    const shown = presentError(error)
    expect(shown.action).toBe(action)
    if (typeof message === 'string') expect(shown.message).toBe(message)
    else expect(shown.message).toMatch(message)
  })
})
