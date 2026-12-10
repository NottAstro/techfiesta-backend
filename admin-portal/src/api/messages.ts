import { ApiError } from './errors'

export type ErrorAction =
  | 'field' // show against an input (VALIDATION_FAILED, INVALID_CREDENTIALS)
  | 'session-ended' // go to /login with "Your session ended"
  | 'refetch-me' // re-fetch /me and route accordingly
  | 'clear-auth' // clear auth state
  | 'no-access' // in-page "no access"
  | 'rate-limited' // countdown, submit disabled
  | 'retry' // ErrorState with retry for GET requests
  | 'form' // form-level message

export interface ErrorPresentation {
  action: ErrorAction
  message: string
}

/** Plan section 6 table. Branches on `code` (and status for the 409 row), never on `message`, except for the
 *  generic fallback which shows the server's text. */
export function presentError(error: ApiError): ErrorPresentation {
  switch (error.code) {
    case 'AUTHENTICATION_REQUIRED':
      return { action: 'session-ended', message: 'Your session ended. Sign in again.' }
    case 'INVALID_CREDENTIALS':
      return { action: 'field', message: 'The ID or password is incorrect.' }
    case 'PASSWORD_SETUP_PENDING':
      return { action: 'form', message: 'Use the setup link emailed to you.' }
    case 'TEMPORARY_PASSWORD_EXPIRED':
      return { action: 'form', message: 'Ask an Admin for a new credential.' }
    case 'PASSWORD_CHANGE_REQUIRED':
      return { action: 'refetch-me', message: 'You must change your password first.' }
    case 'ACCOUNT_NOT_ACTIVE':
      return { action: 'clear-auth', message: 'This account is not active.' }
    case 'FORBIDDEN':
      return error.csrfFailure
        ? { action: 'form', message: 'Your session token was refreshed. Try again.' }
        : { action: 'no-access', message: 'You do not have access to this.' }
    case 'RATE_LIMITED':
      return { action: 'rate-limited', message: 'Too many attempts. Wait before trying again.' }
    case 'VALIDATION_FAILED':
      return { action: 'field', message: 'Check the highlighted fields.' }
    case 'SERVER_ERROR':
      return { action: 'retry', message: 'The server had a problem. Try again shortly.' }
    case 'NETWORK_ERROR':
      return { action: 'retry', message: 'Could not reach the server. Check your connection and try again.' }
    default:
      if (error.status === 409) return { action: 'form', message: error.message }
      if (error.status === 429) return { action: 'rate-limited', message: 'Too many attempts. Wait before trying again.' }
      if (error.status === 503) return { action: 'retry', message: 'The service is unavailable. Try again shortly.' }
      return { action: 'form', message: error.message }
  }
}
