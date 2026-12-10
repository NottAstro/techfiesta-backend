import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { NavLink } from 'react-router'
import { ApiError } from '../../api/errors'
import { presentError } from '../../api/messages'
import { getFestivalConfig } from '../../api/festival'
import type { FestivalConfig, FestivalConfigResponse } from '../../api/festival'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { ErrorState, Loading } from '../../components/states/States'

// Slice 4.1 portal screens (plan section 11.1). All are gated by CONFIGURE_PLATFORM through the existing
// Settings navigation item, so NavGate checks "/settings" for every sub-page.

export const SETTINGS_LINKS = [
  { to: '/settings', label: 'Security settings', end: true },
  { to: '/settings/festival', label: 'Festival', end: true },
  { to: '/settings/festival/days', label: 'Festival days', end: true },
  { to: '/settings/campuses', label: 'Campuses', end: true },
  { to: '/settings/categories', label: 'Event categories', end: true },
  { to: '/settings/email-templates', label: 'Email templates', end: false },
] as const

export function SettingsNav() {
  return (
    <nav aria-label="Settings sections">
      <ul className="inline-list">
        {SETTINGS_LINKS.map((l) => (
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

export function errorMessage(error: unknown): { message: string; noAccess: boolean } {
  if (!(error instanceof ApiError)) return { message: 'Something went wrong. Try again.', noAccess: false }
  const shown = presentError(error)
  return { message: shown.action === 'no-access' ? error.message : shown.message, noAccess: shown.action === 'no-access' }
}

/** Shell for a settings sub-page: the gate, the heading, the section links. */
export function SettingsPageShell({ title, children }: { title: string; children: ReactNode }) {
  return (
    <NavGate path="/settings">
      {() => (
        <>
          <PageHeading>{title}</PageHeading>
          <SettingsNav />
          {children}
        </>
      )}
    </NavGate>
  )
}

type Load = { kind: 'loading' } | { kind: 'error'; message: string; noAccess: boolean } | { kind: 'ready'; loaded: FestivalConfigResponse }

/** Loads GET /api/admin/config; renders `children` once ready. */
export function FestivalLoader({ children }: { children: (loaded: FestivalConfigResponse) => ReactNode }) {
  const [load, setLoad] = useState<Load>({ kind: 'loading' })
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let cancelled = false
    setLoad({ kind: 'loading' })
    getFestivalConfig()
      .then((r) => {
        if (!cancelled) setLoad({ kind: 'ready', loaded: r })
      })
      .catch((error: unknown) => {
        if (!cancelled) setLoad({ kind: 'error', ...errorMessage(error) })
      })
    return () => {
      cancelled = true
    }
  }, [attempt])
  return (
    <>
      {load.kind === 'loading' && <Loading />}
      {load.kind === 'error' && <ErrorState message={load.message} onRetry={load.noAccess ? undefined : () => setAttempt((n) => n + 1)} />}
      {load.kind === 'ready' && children(load.loaded)}
    </>
  )
}

export const KEY_LABELS: Record<string, string> = {
  festival_start_date: 'Start date',
  festival_end_date: 'End date',
  provisional_timings: 'Provisional timings',
  festival_name: 'Name',
  edition: 'Edition',
  theme: 'Theme',
  tagline: 'Tagline',
  former_name: 'Former name',
  host: 'Host',
  city: 'City',
  contact_email: 'Contact email',
  social_links: 'Social links',
  day_labels: 'Day labels',
}

/** The keys whose values differ between two configs (used to show what someone else changed, plan 11.1). */
export function differingKeys(a: FestivalConfig, b: FestivalConfig): string[] {
  return Object.keys(KEY_LABELS).filter((k) => JSON.stringify(a[k as keyof FestivalConfig]) !== JSON.stringify(b[k as keyof FestivalConfig]))
}

/** The "changed by someone else" alert: it takes focus when it appears. */
export function ConflictNotice({ keys, labels = KEY_LABELS }: { keys: string[]; labels?: Record<string, string> }) {
  const ref = useRef<HTMLParagraphElement>(null)
  useEffect(() => {
    ref.current?.focus()
  }, [])
  return (
    <div role="alert" className="form-error">
      <p ref={ref} tabIndex={-1}>
        Changed by someone else. The current values were reloaded and your edits are kept; check them and save again.
        {keys.length > 0 ? ` Fields that differ: ${keys.map((k) => labels[k] ?? k).join(', ')}.` : ''}
      </p>
    </div>
  )
}
