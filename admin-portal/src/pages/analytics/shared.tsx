import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Link, NavLink } from 'react-router'
import type { Figure } from '../../api/analytics'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { ErrorState, Loading } from '../../components/states/States'
import { loadMessage } from '../events/eventShared'
import styles from '../dashboard/Dashboard.module.css'

// Slice 4.14a1 screens (plan A.8). Admin only, through the one navigation item "Reports" (VIEW_ANALYTICS); the
// server enforces. Every number is shown as the server sends it; nothing is computed or suppressed here.

export const REPORT_LINKS = [
  { to: '/reports', label: 'Overview', end: true },
  { to: '/reports/funnel', label: 'Registration funnel', end: true },
  { to: '/reports/circulation', label: 'Coin circulation', end: true },
  { to: '/reports/issued-coins', label: 'Coins issued', end: true },
  { to: '/reports/redemptions', label: 'Redemptions', end: true },
  { to: '/reports/holds', label: 'Active holds', end: true },
  { to: '/reports/staff', label: 'Staff activity', end: true },
  { to: '/reports/coin-managers', label: 'Coin Managers', end: true },
  { to: '/reports/oversight', label: 'Proctor oversight', end: true },
  { to: '/reports/indicators', label: 'Fraud indicators', end: true },
] as const

export type LoadState<T> = { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; data: T }

/** One load that re-runs when `deps` change or on retry, with its own loading and error states. */
export function useReport<T>(load: () => Promise<T>, deps: readonly unknown[]): { state: LoadState<T>; retry: () => void } {
  const [state, setState] = useState<LoadState<T>>({ kind: 'loading' })
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let cancelled = false
    setState({ kind: 'loading' })
    load().then(
      (data) => {
        if (!cancelled) setState({ kind: 'ready', data })
      },
      (error: unknown) => {
        if (!cancelled) setState({ kind: 'error', message: loadMessage(error).message })
      },
    )
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [attempt, ...deps])
  const retry = useCallback(() => setAttempt((n) => n + 1), [])
  return { state, retry }
}

export function Body<T>({ state, retry, children }: { state: LoadState<T>; retry: () => void; children: (data: T) => ReactNode }) {
  if (state.kind === 'loading') return <Loading label="Loading…" />
  if (state.kind === 'error') return <ErrorState message={state.message} onRetry={retry} />
  return <>{children(state.data)}</>
}

export const number = (n: number) => n.toLocaleString('en-IN')
/** Whole rupees from paise, Indian digit grouping. */
export const rupees = (paise: number) => `\u20B9${(paise / 100).toLocaleString('en-IN', { minimumFractionDigits: paise % 100 === 0 ? 0 : 2 })}`
export const clock = (iso: string) => new Date(iso).toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', hour12: false })
export const dayLabel = (iso: string) => new Date(iso).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })

export function formatValue(f: Pick<Figure, 'value' | 'unit' | 'available'>): string {
  if (!f.available) return 'No data yet'
  if (f.value === null) return '\u2014'
  if (typeof f.value === 'string') return f.value // the "<5" of a suppressed small cell
  if (f.unit === 'paise') return rupees(f.value)
  if (f.unit === 'coins') return `${number(f.value)} coins`
  if (f.unit === 'percent') return `${f.value}%`
  return number(f.value)
}

export const duration = (seconds: number) =>
  seconds < 120 ? `${seconds} s` : seconds < 7200 ? `${Math.floor(seconds / 60)} min` : seconds < 172800 ? `${Math.floor(seconds / 3600)} h` : `${Math.floor(seconds / 86400)} days`

export function ComputedAt({ at, onRefresh }: { at: string; onRefresh: () => void }) {
  return (
    <p className={styles.muted}>
      <time dateTime={at}>Computed at {clock(at)}</time>{' '}
      <button type="button" onClick={onRefresh}>
        Refresh
      </button>
    </p>
  )
}

export function FigureLink({ figure }: { figure: Figure }) {
  const text = figure.label
  if (figure.drill === null) return <span>{text}</span>
  const query = new URLSearchParams(figure.drill.params).toString()
  return <Link to={query ? `${figure.drill.route}?${query}` : figure.drill.route}>{text}</Link>
}

export function ReportShell({ title, children }: { title: string; children: ReactNode }) {
  return (
    <NavGate path="/reports">
      {() => (
        <>
          <PageHeading>{title}</PageHeading>
          <nav aria-label="Report sections">
            <ul className="inline-list">
              {REPORT_LINKS.map((l) => (
                <li key={l.to} className="inline-item">
                  <NavLink to={l.to} end={l.end}>
                    {l.label}
                  </NavLink>
                </li>
              ))}
            </ul>
          </nav>
          {children}
        </>
      )}
    </NavGate>
  )
}

/** Two date inputs (Asia/Kolkata days, inclusive, at most 31 days: the server checks). */
export function DateRange({ from, to, onChange }: { from: string; to: string; onChange: (from: string, to: string) => void }) {
  return (
    <div role="group" aria-label="Period">
      <label>
        From <input type="date" value={from} onChange={(e) => onChange(e.target.value, to)} />
      </label>{' '}
      <label>
        To <input type="date" value={to} onChange={(e) => onChange(from, e.target.value)} />
      </label>
    </div>
  )
}
