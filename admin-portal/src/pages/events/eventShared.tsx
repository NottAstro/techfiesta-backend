import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Link, NavLink, useParams } from 'react-router'
import { getEvent } from '../../api/events'
import type { EventRecord, EventState } from '../../api/events'
import { ApiError } from '../../api/errors'
import { presentError } from '../../api/messages'
import type { Role } from '../../api/types'
import { can } from '../../auth/capabilities'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { ErrorState, Loading } from '../../components/states/States'

// Slice 4.3 portal (plan section 13). Every screen is gated by VIEW_EVENTS through the Events navigation
// item; the Admin-only screens (Lifecycle, Exhibits) also need MANAGE_EVENTS. Hiding is a convenience: the
// backend answers 403 either way (FR-RBAC-3) and its message is shown.

export const STATE_LABELS: Record<EventState, string> = {
  DRAFT: 'Draft',
  PUBLISHED: 'Published',
  REGISTRATION_OPEN: 'Registration open',
  REGISTRATION_CLOSED: 'Registration closed',
  LIVE: 'Live',
  RESULTS_PENDING: 'Results pending',
  ADMIN_FINALIZED: 'Finalised',
  SETTLED: 'Settled',
}

export function StateBadge({ event }: { event: Pick<EventRecord, 'state' | 'archived_at'> }) {
  return (
    <>
      <span className="badge">{STATE_LABELS[event.state] ?? event.state}</span>
      {event.archived_at !== null && (
        <>
          {' '}
          <span className="badge badge-warn">Archived</span>
        </>
      )}
    </>
  )
}

/** From LIVE on, a Coordinator no longer edits the schedule (SD-106 (4)). */
const LIVE_OR_LATER: readonly EventState[] = ['LIVE', 'RESULTS_PENDING', 'ADMIN_FINALIZED', 'SETTLED']
export const isLiveOrLater = (state: EventState) => LIVE_OR_LATER.includes(state)
/** Every edit is frozen once ADMIN_FINALIZED (plan 5.4). */
export const isFrozen = (state: EventState) => state === 'ADMIN_FINALIZED' || state === 'SETTLED'

export const NO_COORDINATOR_SCHEDULE = 'Only an Admin can change the schedule once the event is live.'

/** An integer path segment, else null (the route then shows "not found"). */
export function parseId(raw: string | undefined): number | null {
  return raw !== undefined && /^[1-9]\d{0,14}$/.test(raw) ? Number(raw) : null
}

export function loadMessage(error: unknown): { message: string; noAccess: boolean } {
  if (!(error instanceof ApiError)) return { message: 'Something went wrong. Try again.', noAccess: false }
  const shown = presentError(error)
  const keep = shown.action === 'no-access' || error.code === 'NOT_FOUND'
  return { message: keep ? error.message : shown.message, noAccess: shown.action === 'no-access' || error.code === 'NOT_FOUND' }
}

export function NoAccess() {
  return (
    <>
      <PageHeading>No access</PageHeading>
      <p>You do not have access to this page.</p>
      <Link to="/">Back to Home</Link>
    </>
  )
}

/** The page gate for every Events screen. `adminOnly` also needs MANAGE_EVENTS. */
export function EventsGate({ adminOnly = false, children }: { adminOnly?: boolean; children: (role: Role) => ReactNode }) {
  return (
    <NavGate path="/events">
      {(role) => (adminOnly && !can(role, 'MANAGE_EVENTS') ? <NoAccess /> : children(role))}
    </NavGate>
  )
}

export interface EventContext {
  event: EventRecord
  role: Role
  /** Replace the loaded event (after a save, or a reload on a 409). */
  setEvent: (event: EventRecord) => void
}

type Load = { kind: 'loading' } | { kind: 'error'; message: string; noAccess: boolean } | { kind: 'ready'; event: EventRecord }

/** Loads `GET /api/admin/events/:id`, then renders the page heading, the section links and `children`. */
export function EventScreen({ section, adminOnly = false, children }: { section: string; adminOnly?: boolean; children: (ctx: EventContext) => ReactNode }) {
  return <EventsGate adminOnly={adminOnly}>{(role) => <Loaded role={role} section={section}>{children}</Loaded>}</EventsGate>
}

function Loaded({ role, section, children }: { role: Role; section: string; children: (ctx: EventContext) => ReactNode }) {
  const id = parseId(useParams().id)
  const [load, setLoad] = useState<Load>({ kind: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    if (id === null) return
    let cancelled = false
    setLoad({ kind: 'loading' })
    getEvent(id)
      .then((event) => {
        if (!cancelled) setLoad({ kind: 'ready', event })
      })
      .catch((error: unknown) => {
        if (!cancelled) setLoad({ kind: 'error', ...loadMessage(error) })
      })
    return () => {
      cancelled = true
    }
  }, [id, attempt])

  const setEvent = useCallback((event: EventRecord) => setLoad({ kind: 'ready', event }), [])

  if (id === null) {
    return (
      <>
        <PageHeading>Event not found</PageHeading>
        <p>
          There is no such event. <Link to="/events">Back to events</Link>
        </p>
      </>
    )
  }
  if (load.kind === 'loading') return <Loading />
  if (load.kind === 'error') {
    return (
      <>
        <PageHeading>Event</PageHeading>
        <ErrorState message={load.message} onRetry={load.noAccess ? undefined : () => setAttempt((n) => n + 1)} />
        <p>
          <Link to="/events">Back to events</Link>
        </p>
      </>
    )
  }
  const event = load.event
  return (
    <>
      <PageHeading>{event.title}</PageHeading>
      <p>
        {event.ref} · <StateBadge event={event} />
      </p>
      <EventNav id={event.id} role={role} />
      <h2>{section}</h2>
      {children({ event, role, setEvent })}
    </>
  )
}

function EventNav({ id, role }: { id: number; role: Role }) {
  const links = [
    { to: `/events/${id}`, label: 'Details' },
    { to: `/events/${id}/schedule`, label: 'Schedule' },
    ...(can(role, 'MANAGE_EVENTS') ? [{ to: `/events/${id}/lifecycle`, label: 'Lifecycle' }] : []),
    { to: `/events/${id}/staff`, label: 'Staff' },
    { to: `/events/${id}/registrations`, label: 'Registrations' },
    ...(can(role, 'VIEW_TEAM_ROSTERS') ? [{ to: `/events/${id}/teams`, label: 'Teams' }] : []),
    ...(can(role, 'VIEW_ATTENDANCE') ? [{ to: `/events/${id}/attendance`, label: 'Attendance' }] : []),
    { to: `/events/${id}/results`, label: 'Results' },
  ]
  return (
    <nav aria-label="Event sections">
      <ul className="inline-list">
        <li className="inline-item">
          <Link to="/events">All events</Link>
        </li>
        {links.map((l) => (
          <li key={l.to} className="inline-item">
            <NavLink to={l.to} end>
              {l.label}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  )
}

// ---- Value helpers ----------------------------------------------------------------------------------------

/** An ISO instant as the value of a `datetime-local` input, read in Asia/Kolkata (the portal's zone). */
export function istLocal(iso: string | null): string {
  if (iso === null) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Kolkata',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(date)
  const part = (type: string) => parts.find((p) => p.type === type)?.value ?? ''
  return `${part('year')}-${part('month')}-${part('day')}T${part('hour')}:${part('minute')}`
}

/** Paise as a rupee amount string ("200", "199.50"). */
export function rupees(paise: number): string {
  const whole = Math.floor(paise / 100)
  const rest = paise % 100
  return rest === 0 ? String(whole) : `${whole}.${String(rest).padStart(2, '0')}`
}

/** A rupee amount string as integer paise, or null when it is not a whole number of paise. */
export function toPaise(text: string): number | null {
  const match = /^(\d{1,10})(?:\.(\d{1,2}))?$/.exec(text.trim())
  if (match === null) return null
  const paise = Number(match[1]) * 100 + Number((match[2] ?? '').padEnd(2, '0') || '0')
  return Number.isSafeInteger(paise) ? paise : null
}

/** The id a form control carries for an API error key (also the target of a readiness link). Indexed keys
 *  such as `options[2].title` become `ev-options-2-title`. `category` and `exhibit` are the same inputs as
 *  `category_id` and `exhibit_id`. */
export function fieldIdFor(key: string): string {
  const alias: Record<string, string> = { category: 'category_id', exhibit: 'exhibit_id' }
  const k = alias[key] ?? key
  return `ev-${k.replace(/\]/g, '').replace(/[[.]/g, '-')}`
}

export function windowText(event: Pick<EventRecord, 'registration_opens_at' | 'registration_closes_at'>, format: (iso: string) => string): string {
  if (event.registration_opens_at === null && event.registration_closes_at === null) return 'Not set'
  return `${event.registration_opens_at ? format(event.registration_opens_at) : '—'} to ${event.registration_closes_at ? format(event.registration_closes_at) : '—'}`
}
