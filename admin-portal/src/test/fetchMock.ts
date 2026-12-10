import { vi } from 'vitest'

export interface RecordedCall {
  method: string
  path: string
  headers: Headers
  body: unknown
  credentials: RequestCredentials | undefined
}

export interface Reply {
  status?: number
  json?: unknown
  /** A raw (non-JSON) body. */
  text?: string
  headers?: Record<string, string>
  /** Reject like a network failure. */
  networkError?: boolean
  /** Hold the response until this promise settles. */
  delay?: Promise<void>
  /** Run when the request arrives (e.g. to rotate the cookie like Django does). */
  onRequest?: () => void
}

export type Handler = Reply | ((call: RecordedCall) => Reply)

/** Requests no route matched. setup.ts fails the test in afterEach if any exist. */
export const unmatchedRequests: string[] = []

/** Stub fetch by "METHOD /api/path". An unmatched request throws, so tests cannot hit a real network. */
export function installFetch(routes: Record<string, Handler>) {
  const calls: RecordedCall[] = []
  const fetchStub = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const method = (init?.method ?? 'GET').toUpperCase()
    const path = String(input)
    const headers = new Headers(init?.headers)
    const call: RecordedCall = {
      method,
      path,
      headers,
      body: typeof init?.body === 'string' ? JSON.parse(init.body) : init?.body,
      credentials: init?.credentials,
    }
    calls.push(call)
    const handler = routes[`${method} ${path}`]
    if (handler === undefined) {
      unmatchedRequests.push(`${method} ${path}`)
      throw new TypeError(`Unmocked request: ${method} ${path}`)
    }
    const reply = typeof handler === 'function' ? handler(call) : handler
    reply.onRequest?.()
    if (reply.delay) await reply.delay
    if (reply.networkError) throw new TypeError('Failed to fetch')
    const body = reply.text ?? JSON.stringify(reply.json ?? { ok: true })
    return new Response(body, { status: reply.status ?? 200, headers: reply.headers })
  })
  vi.stubGlobal('fetch', fetchStub)
  return { calls, fetchStub }
}

export function envelope(code: string, message = 'Error.', errors: Record<string, string> = {}) {
  return { ok: false, code, message, errors }
}

export function setCsrfCookie(value: string) {
  document.cookie = `csrftoken=${value}; path=/`
}
