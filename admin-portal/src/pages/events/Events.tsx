import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { listCatalog } from '../../api/catalog'
import type { CatalogItem } from '../../api/catalog'
import { createEvent, EVENT_STATES, listEvents, listExhibits } from '../../api/events'
import type { EventRecord, Exhibit } from '../../api/events'
import { ApiError } from '../../api/errors'
import type { Role } from '../../api/types'
import { can } from '../../auth/capabilities'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { Dialog } from '../../components/Dialog'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { PageHeading } from '../../components/PageHeading'
import { Pagination } from '../../components/Pagination'
import { RetryAfter } from '../../components/RetryAfter'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { useApiForm } from '../../hooks/useApiForm'
import { EventsGate, loadMessage, STATE_LABELS, StateBadge, windowText } from './eventShared'

// Plan 4.3 section 13: the Events list. An Admin sees every event; the server returns an Event Coordinator
// only the events assigned to them (E-11), so the portal does nothing special for the Coordinator.

const PAGE_SIZE = 25
const SLUG = /^[a-z0-9]+(-[a-z0-9]+)*$/

export const slugify = (title: string) =>
  title
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 80)
    .replace(/-+$/g, '')

type Load = { kind: 'loading' } | { kind: 'error'; message: string; noAccess: boolean } | { kind: 'ready'; rows: EventRecord[]; count: number }

export function Events() {
  return <EventsGate>{(role) => <EventList role={role} />}</EventsGate>
}

function EventList({ role }: { role: Role }) {
  const admin = can(role, 'MANAGE_EVENTS')
  const [state, setState] = useState('')
  const [exhibit, setExhibit] = useState('')
  const [category, setCategory] = useState('')
  // The server's `archived` filter takes true, false (its default) or all.
  const [archived, setArchived] = useState('false')
  const [q, setQ] = useState('')
  const [appliedQ, setAppliedQ] = useState('')
  const [page, setPage] = useState(1)
  const [load, setLoad] = useState<Load>({ kind: 'loading' })
  const [reload, setReload] = useState(0)
  const [quiet, setQuiet] = useState(false)
  const [pending, setPending] = useState(false)
  const [creating, setCreating] = useState(false)
  const [categories, setCategories] = useState<CatalogItem[]>([])
  const [exhibits, setExhibits] = useState<Exhibit[]>([])

  // The category and exhibit filters need Admin lists; a failure only drops those two filters.
  useEffect(() => {
    if (!admin) return
    let cancelled = false
    listCatalog('category', { page_size: 200 })
      .then((r) => !cancelled && setCategories(r.results))
      .catch(() => undefined)
    listExhibits({ page_size: 200 })
      .then((r) => !cancelled && setExhibits(r.results))
      .catch(() => undefined)
    return () => {
      cancelled = true
    }
  }, [admin])

  useEffect(() => {
    let cancelled = false
    if (!quiet) setLoad({ kind: 'loading' })
    setPending(true)
    listEvents({ state, exhibit, category, archived, q: appliedQ, page, page_size: PAGE_SIZE })
      .then((r) => {
        if (cancelled) return
        setPending(false)
        setLoad({ kind: 'ready', rows: r.results, count: r.count })
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setPending(false)
        if (error instanceof ApiError && error.code === 'NOT_FOUND' && page > 1) return setPage(1)
        setLoad({ kind: 'error', ...loadMessage(error) })
      })
    return () => {
      cancelled = true
    }
    // `quiet` only says how to show a reload; it must not trigger one.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state, exhibit, category, archived, appliedQ, page, reload])

  const filtered = useCallback(
    (set: (v: string) => void) => (v: string) => {
      setQuiet(false)
      setPage(1)
      set(v)
    },
    [],
  )

  return (
    <>
      <PageHeading>Events</PageHeading>
      {!admin && <p>These are the events assigned to you.</p>}
      {admin && (
        <p>
          Events that are not archived make up the current festival’s catalogue; published ones appear on the
          public website. Archived events are kept as history: choose them with the Archive filter.
        </p>
      )}
      {admin && (
        <p>
          <button type="button" onClick={() => setCreating(true)}>
            New event
          </button>{' '}
          <Link to="/events/exhibits" className="tap-link">
            Exhibits
          </Link>{' '}
          <Link to="/registrations/review-flags" className="tap-link">
            Eligibility flags
          </Link>
        </p>
      )}
      <form
        role="search"
        onSubmit={(e: FormEvent) => {
          e.preventDefault()
          setQuiet(false)
          setPage(1)
          setAppliedQ(q.trim())
          setReload((n) => n + 1)
        }}
        noValidate
      >
        <Field id="events-q" label="Search events" type="search" value={q} onChange={setQ} autoComplete="off" />
        <button type="submit">Search</button>
      </form>
      <SelectField id="events-state" label="State" value={state} onChange={filtered(setState)} options={[{ value: '', label: 'All states' }, ...EVENT_STATES.map((s) => ({ value: s, label: STATE_LABELS[s] }))]} />
      {admin && categories.length > 0 && (
        <SelectField id="events-category" label="Category" value={category} onChange={filtered(setCategory)} options={[{ value: '', label: 'All categories' }, ...categories.map((c) => ({ value: String(c.id), label: c.name }))]} />
      )}
      {admin && exhibits.length > 0 && (
        <SelectField id="events-exhibit" label="Exhibit" value={exhibit} onChange={filtered(setExhibit)} options={[{ value: '', label: 'All exhibits' }, ...exhibits.map((x) => ({ value: String(x.id), label: x.title }))]} />
      )}
      <SelectField
        id="events-archived"
        label="Archive"
        value={archived}
        onChange={filtered(setArchived)}
        options={[
          { value: 'false', label: 'Not archived' },
          { value: 'true', label: 'Archived only' },
          { value: 'all', label: 'All events' },
        ]}
      />
      {load.kind === 'loading' && <Loading />}
      {load.kind === 'error' && <ErrorState message={load.message} onRetry={load.noAccess ? undefined : () => { setQuiet(false); setReload((n) => n + 1) }} />}
      {load.kind === 'ready' && (
        <>
          {load.rows.length === 0 ? (
            <Empty>No events to show.</Empty>
          ) : (
            <DataTable<EventRecord>
              caption="Events"
              rows={load.rows}
              rowKey={(e) => e.id}
              busy={pending}
              columns={[
                { header: 'Title', cell: (e) => <Link to={`/events/${e.id}`}>{e.title}</Link> },
                { header: 'Exhibit', cell: (e) => e.exhibit?.title ?? '—' },
                { header: 'Category', cell: (e) => e.category?.name ?? '—' },
                { header: 'State', cell: (e) => <StateBadge event={e} /> },
                { header: 'Places', cell: (e) => `${e.places_taken + e.places_reserved} / ${e.capacity_limit ?? 'no limit'}` },
                { header: 'Registration window', cell: (e) => windowText(e, formatInstant) },
              ]}
            />
          )}
          <Pagination page={page} pageSize={PAGE_SIZE} count={load.count} busy={pending} onPage={(p) => { setQuiet(true); setPage(p) }} />
        </>
      )}
      <Dialog open={creating} title="New event" onClose={() => setCreating(false)}>
        <NewEventForm onCancel={() => setCreating(false)} />
      </Dialog>
    </>
  )
}

function NewEventForm({ onCancel }: { onCancel: () => void }) {
  const navigate = useNavigate()
  const form = useApiForm(['title', 'slug'])
  const [title, setTitle] = useState('')
  const [slug, setSlug] = useState('')
  const [touched, setTouched] = useState(false)
  const [local, setLocal] = useState<Record<string, string>>({})

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    const errors: Record<string, string> = {}
    if (title.trim() === '') errors.title = 'Enter a title.'
    if (!SLUG.test(slug) || slug.length > 80) errors.slug = 'Use lower-case letters, digits and single hyphens, up to 80 characters.'
    setLocal(errors)
    if (Object.keys(errors).length > 0) {
      form.clearErrors()
      window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
      return
    }
    let id = 0
    const ok = await form.run(async () => {
      id = (await createEvent({ title: title.trim(), slug })).id
    })
    if (ok) navigate(`/events/${id}`)
  }

  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <p>The event starts as a draft. Everything else is set on its Details page.</p>
      <Field
        id="new-event-title"
        label="Title"
        value={title}
        onChange={(v) => {
          setTitle(v)
          if (!touched) setSlug(slugify(v))
        }}
        error={local.title ?? form.fieldErrors.title}
        autoComplete="off"
      />
      <Field
        id="new-event-slug"
        label="Slug"
        value={slug}
        onChange={(v) => {
          setTouched(true)
          setSlug(v)
        }}
        error={local.slug ?? form.fieldErrors.slug}
        autoComplete="off"
        hint="Part of the public address. It is free to change until the event is first published."
      />
      <FormError message={form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>
          Create draft
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onCancel}>
          Cancel
        </button>
      </p>
    </form>
  )
}
