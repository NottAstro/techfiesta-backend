import { ApiError, isBackendErrorCode } from './errors'
import type { ApiBlocker } from './errors'

export const API_BASE = '/api'
/** The CSRF cookie name (Django default). One constant: Phase 7 must not set CSRF_COOKIE_HTTPONLY or
 *  CSRF_USE_SESSIONS without changing this client (A-11). */
export const CSRF_COOKIE_NAME = 'csrftoken'
export const CSRF_HEADER_NAME = 'X-CSRFToken'

/** The exact text of the backend's CSRF refusal (backend/apps/accounts/authentication.py CSRF_FAILED and
 *  backend/apps/core/views.py). A text drift test (client.test.ts) checks it. */
export const CSRF_FAILURE_MESSAGE = 'CSRF verification failed.'

const UNSAFE_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE'])

export type HttpMethod = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'

/** Read the CSRF token fresh from document.cookie. Never cached: login rotates it. */
export function readCsrfToken(): string | null {
  for (const part of document.cookie.split(';')) {
    const trimmed = part.trim()
    const eq = trimmed.indexOf('=')
    if (eq === -1) continue
    if (trimmed.slice(0, eq) === CSRF_COOKIE_NAME) {
      try {
        return decodeURIComponent(trimmed.slice(eq + 1))
      } catch {
        return null
      }
    }
  }
  return null
}

type Observer = (error: ApiError, path: string) => void
let observer: Observer | null = null

/** AuthProvider registers here to react to session-level errors (401, ACCOUNT_NOT_ACTIVE, ...). */
export function setApiErrorObserver(fn: Observer | null): void {
  observer = fn
}

function networkError(status: number): ApiError {
  return new ApiError({
    status,
    code: 'NETWORK_ERROR',
    message: 'Could not reach the server. Check your connection and try again.',
  })
}

function parseRetryAfter(header: string | null): number | undefined {
  if (header === null) return undefined
  const seconds = Number.parseInt(header, 10)
  return Number.isFinite(seconds) && seconds >= 0 ? seconds : undefined
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

/** Optional fetch settings for one call (M-5: an audited read is sent with `cache: 'no-store'`). Other calls pass none. */
export interface CallInit {
  cache?: RequestCache
}

async function send<T>(method: HttpMethod, path: string, body?: unknown, extraHeaders?: Readonly<Record<string, string>>, init?: CallInit): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (UNSAFE_METHODS.has(method)) {
    let token = readCsrfToken()
    if (token === null) {
      // No cookie yet: GET /me sets it (the response itself may be a 401, which is fine).
      try {
        await send<unknown>('GET', '/auth/me')
      } catch {
        /* only the cookie matters */
      }
      token = readCsrfToken()
    }
    if (token !== null) headers[CSRF_HEADER_NAME] = token
  }
  let payload: string | FormData | undefined
  if (body instanceof FormData) {
    // Multipart: the browser sets the Content-Type (with its boundary), so it is never set here.
    payload = body
  } else if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }
  // Slice 4.4b (plan 12): an optional per-call header (Idempotency-Key). It never overrides the CSRF or content headers.
  for (const [name, value] of Object.entries(extraHeaders ?? {})) if (!(name in headers)) headers[name] = value

  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method,
      headers,
      body: payload,
      credentials: 'same-origin',
      ...(init?.cache === undefined ? {} : { cache: init.cache }),
    })
  } catch {
    throw networkError(0)
  }

  if (response.status === 502) throw networkError(502)

  let parsed: unknown
  try {
    parsed = JSON.parse(await response.text())
  } catch {
    throw networkError(response.status)
  }
  if (!isRecord(parsed)) throw networkError(response.status)

  if (response.ok && parsed.ok === true) return parsed as T

  throw envelopeError(response, parsed)
}

/** Parse top-level `blockers` on a refusal envelope (results / lifecycle blocker refusals). */
function parseBlockers(raw: unknown): ApiBlocker[] | undefined {
  if (!Array.isArray(raw)) return undefined
  const out: ApiBlocker[] = []
  for (const item of raw) {
    if (!isRecord(item)) continue
    if (typeof item.kind !== 'string' || typeof item.count !== 'number' || typeof item.message !== 'string') continue
    const refs = Array.isArray(item.refs) ? item.refs.filter((r): r is string => typeof r === 'string') : []
    const link = typeof item.link === 'string' ? item.link : null
    out.push({ kind: item.kind, count: item.count, message: item.message, refs, link })
  }
  return out
}

/** Turn a non-success response whose body parsed as JSON into the typed error. */
function envelopeError(response: Response, parsed: Record<string, unknown>): ApiError {
  if (parsed.ok !== false) return networkError(response.status)

  const rawCode = parsed.code
  const message = typeof parsed.message === 'string' ? parsed.message : 'Something went wrong.'
  const errors: Record<string, string> = {}
  if (isRecord(parsed.errors)) {
    for (const [key, value] of Object.entries(parsed.errors)) {
      if (typeof value === 'string') errors[key] = value
    }
  }
  const blockers = parseBlockers(parsed.blockers)
  const csrfFailure =
    response.status === 403 && rawCode === 'FORBIDDEN' && message === CSRF_FAILURE_MESSAGE
  return new ApiError({
    status: response.status,
    code: isBackendErrorCode(rawCode) ? rawCode : 'UNKNOWN_ERROR',
    message,
    errors,
    ...(blockers === undefined ? {} : { blockers }),
    retryAfter: parseRetryAfter(response.headers.get('Retry-After')),
    csrfFailure,
  })
}

/** A file fetched as a blob. `contentType` is the response's media type without parameters, lower-cased. */
export interface Download {
  blob: Blob
  contentType: string
}

/** GET a non-JSON file (ID document, audit export). A failure still arrives as the JSON error envelope, so
 *  it is parsed into the same typed ApiError. Safe method: no CSRF header, no retry. */
export async function download(path: string): Promise<Download> {
  try {
    let response: Response
    try {
      response = await fetch(`${API_BASE}${path}`, {
        method: 'GET',
        headers: { Accept: '*/*' },
        credentials: 'same-origin',
      })
    } catch {
      throw networkError(0)
    }
    if (response.status === 502) throw networkError(502)
    if (!response.ok) {
      let parsed: unknown
      try {
        parsed = JSON.parse(await response.text())
      } catch {
        throw networkError(response.status)
      }
      if (!isRecord(parsed)) throw networkError(response.status)
      throw envelopeError(response, parsed)
    }
    let blob: Blob
    try {
      blob = await response.blob()
    } catch {
      throw networkError(response.status)
    }
    const contentType = (response.headers.get('Content-Type') ?? '').split(';')[0]?.trim().toLowerCase() ?? ''
    return { blob, contentType }
  } catch (error) {
    if (error instanceof ApiError) observer?.(error, path)
    throw error
  }
}

/** POST a JSON body and receive a file (the warden export, slice 4.13b). A POST because it audits and moves
 *  personal data out: it carries X-CSRFToken, is never retried, and a failure arrives as the JSON error envelope. */
export async function downloadPost(path: string, body: unknown): Promise<Download> {
  try {
    let token = readCsrfToken()
    if (token === null) {
      try {
        await send<unknown>('GET', '/auth/me')
      } catch {
        /* only the cookie matters */
      }
      token = readCsrfToken()
    }
    const headers: Record<string, string> = { Accept: '*/*', 'Content-Type': 'application/json' }
    if (token !== null) headers[CSRF_HEADER_NAME] = token
    let response: Response
    try {
      response = await fetch(`${API_BASE}${path}`, {
        method: 'POST',
        headers,
        body: JSON.stringify(body),
        credentials: 'same-origin',
      })
    } catch {
      throw networkError(0)
    }
    if (response.status === 502) throw networkError(502)
    if (!response.ok) {
      let parsed: unknown
      try {
        parsed = JSON.parse(await response.text())
      } catch {
        throw networkError(response.status)
      }
      if (!isRecord(parsed)) throw networkError(response.status)
      throw envelopeError(response, parsed)
    }
    let blob: Blob
    try {
      blob = await response.blob()
    } catch {
      throw networkError(response.status)
    }
    const contentType = (response.headers.get('Content-Type') ?? '').split(';')[0]?.trim().toLowerCase() ?? ''
    return { blob, contentType }
  } catch (error) {
    if (error instanceof ApiError) {
      if (error.csrfFailure) {
        try {
          await send<unknown>('GET', '/auth/me')
        } catch {
          /* cookie refresh only */
        }
      }
      observer?.(error, path)
    }
    throw error
  }
}

/** Perform a request. Unsafe methods carry X-CSRFToken. Unsafe requests are never retried (A-11: a CSRF
 *  failure refreshes the cookie once through /me and surfaces the error so the user can try again). */
export async function request<T>(method: HttpMethod, path: string, body?: unknown, headers?: Readonly<Record<string, string>>, init?: CallInit): Promise<T> {
  try {
    return await send<T>(method, path, body, headers, init)
  } catch (error) {
    if (error instanceof ApiError) {
      if (error.csrfFailure) {
        try {
          await send<unknown>('GET', '/auth/me')
        } catch {
          /* cookie refresh only */
        }
      }
      observer?.(error, path)
    }
    throw error
  }
}

export const api = {
  get: <T>(path: string, init?: CallInit) => request<T>('GET', path, undefined, undefined, init),
  post: <T>(path: string, body?: unknown, headers?: Readonly<Record<string, string>>, init?: CallInit) => request<T>('POST', path, body, headers, init),
  patch: <T>(path: string, body?: unknown) => request<T>('PATCH', path, body),
  put: <T>(path: string, body?: unknown) => request<T>('PUT', path, body),
  /** DELETE with a JSON body (version and reason): Admin traffic never passes a CDN (slice 4.2a plan 6.1). */
  delete: <T>(path: string, body?: unknown) => request<T>('DELETE', path, body),
  /** A multipart upload (slice 4.2a plan 13): the fields travel as form data, with the CSRF header as usual. */
  upload: <T>(method: 'PUT' | 'POST', path: string, form: FormData) => request<T>(method, path, form),
}
