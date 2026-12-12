import { useCallback, useEffect, useRef, useState } from 'react'
import type { FormEvent, RefObject } from 'react'
import type { AccountSummary } from '../../api/accounts'
import { ApiError } from '../../api/errors'
import { listEvents } from '../../api/events'
import type { EventRecord } from '../../api/events'
import { grantPermission, listGrants, revokePermission } from '../../api/grants'
import type { Grant, GrantablePermission } from '../../api/grants'
import { presentError } from '../../api/messages'
import { listSessions } from '../../api/sidequest'
import type { Role } from '../../api/types'
import { grantableBy, offeredPermissions, PERMISSION_LABELS } from '../../auth/grantRules'
import { formatInstant, ROLE_LABELS } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { Field, SelectField } from '../../components/Field'
import { ReasonField } from '../../components/ReasonField'
import { FormError } from '../../components/FormError'
import { Pagination } from '../../components/Pagination'
import { RetryAfter } from '../../components/RetryAfter'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { useApiForm } from '../../hooks/useApiForm'
import { useLoad } from '../../hooks/useLoad'

// SUBJECT TO CP-Z: committee decisions C-1..C-8 and OD-33/OD-34 await owner ratification. If the contract
// changes, this view and src/api/grants.ts change with it. Source: docs/api/CONVENTIONS.md 9a.

/** What the grants view needs of an account: the accounts list and the staff lookup both supply it. */
export type GrantTarget = Pick<AccountSummary, 'id' | 'name' | 'role'>

const PAGE_SIZE = 10

type State =
  | { kind: 'loading' }
  | { kind: 'error'; message: string; noAccess: boolean }
  | { kind: 'ready'; rows: Grant[]; count: number }

const STATUS_LABELS: Record<Grant['status'], string> = { ACTIVE: 'Active', EXPIRED: 'Expired', REVOKED: 'Revoked' }

/** Slice 4.3 (plan 6.4, 13): the events a grant may be scoped to. The server returns an Event Coordinator only
 *  their assigned events, so for them this list is "their own events"; an Admin sees every event. */
type EventsLoad = { kind: 'idle' } | { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; events: EventRecord[] }

function useEvents(enabled: boolean): { load: EventsLoad; retry: () => void } {
  const [load, setLoad] = useState<EventsLoad>({ kind: 'idle' })
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (!enabled) return
    let cancelled = false
    setLoad({ kind: 'loading' })
    // archived=all: a Coordinator may still revoke a grant scoped to an own event after it is archived;
    // `scopable` keeps new grants to live, SideQuest-linked events.
    listEvents({ page_size: 200, archived: 'all' })
      .then((r) => !cancelled && setLoad({ kind: 'ready', events: r.results }))
      .catch((error: unknown) => {
        if (cancelled) return
        const shown = error instanceof ApiError ? presentError(error) : null
        setLoad({ kind: 'error', message: error instanceof ApiError ? (shown?.action === 'no-access' ? error.message : (shown?.message ?? error.message)) : 'Something went wrong. Try again.' })
      })
    return () => {
      cancelled = true
    }
  }, [enabled, attempt])
  return { load, retry: () => setAttempt((n) => n + 1) }
}

/** SideQuest-linked, not archived: the only events a scope may name (plan 3.9). */
const scopable = (events: EventRecord[]) => events.filter((e) => e.requires_sidequest_linkage && e.archived_at === null)

export const REVOKE_WARNING =
  'Revoking a permission ends all of this account\u2019s sessions: the holder is signed out everywhere and must sign in again.'

/** `datetime-local` has no offset. The portal works in Asia/Kolkata, which has no DST, so the value is read as
 *  IST: seconds are added when missing, then `+05:30`. The browser's own zone is never used. */
export function toIstIso(local: string): string | null {
  const match = /^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2})(:\d{2})?$/.exec(local)
  if (match === null) return null
  const text = `${match[1]}${match[2] ?? ':00'}+05:30`
  return Number.isNaN(new Date(text).getTime()) ? null : text
}

/** Back from the revoke confirmation: the Revoke button of that grant if it is still there (the list may have
 *  reloaded after a failed revoke and no longer offer it), else the dialog's own heading. */
function focusRevokeOrHeading(grantId: number, heading: HeadingRef): void {
  const button = document.getElementById(`revoke-${grantId}`)
  if (button !== null) button.focus()
  else focusHeading(heading)
}

/** The page's own heading (Permissions page), else the open dialog's heading (Accounts page). */
type HeadingRef = RefObject<HTMLElement | null> | undefined
function focusHeading(heading: HeadingRef): void {
  const el = heading?.current ?? document.querySelector<HTMLElement>('dialog[open] h2')
  el?.focus()
}

/** The grants of one account: list, grant form and revoke confirmation. It is opened from an accounts row
 *  (inside a dialog) or from the staff lookup on the Permissions page, which passes its own `headingRef`. */
export function Grants({ actor, target, onClose, headingRef }: { actor: Role; target: GrantTarget; onClose: () => void; headingRef?: HeadingRef }) {
  const [page, setPage] = useState(1)
  const [state, setState] = useState<State>({ kind: 'loading' })
  const [reload, setReload] = useState(0)
  const [quiet, setQuiet] = useState(false)
  const [pending, setPending] = useState(false)
  const [revoking, setRevoking] = useState<Grant | null>(null)
  const [note, setNote] = useState('')
  const canRevoke = grantableBy(actor)
  // SD-106 (5) with H H-1: an Event Coordinator revokes only grants scoped to their own events, so their
  // assigned events are loaded (the server returns exactly those).
  const coordinator = actor === 'EVENT_COORDINATOR'
  const own = useEvents(coordinator)
  const ownIds = new Set(own.load.kind === 'ready' ? own.load.events.map((e) => e.id) : [])
  const mayRevoke = (g: Grant) => g.status === 'ACTIVE' && canRevoke.includes(g.permission) && (!coordinator || (g.scope !== null && g.scope.type === 'EVENT' && ownIds.has(g.scope.event_id)))

  useEffect(() => {
    let cancelled = false
    if (!quiet) setState({ kind: 'loading' })
    setPending(true)
    listGrants(target.id, page, PAGE_SIZE)
      .then((result) => {
        if (cancelled) return
        setPending(false)
        if (result.results.length === 0 && page > 1) return setPage(1)
        setState({ kind: 'ready', rows: result.results, count: result.count })
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setPending(false)
        if (!(error instanceof ApiError)) return setState({ kind: 'error', message: 'Something went wrong. Try again.', noAccess: false })
        if (error.code === 'NOT_FOUND' && page > 1) return setPage(1) // a page past the end
        const shown = presentError(error)
        const noAccess = shown.action === 'no-access'
        setState({ kind: 'error', message: noAccess || error.code === 'NOT_FOUND' ? error.message : shown.message, noAccess })
      })
    return () => {
      cancelled = true
    }
    // `quiet` only says how to show a reload; it must not trigger one.
  }, [target.id, page, reload])

  // A reload that removes the focused control (a Revoke button that is no longer offered) drops focus on the
  // page body: put it on the dialog heading instead.
  useEffect(() => {
    if (state.kind !== 'ready' || revoking !== null) return
    const active = document.activeElement
    if (active === null || active === document.body) focusHeading(headingRef)
  }, [state, revoking])

  const refetch = useCallback(() => {
    setQuiet(true)
    setReload((n) => n + 1)
  }, [])

  if (revoking !== null) {
    return (
      <RevokeForm
        grant={revoking}
        holder={target}
        onCancel={() => {
          const id = revoking.id
          setRevoking(null)
          window.setTimeout(() => focusRevokeOrHeading(id, headingRef), 0)
        }}
        onStale={refetch}
        onDone={() => {
          setRevoking(null)
          setNote('Permission revoked. The holder\u2019s sessions have ended.')
          refetch()
          window.setTimeout(() => document.getElementById('grants-note')?.focus(), 0)
        }}
      />
    )
  }

  return (
    <div>
      <p>Scope shows the event a grant is limited to; “—” means the whole platform.</p>
      {note && (
        <p role="status" id="grants-note" tabIndex={-1}>
          {note}
        </p>
      )}
      {state.kind === 'loading' && <Loading />}
      {state.kind === 'error' && <ErrorState message={state.message} onRetry={state.noAccess ? undefined : () => { setQuiet(false); setReload((n) => n + 1) }} />}
      {state.kind === 'ready' && state.rows.length === 0 && <Empty>No permissions have been granted to this account.</Empty>}
      {state.kind === 'ready' && state.rows.length > 0 && (
        <>
          <DataTable<Grant>
            busy={pending}
            caption="Permission grants, live ones first"
            rowKey={(g) => g.id}
            rows={state.rows}
            columns={[
              { header: 'Permission', cell: (g) => PERMISSION_LABELS[g.permission] ?? g.permission },
              { header: 'Scope', cell: (g) => (g.scope === null ? '—' : g.scope.type === 'LAB_SESSION' ? `Lab session ${g.scope.label} (${g.scope.session_ref})` : `${g.scope.title} (${g.scope.event_ref})`) },
              { header: 'Status', cell: (g) => STATUS_LABELS[g.status] ?? g.status },
              { header: 'Granted', cell: (g) => (g.granted_at ? formatInstant(g.granted_at) : '—') },
              { header: 'Expires', cell: (g) => (g.expires_at ? formatInstant(g.expires_at) : 'Never') },
              {
                header: 'Actions',
                cell: (g) =>
                  mayRevoke(g) ? (
                    <button type="button" id={`revoke-${g.id}`} className="button-secondary" aria-label={`Revoke ${PERMISSION_LABELS[g.permission]}: ${target.name}`} onClick={() => { setNote(''); setRevoking(g) }}>
                      Revoke
                    </button>
                  ) : (
                    '—'
                  ),
              },
            ]}
          />
          <Pagination
            page={page}
            pageSize={PAGE_SIZE}
            count={state.count}
            busy={pending}
            onPage={(p) => {
              setQuiet(true) // keep the table and pager mounted so focus survives the page change
              setPage(p)
            }}
          />
        </>
      )}
      <GrantForm
        actor={actor}
        target={target}
        ownEvents={own}
        onGranted={() => {
          setNote('Permission granted.')
          setQuiet(true)
          setPage(1)
          setReload((n) => n + 1)
        }}
      />
      <p>
        <button type="button" className="button-secondary" onClick={onClose}>
          Close
        </button>
      </p>
    </div>
  )
}

function GrantForm({ actor, target, ownEvents, onGranted }: { actor: Role; target: GrantTarget; ownEvents: { load: EventsLoad; retry: () => void }; onGranted: () => void }) {
  const options = offeredPermissions(actor, target.role)
  const form = useApiForm(['account_id', 'permission', 'reason', 'expires_at', 'scope', 'scope.type', 'scope.event_id', 'scope.session_ref'])
  // An Event Coordinator's scope is required and is one of their events (SD-106 (5)); an Admin chooses between
  // the whole platform and one event, and the events are loaded only when that is chosen. A SideQuest
  // Manager's grants are platform-wide (TD-39): no scope is offered.
  const coordinator = actor === 'EVENT_COORDINATOR'
  const [scopeKind, setScopeKind] = useState<'' | 'event' | 'session'>('')
  const [sessionRef, setSessionRef] = useState('')
  const labSessions = useLoad(() => (actor === 'ADMIN' && scopeKind === 'session' ? listSessions() : Promise.resolve([])), [actor, scopeKind])
  const [eventId, setEventId] = useState('')
  const adminEvents = useEvents(!coordinator && scopeKind === 'event')
  const events = coordinator ? ownEvents : adminEvents
  const eventChoices = events.load.kind === 'ready' ? scopable(events.load.events) : []
  const scoped = coordinator || scopeKind === 'event'
  const sessionScoped = !coordinator && scopeKind === 'session'
  const [permission, setPermission] = useState<string>(options.length === 1 ? (options[0] ?? '') : '')
  const [expires, setExpires] = useState('')
  const [reason, setReason] = useState('')
  const [local, setLocal] = useState<Record<string, string>>({})

  if (options.length === 0) {
    return <p>{ROLE_LABELS[target.role]} accounts cannot hold a permission you may grant.</p>
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    const errors: Record<string, string> = {}
    if (permission === '') errors.permission = 'Choose a permission.'
    if (reason.trim() === '') errors.reason = 'Enter a reason.' // ED-C17 (SD-123)
    if (sessionScoped && sessionRef === '') errors.session_ref = 'Choose a lab session.'
    if (scoped && eventId === '') errors.event_id = coordinator ? 'Choose one of your events.' : 'Choose an event.'
    let expiresAt: string | undefined
    if (expires !== '') {
      const iso = toIstIso(expires)
      if (iso === null) errors.expires_at = 'Enter a valid date and time.'
      else expiresAt = iso
    }
    setLocal(errors)
    if (Object.keys(errors).length > 0) {
      form.clearErrors()
      window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
      return
    }
    const ok = await form.run(async () => {
      await grantPermission({ account_id: target.id, permission: permission as GrantablePermission, reason: reason.trim(), ...(expiresAt ? { expires_at: expiresAt } : {}), ...(scoped ? { scope: { type: 'EVENT' as const, event_id: Number(eventId) } } : sessionScoped ? { scope: { type: 'LAB_SESSION' as const, session_ref: sessionRef } } : {}) })
    })
    if (ok) {
      setExpires('')
      setReason('')
      setEventId('')
      onGranted()
    }
  }

  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <h3>Grant a permission</h3>
      <SelectField
        id="grant-permission"
        label="Permission"
        value={permission}
        onChange={setPermission}
        options={[...(options.length === 1 ? [] : [{ value: '', label: 'Choose a permission' }]), ...options.map((p) => ({ value: p, label: PERMISSION_LABELS[p] }))]}
        error={local.permission ?? form.fieldErrors.permission ?? form.fieldErrors.account_id}
      />
      {actor === 'ADMIN' && (
        <SelectField
          id="grant-scope"
          label="Scope"
          value={scopeKind}
          onChange={(v) => {
            setScopeKind(v as '' | 'event' | 'session')
            setEventId('')
            setSessionRef('')
          }}
          options={[
            { value: '', label: 'Whole platform' },
            { value: 'event', label: 'A single event' },
            ...(permission === 'PROCTOR' ? [{ value: 'session', label: 'A lab session' }] : []),
          ]}
          error={scopeKind === '' ? form.fieldErrors.scope : undefined}
        />
      )}
      {sessionScoped && (
        <SelectField
          id="grant-session"
          label="Lab session"
          value={sessionRef}
          onChange={setSessionRef}
          options={[{ value: '', label: 'Choose a lab session' }, ...(labSessions.state.kind === 'ready' ? labSessions.state.data.map((x) => ({ value: x.ref, label: `${x.label} (${x.ref})` })) : [])]}
          error={local.session_ref ?? form.fieldErrors['scope.session_ref'] ?? form.fieldErrors.scope}
        />
      )}
      {scoped && events.load.kind === 'error' && <ErrorState message={events.load.message} onRetry={events.retry} />}
      {scoped && events.load.kind === 'loading' && <Loading />}
      {scoped && events.load.kind === 'ready' && eventChoices.length === 0 && (
        <p role="note">{coordinator ? 'None of your assigned events is linked to SideQuest, so there is no event to scope a Proctor grant to.' : 'No SideQuest-linked event exists to scope a grant to.'}</p>
      )}
      {scoped && events.load.kind === 'ready' && eventChoices.length > 0 && (
        <SelectField
          id="grant-event"
          label={coordinator ? 'Event (required)' : 'Event'}
          value={eventId}
          onChange={setEventId}
          options={[{ value: '', label: 'Choose an event' }, ...eventChoices.map((e) => ({ value: String(e.id), label: `${e.title} (${e.ref})` }))]}
          error={local.event_id ?? form.fieldErrors['scope.event_id'] ?? form.fieldErrors.scope ?? form.fieldErrors['scope.type']}
        />
      )}
      {coordinator && <p className="hint">An Event Coordinator&rsquo;s Proctor grants are always for a single one of their events.</p>}
      <Field
        id="grant-expires"
        label="Expires (optional, IST)"
        type="datetime-local"
        value={expires}
        onChange={setExpires}
        hint="Indian Standard Time (UTC+05:30). Leave empty for no expiry."
        error={local.expires_at ?? form.fieldErrors.expires_at}
      />
      <ReasonField id="grant-reason" label="Reason" value={reason} onChange={setReason} error={local.reason ?? form.fieldErrors.reason} lead="Required. Recorded in the audit log." />
      <FormError message={form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled || (scoped && (events.load.kind !== 'ready' || eventChoices.length === 0))}>
          Grant permission
        </button>
      </p>
    </form>
  )
}

function RevokeForm({ grant, holder, onCancel, onDone, onStale }: { grant: Grant; holder: GrantTarget; onCancel: () => void; onDone: () => void; onStale: () => void }) {
  const form = useApiForm(['grant_id', 'reason'])
  const [reason, setReason] = useState('')
  const [reasonError, setReasonError] = useState<string | undefined>(undefined)
  const headingRef = useRef<HTMLHeadingElement>(null)

  // The confirmation replaces the list, so focus moves to its heading when it mounts.
  useEffect(() => {
    headingRef.current?.focus()
  }, [])

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (reason.trim() === '') {
      setReasonError('Enter a reason.') // ED-C17 (SD-123)
      return
    }
    setReasonError(undefined)
    let stale = false
    const ok = await form.run(async () => {
      try {
        await revokePermission(grant.id, reason.trim())
      } catch (error) {
        // Not live any more (400 on grant_id) or gone (404): the list behind this form is out of date.
        if (error instanceof ApiError && (error.code === 'NOT_FOUND' || error.errors.grant_id !== undefined)) stale = true
        throw error
      }
    })
    if (ok) onDone()
    else if (stale) onStale()
  }

  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <h3 ref={headingRef} tabIndex={-1}>
        Revoke {PERMISSION_LABELS[grant.permission]} from {holder.name}
      </h3>
      <p role="note" className="form-error">
        {REVOKE_WARNING}
      </p>
      <ReasonField id="revoke-reason" label="Reason" value={reason} onChange={setReason} error={reasonError ?? form.fieldErrors.reason} lead="Required. Recorded in the audit log." />
      <FormError message={form.formError ?? (form.fieldErrors.grant_id ?? null)} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>
          Revoke and end sessions
        </button>{' '}
        <button type="button" className="button-secondary" onClick={onCancel}>
          Cancel
        </button>
      </p>
    </form>
  )
}
