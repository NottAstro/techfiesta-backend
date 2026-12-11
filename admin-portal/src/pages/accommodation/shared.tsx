import { useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { NavLink } from 'react-router'
import { ApiError } from '../../api/errors'
import { presentError } from '../../api/messages'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { ErrorState, Loading } from '../../components/states/States'

// Slice 4.13a Accommodation screens (plan section 14). The Admin role only, through the one navigation item
// "Accommodation" (MANAGE_ACCOMMODATION); the server enforces. No text on these pages promises or mentions
// returning money (FR-ACM-18, 19, 19a): wording.test.tsx guards it.

export const ACCOMMODATION_LINKS = [
  { to: '/accommodation', label: 'Overview', end: true },
  { to: '/accommodation/requests', label: 'Hostel requests', end: true },
  { to: '/accommodation/applications', label: 'Booking applications', end: false },
  { to: '/accommodation/settings', label: 'Settings', end: true },
  { to: '/accommodation/gender-options', label: 'Gender options', end: true },
  { to: '/accommodation/welfare', label: 'Emergency lookup', end: true },
] as const

export const STATE_LABELS: Record<string, string> = {
  SUBMITTED: 'Submitted, not paid',
  PAID: 'Paid, awaiting review',
  CONFIRMED: 'Confirmed',
  REJECTED: 'Rejected',
  EXPIRED: 'Expired',
  COMPLETED: 'Completed',
}

export const stateLabel = (state: string) => STATE_LABELS[state] ?? state

/** Whole rupees with the rupee sign for a money amount in paise (Indian digit grouping). */
export const money = (paise: number) => `\u20B9${(paise / 100).toLocaleString('en-IN', { minimumFractionDigits: paise % 100 === 0 ? 0 : 2 })}`

export function errorMessage(error: unknown): { message: string; noAccess: boolean } {
  if (!(error instanceof ApiError)) return { message: 'Something went wrong. Try again.', noAccess: false }
  const shown = presentError(error)
  return { message: shown.action === 'no-access' ? error.message : shown.message, noAccess: shown.action === 'no-access' }
}

export function AccommodationNav() {
  return (
    <nav aria-label="Accommodation sections">
      <ul className="inline-list">
        {ACCOMMODATION_LINKS.map((l) => (
          <li key={l.to} className="inline-item">
            <NavLink to={l.to} end={l.end}>
              {l.label}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  )
}

/** The gate, the heading and the section links. Every sub-page is gated by the one nav item. */
export function AccommodationShell({ title, children }: { title: string; children: ReactNode }) {
  return (
    <NavGate path="/accommodation">
      {() => (
        <>
          <PageHeading>{title}</PageHeading>
          <AccommodationNav />
          {children}
        </>
      )}
    </NavGate>
  )
}

/** A toast that appears shortly after it is cleared (so a screen reader announces a repeat), with its timer
 *  cleared on unmount. */
export function useDelayedToast(): [string, (text: string) => void] {
  const [toast, setToast] = useState('')
  const timer = useRef<number | undefined>(undefined)
  useEffect(() => () => window.clearTimeout(timer.current), [])
  const notify = useCallback((text: string) => {
    setToast('')
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => setToast(text), 50)
  }, [])
  return [toast, notify]
}

export type Load<T> = { kind: 'loading' } | { kind: 'error'; message: string; noAccess: boolean } | { kind: 'ready'; value: T }

/** Load once and on `reload()`; a reload keeps the old value on screen (no flash of "Loading"). */
export function useAccommodationLoad<T>(fetcher: () => Promise<T>, deps: readonly unknown[]): { load: Load<T>; reload: () => void } {
  const [load, setLoad] = useState<Load<T>>({ kind: 'loading' })
  const [attempt, setAttempt] = useState(0)
  const seen = useRef<string | null>(null)
  const depsKey = JSON.stringify(deps)
  useEffect(() => {
    let cancelled = false
    // M-4: a change of what is loaded (not a reload of the same thing) goes back to loading, so stale data never shows.
    if (seen.current !== depsKey) {
      seen.current = depsKey
      setLoad({ kind: 'loading' })
    }
    fetcher()
      .then((value) => {
        if (cancelled) return
        setLoad({ kind: 'ready', value })
      })
      .catch((error: unknown) => {
        if (!cancelled) setLoad({ kind: 'error', ...errorMessage(error) })
      })
    return () => {
      cancelled = true
    }
    // The fetcher is recreated every render; the caller names what should trigger a load.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, attempt])
  const reload = useCallback(() => setAttempt((n) => n + 1), [])
  return { load, reload }
}

export function LoadView<T>({ load, reload, children }: { load: Load<T>; reload: () => void; children: (value: T) => ReactNode }) {
  if (load.kind === 'loading') return <Loading />
  if (load.kind === 'error') return <ErrorState message={load.message} onRetry={load.noAccess ? undefined : reload} />
  return <>{children(load.value)}</>
}
