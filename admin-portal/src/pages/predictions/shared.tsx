import { useEffect, useRef, useState } from 'react'
import { listEvents } from '../../api/events'
import type { EventRecord } from '../../api/events'
import { ApiError } from '../../api/errors'
import type { MarketState } from '../../api/predictions'

// Slice 4.10 portal (plan section 12 as adopted): shared labels and helpers. Admin only (MANAGE_PREDICTIONS).

export const STATE_LABEL: Record<MarketState, string> = {
  DRAFT: 'Draft',
  OPEN: 'Open',
  CLOSED: 'Closed',
  SETTLED: 'Settled',
  VOIDED: 'Voided',
}

export function StateBadge({ state }: { state: MarketState }) {
  return <span className="badge">{STATE_LABEL[state] ?? state}</span>
}

/** A `datetime-local` value read in Asia/Kolkata, as the instant the API takes (an explicit +05:30). A value
 *  that is not a complete date and time is sent as typed, so the server names the problem on the field. */
export function istToIso(local: string): string {
  const text = local.trim()
  return /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(text) ? `${text}:00+05:30` : text
}

/** A whole-number input: a number when it is plain digits, else the text, so the server rejects it by name. */
export function wholeOrText(text: string): number | string {
  const t = text.trim()
  return /^\d{1,10}$/.test(t) ? Number(t) : t
}

/** Every key the market form shows on an input (the rest go to the form-level message). */
export const FORM_KEYS: readonly string[] = [
  'event_id', 'question', 'description', 'min_stake', 'max_stake', 'opens_at', 'closes_at', 'reason', 'outcomes',
  ...Array.from({ length: 20 }, (_, i) => [`outcomes[${i}].label`, `outcomes[${i}].bonus_rate`, `outcomes[${i}].outcome`]).flat(),
]

/** A 409 for a stale `revision` (the market changed since it was loaded). */
export const isStale = (error: unknown): boolean => error instanceof ApiError && error.status === 409 && error.errors.revision !== undefined

export const STALE_TEXT = 'The market changed while you were working on it. The latest version is shown. Check it and try again.'

/** The events the Admin may pick (the admin events API, one page of up to 100). */
export function useEventOptions() {
  const [events, setEvents] = useState<EventRecord[] | null>(null)
  const [failed, setFailed] = useState(false)
  const started = useRef(false)
  useEffect(() => {
    if (started.current) return
    started.current = true
    listEvents({ page: 1, page_size: 100 }).then(
      (page) => setEvents(page.results),
      () => setFailed(true),
    )
  }, [])
  return { events, failed }
}
