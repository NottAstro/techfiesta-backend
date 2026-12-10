import { useState } from 'react'
import type { FormEvent } from 'react'
import { lookupAccounts } from '../../api/accounts'
import type { LookupResult } from '../../api/accounts'
import { assignStaff, getEvent, removeStaff } from '../../api/events'
import type { EventStaffEntry, StaffKind } from '../../api/events'
import { ApiError } from '../../api/errors'
import { presentError } from '../../api/messages'
import { can } from '../../auth/capabilities'
import { ROLE_LABELS } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { Dialog } from '../../components/Dialog'
import { Field } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { Toast } from '../../components/Toast'
import { useApiForm } from '../../hooks/useApiForm'
import { EventScreen, isFrozen } from './eventShared'
import type { EventContext } from './eventShared'

// Plan 4.3 section 13, "Event: Staff". An Admin assigns Event Coordinators and Volunteers; an assigned
// Coordinator assigns and removes Volunteers only (E-9, FR-REG-25). Accounts are found through the existing
// staff lookup (N-8). The list is the event's own `staff` array; a "not effective" badge marks an assignment
// that no longer counts (E-10: the account's role changed, or it is suspended).

const KIND_LABELS: Record<StaffKind, string> = { EVENT_COORDINATOR: 'Event Coordinator', VOLUNTEER: 'Volunteer' }

export function EventStaff() {
  return <EventScreen section="Staff">{(ctx) => <StaffBody ctx={ctx} />}</EventScreen>
}

type Search =
  | { kind: 'idle' }
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; results: LookupResult[]; truncated: boolean }

function StaffBody({ ctx }: { ctx: EventContext }) {
  const { event, role, setEvent } = ctx
  const admin = can(role, 'MANAGE_EVENTS')
  const [toast, setToast] = useState('')
  const [removing, setRemoving] = useState<EventStaffEntry | null>(null)
  const [q, setQ] = useState('')
  const [hint, setHint] = useState<string | undefined>()
  const [search, setSearch] = useState<Search>({ kind: 'idle' })
  const [reason, setReason] = useState('')
  const assign = useApiForm(['account_id', 'reason'])

  const locked = event.archived_at !== null || isFrozen(event.state)
  const mayAssign = can(role, 'ASSIGN_EVENT_STAFF') && !locked
  /** The roles this actor may assign (E-9). */
  const assignable = admin ? ['EVENT_COORDINATOR', 'VOLUNTEER'] : ['VOLUNTEER']
  // Only an entry the server identifies can be removed: a co-Coordinator's entry seen by a Coordinator carries
  // no assignment id (TD-40), and a Coordinator removes Volunteers only.
  const mayRemove = (s: EventStaffEntry) => mayAssign && s.assignment_id !== undefined && (admin || s.kind === 'VOLUNTEER')

  function notify(text: string) {
    setToast('')
    window.setTimeout(() => setToast(text), 50)
  }

  async function reloadEvent() {
    try {
      setEvent(await getEvent(event.id))
    } catch {
      /* the list stays as it was; the toast already said what happened */
    }
  }

  async function onSearch(e: FormEvent) {
    e.preventDefault()
    const text = q.trim()
    if (text.length < 2) return setHint('Enter at least 2 characters.')
    if (text.length > 100) return setHint('Enter at most 100 characters.')
    setHint(undefined)
    setSearch({ kind: 'loading' })
    try {
      const r = await lookupAccounts(text)
      setSearch({ kind: 'ready', results: r.results.filter((a) => assignable.includes(a.role)), truncated: r.truncated })
    } catch (error) {
      if (!(error instanceof ApiError)) return setSearch({ kind: 'error', message: 'Something went wrong. Try again.' })
      const shown = presentError(error)
      setSearch({ kind: 'error', message: shown.action === 'no-access' || error.code === 'VALIDATION_FAILED' ? (error.errors.q ?? error.message) : shown.message })
    }
  }

  async function onAssign(account: LookupResult) {
    const ok = await assign.run(async () => {
      await assignStaff(event.id, { account_id: account.id, ...(reason.trim() === '' ? {} : { reason: reason.trim() }) })
    })
    if (ok) {
      setReason('')
      setSearch({ kind: 'idle' })
      setQ('')
      notify(`${account.name} assigned.`)
      await reloadEvent()
    }
  }

  return (
    <>
      {!admin && <p>As an Event Coordinator you assign and remove Volunteers for this event.</p>}
      {event.staff.length === 0 ? (
        <p>No staff are assigned to this event.</p>
      ) : (
        <DataTable<EventStaffEntry>
          caption="Assigned staff"
          rows={event.staff}
          rowKey={(s) => s.assignment_id ?? `${s.kind}:${s.name}`}
          columns={[
            { header: 'Name', cell: (s) => s.name },
            { header: 'Role', cell: (s) => KIND_LABELS[s.kind] ?? s.kind },
            ...(admin ? [{ header: 'Email', cell: (s: EventStaffEntry) => s.email ?? '—' }] : []),
            // A Coordinator is not told a co-Coordinator's status (TD-40): no flag, no claim either way.
            { header: 'Status', cell: (s) => (s.effective === false ? <span className="badge badge-warn">Not effective</span> : s.effective === true ? 'Effective' : '—') },
            {
              header: 'Actions',
              cell: (s) =>
                mayRemove(s) ? (
                  <button type="button" className="button-secondary" aria-label={`Remove ${s.name}`} onClick={() => setRemoving(s)}>
                    Remove
                  </button>
                ) : (
                  '—'
                ),
            },
          ]}
        />
      )}
      {event.staff.some((s) => s.effective === false) && <p className="hint">A “not effective” assignment gives no access: the account&rsquo;s role changed or the account is not active.</p>}
      <Toast message={toast} />
      {locked && <p role="note">Staff cannot be changed on an archived or finalised event.</p>}
      {mayAssign && (
        <section aria-labelledby="assign-heading">
          <h3 id="assign-heading">Assign {admin ? 'staff' : 'a Volunteer'}</h3>
          <form role="search" onSubmit={onSearch} noValidate>
            <Field id="staff-q" label={admin ? 'Search Event Coordinators and Volunteers by name or email' : 'Search Volunteers by name or email'} type="search" value={q} onChange={(v) => { setQ(v); setHint(undefined) }} autoComplete="off" hint="At least 2 characters." error={hint} />
            <button type="submit">Search</button>
          </form>
          <ReasonField id="staff-reason" label="Reason (optional)" value={reason} onChange={setReason} error={assign.fieldErrors.reason} lead="Optional. It is recorded in the audit log." />
          <div aria-live="polite">
            {search.kind === 'loading' && 'Searching…'}
            {search.kind === 'ready' && (search.results.length === 0 ? 'No matching accounts found.' : `${search.results.length} ${search.results.length === 1 ? 'account' : 'accounts'} found.`)}
            {search.kind === 'ready' && search.truncated && ' More than 20 matches — refine your search.'}
          </div>
          {search.kind === 'error' && (
            <p role="alert" className="form-error">
              {search.message}
            </p>
          )}
          {search.kind === 'ready' && search.results.length > 0 && (
            <ul aria-label="Search results">
              {search.results.map((a) => (
                <li key={a.id}>
                  {a.name} ({ROLE_LABELS[a.role]}), {a.email}{' '}
                  <button type="button" className="button-secondary" aria-label={`Assign ${a.name}`} disabled={assign.disabled} onClick={() => void onAssign(a)}>
                    Assign
                  </button>
                </li>
              ))}
            </ul>
          )}
          <FormError message={assign.formError ?? assign.fieldErrors.account_id ?? null} />
          <RetryAfter message={assign.retry.message} wait={assign.retry.wait} />
        </section>
      )}
      <Dialog open={removing !== null} title={removing === null ? '' : `Remove ${removing.name}`} onClose={() => setRemoving(null)}>
        {removing !== null && (
          <RemoveForm
            entry={removing}
            eventId={event.id}
            onCancel={() => setRemoving(null)}
            onDone={() => {
              const name = removing.name
              setRemoving(null)
              notify(`${name} removed.`)
              void reloadEvent()
            }}
          />
        )}
      </Dialog>
    </>
  )
}

function RemoveForm({ entry, eventId, onCancel, onDone }: { entry: EventStaffEntry; eventId: number; onCancel: () => void; onDone: () => void }) {
  const form = useApiForm(['reason'])
  const [reason, setReason] = useState('')
  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    const assignmentId = entry.assignment_id
    if (assignmentId === undefined) return
    const ok = await form.run(async () => {
      await removeStaff(eventId, assignmentId, reason.trim() === '' ? undefined : reason.trim())
    })
    if (ok) onDone()
  }
  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <p>
        {entry.name} will no longer be assigned to this event. Their assignment is kept in the audit log.
      </p>
      <ReasonField id="remove-reason" label="Reason (optional)" value={reason} onChange={setReason} error={form.fieldErrors.reason} lead="Optional. It is recorded in the audit log." />
      <FormError message={form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>
          Remove from event
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onCancel}>
          Cancel
        </button>
      </p>
    </form>
  )
}
