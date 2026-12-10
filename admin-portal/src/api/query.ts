/** Builds a query string from an ordered list of known parameters: each at most once, empty values omitted,
 *  values percent-encoded (a `+` becomes %2B). Callers pass only parameters the endpoint accepts. */
export function buildQuery(pairs: ReadonlyArray<readonly [string, string | number | undefined]>): string {
  const parts: string[] = []
  const seen = new Set<string>()
  for (const [key, value] of pairs) {
    if (value === undefined || value === '' || seen.has(key)) continue
    seen.add(key)
    parts.push(`${key}=${encodeURIComponent(String(value))}`)
  }
  return parts.length === 0 ? '' : `?${parts.join('&')}`
}

/** An id that is safe to put in a URL path: a positive safe integer, else throw. */
export function pathId(id: number): number {
  if (!Number.isSafeInteger(id) || id <= 0) throw new Error('Invalid id')
  return id
}
