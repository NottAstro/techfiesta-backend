// A-2: `next` on /login is accepted only as a same-app path. Navigation must go through the router.
const CREDENTIAL_PAGES = new Set([
  '/login',
  '/setup-password',
  '/reset-password',
  '/forgot-password',
  '/change-password',
  '/forced-reset',
])

const CONTROL_CHARS = /[\u0000-\u001f\u007f]/
const SCHEME = /^[a-z][a-z0-9+.-]*:/i
const PROBE_ORIGIN = 'http://h.invalid'

function isCredentialPath(pathname: string): boolean {
  const normal = pathname.toLowerCase().replace(/\/+$/, '') || '/'
  return CREDENTIAL_PAGES.has(normal)
}

function acceptable(value: string): boolean {
  if (!value.startsWith('/')) return false
  if (value.startsWith('//')) return false
  if (value.includes('\\')) return false
  if (CONTROL_CHARS.test(value)) return false
  if (SCHEME.test(value) || value.includes('://')) return false
  const rawPath = value.split(/[?#]/, 1)[0] ?? ''
  // No dot segments: "/x/../login" must not slip past the credential-page check.
  if (rawPath.split('/').some((segment) => segment === '.' || segment === '..')) return false
  if (isCredentialPath(rawPath)) return false
  let parsed: URL
  try {
    parsed = new URL(value, PROBE_ORIGIN)
  } catch {
    return false
  }
  if (parsed.origin !== PROBE_ORIGIN) return false
  if (parsed.pathname.startsWith('//')) return false
  // The credential-page check also runs on the normalised pathname.
  if (isCredentialPath(parsed.pathname)) return false
  return true
}

/** Returns the value when it is safe, else null. Every percent-decoded variant (up to 4 passes) must pass
 *  too; a malformed escape is refused. */
export function safeNext(raw: string | null | undefined): string | null {
  if (typeof raw !== 'string' || raw === '') return null
  let current = raw
  for (let pass = 0; pass < 5; pass += 1) {
    if (!acceptable(current)) return null
    let decoded: string
    try {
      decoded = decodeURIComponent(current)
    } catch {
      return null
    }
    if (decoded === current) return raw
    current = decoded
  }
  return null // still decoding after 4 passes: refuse
}
