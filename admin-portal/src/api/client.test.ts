import { afterEach, describe, expect, it } from 'vitest'
import { login, logout } from './auth'
import { api, CSRF_FAILURE_MESSAGE, download, readCsrfToken, setApiErrorObserver } from './client'
import { ApiError } from './errors'
import { fakeAccount, FAKE_PASSWORD } from '../test/fixtures'
import { envelope, installFetch, setCsrfCookie } from '../test/fetchMock'

const backendSources = import.meta.glob(
  ['../../../backend/apps/accounts/authentication.py', '../../../backend/apps/core/views.py'],
  { query: '?raw', import: 'default', eager: true },
) as Record<string, string>

const okAccount = { json: { ok: true, account: fakeAccount() } }

describe('CSRF handling', () => {
  it('sends X-CSRFToken and same-origin credentials on login', async () => {
    setCsrfCookie('tok-one')
    const { calls } = installFetch({ 'POST /api/auth/login': okAccount })
    await login('fake-id', FAKE_PASSWORD)
    expect(calls).toHaveLength(1)
    expect(calls[0]?.headers.get('X-CSRFToken')).toBe('tok-one')
    expect(calls[0]?.credentials).toBe('same-origin')
    expect(calls[0]?.body).toEqual({ id: 'fake-id', password: FAKE_PASSWORD })
  })

  it('sends X-CSRFToken on logout', async () => {
    setCsrfCookie('tok-out')
    const { calls } = installFetch({ 'POST /api/auth/logout': {} })
    await logout()
    expect(calls[0]?.headers.get('X-CSRFToken')).toBe('tok-out')
  })

  it('re-reads the token after rotation instead of caching it', async () => {
    setCsrfCookie('before-login')
    const { calls } = installFetch({
      'POST /api/auth/login': { ...okAccount, onRequest: () => setCsrfCookie('after-login') },
      'POST /api/auth/logout': {},
    })
    await login('fake-id', FAKE_PASSWORD)
    await logout()
    expect(calls.map((c) => c.headers.get('X-CSRFToken'))).toEqual(['before-login', 'after-login'])
  })

  it('calls GET /api/auth/me first when the cookie is absent, then sends the token', async () => {
    expect(readCsrfToken()).toBeNull()
    const { calls } = installFetch({
      'GET /api/auth/me': {
        status: 401,
        json: envelope('AUTHENTICATION_REQUIRED'),
        onRequest: () => setCsrfCookie('from-me'),
      },
      'POST /api/auth/login': okAccount,
    })
    await login('fake-id', FAKE_PASSWORD)
    expect(calls.map((c) => `${c.method} ${c.path}`)).toEqual(['GET /api/auth/me', 'POST /api/auth/login'])
    expect(calls[1]?.headers.get('X-CSRFToken')).toBe('from-me')
  })

  it('does not send X-CSRFToken on safe requests', async () => {
    setCsrfCookie('tok')
    const { calls } = installFetch({ 'GET /api/auth/me': okAccount })
    await api.get('/auth/me')
    expect(calls[0]?.headers.get('X-CSRFToken')).toBeNull()
  })

  it('sends PATCH with the token too', async () => {
    setCsrfCookie('tok-patch')
    const { calls } = installFetch({ 'PATCH /api/x': {} })
    await api.patch('/x', { a: 1 })
    expect(calls[0]?.headers.get('X-CSRFToken')).toBe('tok-patch')
  })

  it('on a CSRF failure refreshes the cookie once via /me, throws, and does not retry', async () => {
    setCsrfCookie('stale')
    const { calls } = installFetch({
      'POST /api/auth/login': { status: 403, json: envelope('FORBIDDEN', CSRF_FAILURE_MESSAGE) },
      'GET /api/auth/me': { ...okAccount, onRequest: () => setCsrfCookie('fresh') },
    })
    const error = await login('fake-id', FAKE_PASSWORD).catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).csrfFailure).toBe(true)
    expect(calls.map((c) => `${c.method} ${c.path}`)).toEqual(['POST /api/auth/login', 'GET /api/auth/me'])
    expect(readCsrfToken()).toBe('fresh')
  })

  it('does not retry an unsafe request that fails', async () => {
    setCsrfCookie('tok')
    const { calls } = installFetch({ 'POST /api/auth/logout': { status: 500, json: envelope('SERVER_ERROR') } })
    await expect(logout()).rejects.toBeInstanceOf(ApiError)
    expect(calls).toHaveLength(1)
  })
})

describe('extra headers (slice 4.4b plan 12)', () => {
  it('sends an Idempotency-Key next to the CSRF token, and never overrides the CSRF header', async () => {
    setCsrfCookie('tok-idem')
    const { calls } = installFetch({ 'POST /api/x': {} })
    await api.post('/x', { a: 1 }, { 'Idempotency-Key': 'key-12345678', 'X-CSRFToken': 'forged' })
    expect(calls[0]?.headers.get('Idempotency-Key')).toBe('key-12345678')
    expect(calls[0]?.headers.get('X-CSRFToken')).toBe('tok-idem')
    expect(calls[0]?.body).toEqual({ a: 1 })
  })

  it('existing calls carry no extra header', async () => {
    setCsrfCookie('tok-plain')
    const { calls } = installFetch({ 'POST /api/x': {} })
    await api.post('/x', {})
    expect(calls[0]?.headers.get('Idempotency-Key')).toBeNull()
  })
})

describe('CSRF failure text', () => {
  it('only the exact backend text counts as a CSRF failure', async () => {
    setCsrfCookie('tok')
    installFetch({
      'POST /api/x': { status: 403, json: envelope('FORBIDDEN', 'csrf something else') },
      'GET /api/auth/me': { json: { ok: true } },
    })
    const error = (await api.post('/x').catch((e: unknown) => e)) as ApiError
    expect(error.csrfFailure).toBe(false)
  })

  it('matches the backend source text (drift)', () => {
    const texts = Object.values(backendSources)
    expect(texts).toHaveLength(2)
    for (const text of texts) expect(text).toContain(CSRF_FAILURE_MESSAGE)
  })
})

describe('response handling', () => {
  it('returns the body of an ok response', async () => {
    installFetch({ 'GET /api/auth/me': okAccount })
    const result = await api.get<{ account: { name: string } }>('/auth/me')
    expect(result.account.name).toBe('Test Admin')
  })

  it('parses the error envelope into a typed ApiError', async () => {
    installFetch({
      'GET /api/x': { status: 400, json: envelope('VALIDATION_FAILED', 'Bad.', { 'members[1].sap': 'Required.' }) },
    })
    const error = (await api.get('/x').catch((e: unknown) => e)) as ApiError
    expect(error).toMatchObject({
      status: 400,
      code: 'VALIDATION_FAILED',
      message: 'Bad.',
      errors: { 'members[1].sap': 'Required.' },
      retryAfter: undefined,
    })
  })

  it('reads Retry-After from a 429', async () => {
    installFetch({
      'GET /api/x': { status: 429, json: envelope('RATE_LIMITED'), headers: { 'Retry-After': '42' } },
    })
    const error = (await api.get('/x').catch((e: unknown) => e)) as ApiError
    expect(error.code).toBe('RATE_LIMITED')
    expect(error.retryAfter).toBe(42)
  })

  it('maps a non-JSON 502 to NETWORK_ERROR', async () => {
    installFetch({ 'GET /api/x': { status: 502, text: '<html>Bad Gateway</html>' } })
    const error = (await api.get('/x').catch((e: unknown) => e)) as ApiError
    expect(error.code).toBe('NETWORK_ERROR')
    expect(error.status).toBe(502)
  })

  it('maps a 502 with a JSON body to NETWORK_ERROR too', async () => {
    installFetch({ 'GET /api/x': { status: 502, json: envelope('SERVER_ERROR') } })
    const error = (await api.get('/x').catch((e: unknown) => e)) as ApiError
    expect(error.code).toBe('NETWORK_ERROR')
  })

  it('maps non-JSON bodies and network failures to NETWORK_ERROR', async () => {
    installFetch({
      'GET /api/a': { status: 200, text: 'not json' },
      'GET /api/b': { networkError: true },
      'GET /api/c': { status: 200, json: ['array'] },
    })
    for (const path of ['/a', '/b', '/c']) {
      const error = (await api.get(path).catch((e: unknown) => e)) as ApiError
      expect(error.code, path).toBe('NETWORK_ERROR')
    }
  })

  it('keeps an unlisted code as UNKNOWN_ERROR', async () => {
    installFetch({ 'GET /api/x': { status: 418, json: envelope('TEAPOT') } })
    const error = (await api.get('/x').catch((e: unknown) => e)) as ApiError
    expect(error.code).toBe('UNKNOWN_ERROR')
  })
})

describe('download()', () => {
  afterEach(() => setApiErrorObserver(null))

  it('GETs with same-origin credentials and no CSRF header, returning the blob and its type', async () => {
    const { calls } = installFetch({ 'GET /api/x/file': { text: 'bytes', headers: { 'Content-Type': 'text/csv; charset=utf-8' } } })
    const result = await download('/x/file')
    expect(calls[0]?.method).toBe('GET')
    expect(calls[0]?.credentials).toBe('same-origin')
    expect(calls[0]?.headers.get('X-CSRFToken')).toBeNull()
    expect(result.contentType).toBe('text/csv')
    expect(result.blob.size).toBe(5)
  })

  it('case-folds the Content-Type and drops its parameters, so the allowlist compares one canonical form', async () => {
    installFetch({ 'GET /api/x/file': { text: 'b', headers: { 'Content-Type': 'IMAGE/PNG; Charset=Binary' } } })
    expect((await download('/x/file')).contentType).toBe('image/png')
  })

  it('a missing Content-Type is an empty string (never previewable)', async () => {
    installFetch({ 'GET /api/x/file': { text: 'b' } })
    expect(typeof (await download('/x/file')).contentType).toBe('string')
  })

  it('401 and ACCOUNT_NOT_ACTIVE reach the session observer', async () => {
    const seen: string[] = []
    setApiErrorObserver((e, path) => seen.push(`${e.status} ${e.code} ${path}`))
    installFetch({
      'GET /api/a': { status: 401, json: envelope('AUTHENTICATION_REQUIRED', 'Sign in.') },
      'GET /api/b': { status: 403, json: envelope('ACCOUNT_NOT_ACTIVE', 'Not active.') },
    })
    await expect(download('/a')).rejects.toMatchObject({ status: 401, code: 'AUTHENTICATION_REQUIRED' })
    await expect(download('/b')).rejects.toMatchObject({ status: 403, code: 'ACCOUNT_NOT_ACTIVE' })
    expect(seen).toEqual(['401 AUTHENTICATION_REQUIRED /a', '403 ACCOUNT_NOT_ACTIVE /b'])
  })

  it('a non-JSON error body becomes NETWORK_ERROR', async () => {
    installFetch({ 'GET /api/a': { status: 500, text: '<html>oops</html>' } })
    await expect(download('/a')).rejects.toMatchObject({ code: 'NETWORK_ERROR', status: 500 })
  })

  it('a 502 becomes NETWORK_ERROR', async () => {
    installFetch({ 'GET /api/a': { status: 502, text: 'bad gateway' } })
    await expect(download('/a')).rejects.toMatchObject({ code: 'NETWORK_ERROR', status: 502 })
  })

  it('a failed fetch becomes NETWORK_ERROR, and a JSON error keeps its envelope fields', async () => {
    installFetch({
      'GET /api/a': { networkError: true },
      'GET /api/b': { status: 400, json: envelope('VALIDATION_FAILED', 'Bad.', { from: 'Too many.' }), headers: { 'Retry-After': '7' } },
    })
    await expect(download('/a')).rejects.toMatchObject({ code: 'NETWORK_ERROR', status: 0 })
    const error = (await download('/b').catch((e: unknown) => e)) as ApiError
    expect(error.errors).toEqual({ from: 'Too many.' })
    expect(error.retryAfter).toBe(7)
  })
})
