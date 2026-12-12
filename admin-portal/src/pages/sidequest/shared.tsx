import { useEffect, useState } from 'react'
import { ApiError } from '../../api/errors'

// Slice 4.8a portal: helpers shared by the SideQuest screens. Hiding a control is not access control
// (FR-RBAC-3): the backend decides every request and its refusal is shown.

/** The text of a failed call: the server's message, never a name or an identifier (SQ-8). */
export function failure(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Something went wrong. Try again.'
}

/** The plan's own refusal name carried in `reason` is not part of the typed error; the message names it. */
export function limitName(label: string | null): string {
  switch (label) {
    case 'DAY':
      return "today's limit"
    case 'ACTIVITY':
      return "the activity's daily limit"
    case 'TIER':
    case 'TIER_DAILY':
      return "the tier's daily limit"
    case 'FESTIVAL_TOTAL':
      return 'the festival total'
    default:
      return 'an attempt limit'
  }
}

export function whole(text: string): number | string {
  const t = text.trim()
  return /^\d{1,10}$/.test(t) ? Number(t) : t
}

export function nullableWhole(text: string): number | string | null {
  return text.trim() === '' ? null : whole(text)
}

/** Run `action` and report its error text, or null. A submit in flight is not repeated. */
export function useAction() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  async function run(action: () => Promise<void>): Promise<boolean> {
    if (busy) return false
    setBusy(true)
    setError(null)
    try {
      await action()
      return true
    } catch (e) {
      setError(failure(e))
      return false
    } finally {
      setBusy(false)
    }
  }
  return { busy, error, run, clear: () => setError(null) }
}

/** `value` after it stops changing for `ms` (a field that should not fire a request per keystroke). */
export function useDebounced<T>(value: T, ms: number): T {
  const [shown, setShown] = useState(value)
  useEffect(() => {
    const timer = window.setTimeout(() => setShown(value), ms)
    return () => window.clearTimeout(timer)
  }, [value, ms])
  return shown
}
