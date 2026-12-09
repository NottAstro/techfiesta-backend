import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router'
import { archiveExhibit, createExhibit, listExhibits, patchExhibit, restoreExhibit } from '../../api/events'
import type { Exhibit } from '../../api/events'
import { ApiError } from '../../api/errors'
import { DataTable } from '../../components/DataTable'
import { Dialog } from '../../components/Dialog'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { PageHeading } from '../../components/PageHeading'
import { Pagination } from '../../components/Pagination'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { useApiForm } from '../../hooks/useApiForm'
import { EventsGate, loadMessage } from './eventShared'
import { slugify } from './Events'

// Plan 4.3 section 13, "Exhibits" (Admin): list and editor; archive and restore with a required reason. The
// plan names the exhibit's fields (3.1) but not its JSON, so the response key `exhibit` and the field names
// are assumed. An exhibit with a live event cannot be archived: the server's message is shown.

const PAGE_SIZE = 25
const SLUG = /^[a-z0-9]+(-[a-z0-9]+)*$/
const WHOLE = /^\d+$/

type Dialogue = { kind: 'add' } | { kind: 'edit'; item: Exhibit } | { kind: 'archive' | 'restore'; item: Exhibit }
type Load = { kind: 'loading' } | { kind: 'error'; message: string; noAccess: boolean } | { kind: 'ready'; rows: Exhibit[]; count: number }

export function Exhibits() {
  return (
    <EventsGate adminOnly>
      {() => (
        <>
          <PageHeading>Exhibits</PageHeading>
          <p>
            <Link to="/events" className="tap-link">
              Back to events
            </Link>
          </p>
          <ExhibitList />
        </>
      )}
    </EventsGate>
  )
}

function ExhibitList() {
  const [page, setPage] = useState(1)
  const [q, setQ] = useState('')
  const [appliedQ, setAppliedQ] = useState('')
  const [archived, setArchived] = useState('false')
  const [load, setLoad] = useState<Load>({ kind: 'loading' })
  const [reload, setReload] = useState(0)
  const [quiet, setQuiet] = useState(false)
  const [pending, setPending] = useState(false)
  const [dialogue, setDialogue] = useState<Dialogue | null>(null)
  const [busy, setBusy] = useState(false)
  const [toast, setToast] = useState('')

  useEffect(() => {
    let cancelled = false
    if (!quiet) setLoad({ kind: 'loading' })
    setPending(true)
    listExhibits({ q: appliedQ, archived, page, page_size: PAGE_SIZE })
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
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [appliedQ, archived, page, reload])

  function notify(text: string) {
    setToast('')
    window.setTimeout(() => setToast(text), 50)
  }
  const close = () => setDialogue(null)
  const title = dialogue === null ? '' : dialogue.kind === 'add' ? 'Add exhibit' : dialogue.kind === 'edit' ? `Edit ${dialogue.item.title}` : `${dialogue.kind === 'archive' ? 'Archive' : 'Restore'} ${dialogue.item.title}`

  return (
    <>
      <p>
        <button type="button" onClick={() => setDialogue({ kind: 'add' })}>
          Add exhibit
        </button>
      </p>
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
        <Field id="exhibits-q" label="Search exhibits" type="search" value={q} onChange={setQ} autoComplete="off" />
        <button type="submit">Search</button>
      </form>
      <SelectField
        id="exhibits-archived"
        label="Show"
        value={archived}
        onChange={(v) => {
          setQuiet(false)
          setPage(1)
          setArchived(v)
        }}
        options={[
          { value: 'false', label: 'Not archived' },
          { value: 'true', label: 'Archived only' },
          { value: 'all', label: 'All exhibits' },
        ]}
      />
      {load.kind === 'loading' && <Loading />}
      {load.kind === 'error' && <ErrorState message={load.message} onRetry={load.noAccess ? undefined : () => { setQuiet(false); setReload((n) => n + 1) }} />}
      {load.kind === 'ready' && (
        <>
          {load.rows.length === 0 ? (
            <Empty>No exhibits to show.</Empty>
          ) : (
            <DataTable<Exhibit>
              caption="Exhibits"
              rows={load.rows}
              rowKey={(x) => x.id}
              busy={pending}
              columns={[
                { header: 'Title', cell: (x) => x.title },
                { header: 'Slug', cell: (x) => x.slug },
                { header: 'Order', cell: (x) => String(x.display_order) },
                { header: 'Status', cell: (x) => (x.archived_at === null ? 'Active' : <span className="badge badge-warn">Archived</span>) },
                {
                  header: 'Actions',
                  cell: (x) =>
                    x.archived_at === null ? (
                      <>
                        <button type="button" className="button-secondary" aria-label={`Edit ${x.title}`} onClick={() => setDialogue({ kind: 'edit', item: x })}>
                          Edit
                        </button>{' '}
                        <button type="button" className="button-secondary" aria-label={`Archive ${x.title}`} onClick={() => setDialogue({ kind: 'archive', item: x })}>
                          Archive
                        </button>
                      </>
                    ) : (
                      <button type="button" className="button-secondary" aria-label={`Restore ${x.title}`} onClick={() => setDialogue({ kind: 'restore', item: x })}>
                        Restore
                      </button>
                    ),
                },
              ]}
            />
          )}
          <Pagination page={page} pageSize={PAGE_SIZE} count={load.count} busy={pending} onPage={(p) => { setQuiet(true); setPage(p) }} />
        </>
      )}
      <Toast message={toast} />
      <Dialog open={dialogue !== null} title={title} onClose={() => !busy && close()} dismissOnEscape={!busy}>
        {dialogue !== null && (
          <ExhibitForm
            key={dialogue.kind === 'add' ? 'add' : `${dialogue.kind}-${dialogue.item.id}`}
            dialogue={dialogue}
            onBusy={setBusy}
            onCancel={close}
            onDone={(msg) => {
              close()
              notify(msg)
              setQuiet(true)
              setReload((n) => n + 1)
            }}
          />
        )}
      </Dialog>
    </>
  )
}

function ExhibitForm({ dialogue, onBusy, onCancel, onDone }: { dialogue: Dialogue; onBusy: (b: boolean) => void; onCancel: () => void; onDone: (message: string) => void }) {
  const item = dialogue.kind === 'add' ? null : dialogue.item
  const lifecycle = dialogue.kind === 'archive' || dialogue.kind === 'restore'
  const form = useApiForm(['title', 'slug', 'description', 'display_order', 'reason', 'version'])
  const [title, setTitle] = useState(item?.title ?? '')
  const [slug, setSlug] = useState(item?.slug ?? '')
  const [touched, setTouched] = useState(item !== null)
  const [description, setDescription] = useState(item?.description ?? '')
  const [order, setOrder] = useState(String(item?.display_order ?? 0))
  const [reason, setReason] = useState('')
  const [local, setLocal] = useState<Record<string, string>>({})

  useEffect(() => {
    onBusy(form.busy)
    return () => onBusy(false)
  }, [form.busy, onBusy])

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    const errors: Record<string, string> = {}
    if (!lifecycle) {
      if (title.trim() === '') errors.title = 'Enter a title.'
      if (!SLUG.test(slug) || slug.length > 80) errors.slug = 'Use lower-case letters, digits and single hyphens, up to 80 characters.'
      if (!WHOLE.test(order.trim())) errors.display_order = 'Enter a whole number of 0 or more.'
    }
    if (lifecycle && reason.trim() === '') errors.reason = 'A reason is required.'
    setLocal(errors)
    if (Object.keys(errors).length > 0) {
      form.clearErrors()
      window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
      return
    }
    let message = ''
    const ok = await form.run(async () => {
      if (dialogue.kind === 'add') {
        await createExhibit({ title: title.trim(), slug, description, display_order: Number(order.trim()) })
        message = `Added ${title.trim()}.`
      } else if (dialogue.kind === 'archive') {
        await archiveExhibit(dialogue.item.id, { version: dialogue.item.version, reason: reason.trim() })
        message = `${dialogue.item.title} archived.`
      } else if (dialogue.kind === 'restore') {
        await restoreExhibit(dialogue.item.id, { version: dialogue.item.version, reason: reason.trim() })
        message = `${dialogue.item.title} restored.`
      } else {
        const body: Record<string, unknown> & { version: number } = { version: dialogue.item.version }
        if (title.trim() !== dialogue.item.title) body.title = title.trim()
        if (slug !== dialogue.item.slug) body.slug = slug
        if (description !== dialogue.item.description) body.description = description
        if (Number(order.trim()) !== dialogue.item.display_order) body.display_order = Number(order.trim())
        if (Object.keys(body).length === 1) throw new ApiError({ status: 400, code: 'VALIDATION_FAILED', message: 'Change at least one field.' })
        if (reason.trim() !== '') body.reason = reason.trim() // assumed optional, as for events
        await patchExhibit(dialogue.item.id, body)
        message = `Saved ${title.trim()}.`
      }
    })
    if (ok) onDone(message)
  }

  const errorOf = (k: string) => local[k] ?? form.fieldErrors[k]

  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      {lifecycle ? (
        <p>{dialogue.kind === 'archive' ? `${item?.title} will be hidden. An exhibit with live events cannot be archived. Nothing is deleted.` : `${item?.title} will be active again.`}</p>
      ) : (
        <>
          <Field
            id="exhibit-title"
            label="Title"
            value={title}
            onChange={(v) => {
              setTitle(v)
              if (!touched) setSlug(slugify(v))
            }}
            error={errorOf('title')}
            autoComplete="off"
          />
          <Field id="exhibit-slug" label="Slug" value={slug} onChange={(v) => { setTouched(true); setSlug(v) }} error={errorOf('slug')} autoComplete="off" hint="Lower-case letters, digits and single hyphens." />
          <Field id="exhibit-description" label="Description" multiline rows={5} value={description} onChange={setDescription} error={errorOf('description')} hint="Markdown source, not HTML." />
          <Field id="exhibit-order" label="Display order" value={order} onChange={setOrder} error={errorOf('display_order')} inputMode="numeric" autoComplete="off" hint="0 to 100000. Lower numbers come first." />
        </>
      )}
      {(lifecycle || dialogue.kind === 'edit') && (
        <ReasonField id="exhibit-reason" label={lifecycle ? 'Reason' : 'Reason (optional)'} value={reason} onChange={setReason} error={errorOf('reason')} lead={lifecycle ? 'Required. It is recorded in the audit log.' : 'Optional. It is recorded in the audit log.'} />
      )}
      <FormError message={form.formError ?? form.fieldErrors.version ?? null} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>
          {dialogue.kind === 'add' ? 'Add' : dialogue.kind === 'archive' ? 'Archive' : dialogue.kind === 'restore' ? 'Restore' : 'Save'}
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onCancel}>
          Cancel
        </button>
      </p>
    </form>
  )
}
