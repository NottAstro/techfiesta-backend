import { useCallback, useEffect, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { Link, NavLink, useLocation } from 'react-router'
import { previewTypeOf, previewUrl } from '../../api/blobs'
import { fetchAdminImage } from '../../api/content'
import type { Body, ContentImage } from '../../api/content'
import { ApiError } from '../../api/errors'
import type { Page } from '../../api/types'
import { formatInstant } from '../../auth/roleLabels'
import { Dialog } from '../../components/Dialog'
import { FormError } from '../../components/FormError'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { ErrorState, Loading } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { useApiForm } from '../../hooks/useApiForm'
import { parseId } from '../events/eventShared'
import { ConflictNotice, errorMessage } from '../settings/festivalShared'

// Slice 4.2a portal screens (plan section 13). Every screen is gated by MANAGE_CONTENT (Admin only) through the
// Content navigation item, so NavGate checks "/content" for all of them. Hiding is a convenience (FR-RBAC-3):
// the backend answers 403 either way and its message is shown.

export const CONTENT_LINKS = [
  { to: '/content', label: 'Overview', end: true },
  { to: '/content/sponsors', label: 'Sponsors', end: false },
  { to: '/content/sponsor-tiers', label: 'Sponsor tiers', end: true },
  { to: '/content/speakers', label: 'Speakers and judges', end: false },
  { to: '/content/faq', label: 'FAQ', end: false },
] as const

export function ContentNav() {
  return (
    <nav aria-label="Content sections">
      <ul className="inline-list">
        {CONTENT_LINKS.map((l) => (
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

/** Shell for a Content page: the gate, the heading, the section links. */
export function ContentPageShell({ title, children }: { title: string; children: ReactNode }) {
  return (
    <NavGate path="/content">
      {() => (
        <>
          <PageHeading>{title}</PageHeading>
          <ContentNav />
          {children}
        </>
      )}
    </NavGate>
  )
}

/** The note under a Markdown field. The portal never renders Markdown: the field shows its source. */
export const MARKDOWN_NOTE = 'Markdown source. HTML is not shown. Links must start with https:// or mailto:, and images are not accepted.'
export const OPTIONAL_REASON_LEAD = 'Optional.'
export const WHOLE = /^\d+$/
export const SPEAKER_CONSENT = "Publish only with the speaker's consent."

/** A notice passed through the router state by the page that navigated here (after a create or a delete). */
export function useNavNotice(): string {
  const state = useLocation().state as { notice?: unknown } | null
  const notice = typeof state?.notice === 'string' ? state.notice : ''
  const [text, setText] = useState('')
  useEffect(() => {
    if (notice === '') return
    const timer = window.setTimeout(() => setText(notice), 50)
    return () => window.clearTimeout(timer)
  }, [notice])
  return text
}

// ---- A list that reloads ----------------------------------------------------------------------------------

export type ListLoad<T> = { kind: 'loading' } | { kind: 'error'; message: string; noAccess: boolean } | { kind: 'ready'; rows: T[]; count: number }

/** Fetches a page whenever `deps` change or `reload()` is called. Rows stay on screen while the next load runs. A
 *  404 past the last page (after a delete) returns to page 1. */
export function useRemoteList<T>(fetcher: () => Promise<Page<T>>, deps: readonly unknown[], page: number, setPage: (page: number) => void) {
  const [load, setLoad] = useState<ListLoad<T>>({ kind: 'loading' })
  const [pending, setPending] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const latest = useRef(fetcher)
  latest.current = fetcher

  useEffect(() => {
    let cancelled = false
    setPending(true)
    latest.current()
      .then((r) => {
        if (cancelled) return
        setPending(false)
        setLoad({ kind: 'ready', rows: r.results, count: r.count })
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setPending(false)
        if (error instanceof ApiError && error.code === 'NOT_FOUND' && page > 1) return setPage(1)
        setLoad({ kind: 'error', ...errorMessage(error) })
      })
    return () => {
      cancelled = true
    }
    // `page` and `setPage` are read only for the past-the-end fallback; `page` is also in `deps` where it matters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [attempt, ...deps])

  return {
    load,
    pending,
    reload: useCallback(() => setAttempt((n) => n + 1), []),
    retry: useCallback(() => {
      setLoad({ kind: 'loading' })
      setAttempt((n) => n + 1)
    }, []),
  }
}

export function ListStates<T>({ list, children }: { list: ReturnType<typeof useRemoteList<T>>; children: (rows: T[], count: number) => ReactNode }) {
  const { load } = list
  return (
    <>
      {load.kind === 'loading' && <Loading />}
      {load.kind === 'error' && <ErrorState message={load.message} onRetry={load.noAccess ? undefined : list.retry} />}
      {load.kind === 'ready' && children(load.rows, load.count)}
    </>
  )
}

// ---- Loading one record -----------------------------------------------------------------------------------

type RecordLoad<R> = { kind: 'loading' } | { kind: 'error'; message: string; noAccess: boolean } | { kind: 'ready'; record: R | null }

/** `/content/<thing>/:id`: "new" opens an empty editor, a number loads that record, anything else is "not found". */
export function RecordLoader<R>({ idParam, noun, backTo, backLabel, get, children }: { idParam: string | undefined; noun: string; backTo: string; backLabel: string; get: (id: number) => Promise<R>; children: (record: R | null) => ReactNode }) {
  const id = idParam === 'new' ? 'new' : parseId(idParam)
  const [load, setLoad] = useState<RecordLoad<R>>(id === 'new' ? { kind: 'ready', record: null } : { kind: 'loading' })
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (id === null) return
    if (id === 'new') return setLoad({ kind: 'ready', record: null })
    let cancelled = false
    setLoad({ kind: 'loading' })
    get(id)
      .then((record) => {
        if (!cancelled) setLoad({ kind: 'ready', record })
      })
      .catch((error: unknown) => {
        if (cancelled) return
        const m = errorMessage(error)
        const notFound = error instanceof ApiError && error.code === 'NOT_FOUND'
        setLoad({ kind: 'error', message: m.message, noAccess: m.noAccess || notFound })
      })
    return () => {
      cancelled = true
    }
    // `get` is a module function: it never changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, attempt])
  if (id === null) {
    return (
      <p role="alert" className="form-error">
        There is no such {noun}.{' '}
        <Link to={backTo} className="tap-link">
          {backLabel}
        </Link>
      </p>
    )
  }
  return (
    <>
      <p>
        <Link to={backTo} className="tap-link">
          {backLabel}
        </Link>
      </p>
      {load.kind === 'loading' && <Loading />}
      {load.kind === 'error' && <ErrorState message={load.message} onRetry={load.noAccess ? undefined : () => setAttempt((n) => n + 1)} />}
      {load.kind === 'ready' && children(load.record)}
    </>
  )
}

// ---- The editing state shared by the three record editors ------------------------------------------------

export type FormValues = Record<string, string | boolean | string[]>
type Stamped = { id: number; version: number }

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b)

/** A field the user has not edited adopts the fresh value; an edited one is kept (as the Festival screen does). */
export function rebaseForm<F extends FormValues>(cur: F, old: F, fresh: F): F {
  const next: FormValues = { ...cur }
  for (const key of Object.keys(fresh)) if (same(cur[key], old[key])) next[key] = fresh[key] as string | boolean | string[]
  return next as F
}

export const differingKeys = (a: FormValues, b: FormValues): string[] => Object.keys(a).filter((k) => !same(a[k], b[k]))

export interface EditorConfig<R extends Stamped, F extends FormValues> {
  record: R | null
  noun: string
  toForm: (record: R | null) => F
  /** Validate the form and build the request body: every field on create, only the changed fields on edit. */
  toBody: (f: F, base: F | null) => { body: Body; errors: Record<string, string> }
  inputs: readonly string[]
  labels: Record<string, string>
  get: (id: number) => Promise<R>
  create: (body: Body) => Promise<R>
  patch: (id: number, body: Body) => Promise<R>
  onCreated: (record: R) => void
  /** Called after a successful edit (a dialog closes here). */
  onSaved?: (record: R) => void
}

export function useRecordEditor<R extends Stamped, F extends FormValues>(cfg: EditorConfig<R, F>) {
  const [record, setRecord] = useState<R | null>(cfg.record)
  const [f, setF] = useState<F>(() => cfg.toForm(cfg.record))
  const [reason, setReason] = useState('')
  const [local, setLocal] = useState<Record<string, string>>({})
  const [conflict, setConflict] = useState<{ n: number; keys: string[] } | null>(null)
  const [toast, setToast] = useState('')
  const form = useApiForm([...cfg.inputs, 'reason', 'version'])
  const sent = useRef(0)
  const cfgRef = useRef(cfg)
  cfgRef.current = cfg

  const notify = useCallback((text: string) => {
    setToast('')
    window.setTimeout(() => setToast(text), 50)
  }, [])

  const set = <K extends keyof F>(key: K, value: F[K]) => setF((cur) => ({ ...cur, [key]: value }))

  /** The record changed elsewhere (a 409): reload it, keep the user's edited fields, name what differs. */
  const reloadAfterConflict = useCallback(async () => {
    const c = cfgRef.current
    if (record === null) return
    const old = c.toForm(record)
    const fresh = await c.get(record.id)
    const now = c.toForm(fresh)
    sent.current += 1
    setConflict({ n: sent.current, keys: differingKeys(old, now) })
    setRecord(fresh)
    setF((cur) => rebaseForm(cur, old, now))
  }, [record])

  /** A new copy of the record after something other than the text form changed it (an image). The text edits stay. */
  const adopt = useCallback((next: R) => {
    setRecord(next)
  }, [])

  async function submit(event: FormEvent) {
    event.preventDefault()
    setConflict(null)
    const base = record === null ? null : cfg.toForm(record)
    const { body, errors } = cfg.toBody(f, base)
    if (reason.length > 2000) errors.reason = 'Must be at most 2,000 characters.'
    setLocal(errors)
    if (Object.keys(errors).length > 0) {
      form.clearErrors()
      window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
      return
    }
    if (record !== null && Object.keys(body).length === 0) {
      form.clearErrors()
      form.setFormError('Change at least one field.')
      return
    }
    const why = reason.trim()
    let saved: R | null = null
    const ok = await form.run(async () => {
      try {
        const payload: Body = record === null ? { ...body } : { ...body, version: record.version }
        if (why !== '') payload.reason = why
        saved = record === null ? await cfg.create(payload) : await cfg.patch(record.id, payload)
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          try {
            await reloadAfterConflict()
          } catch {
            /* the 409 message below still shows */
          }
        }
        throw error
      }
    })
    if (ok && saved !== null) {
      const next: R = saved
      if (record === null) return cfg.onCreated(next)
      setRecord(next)
      setF(cfg.toForm(next))
      setReason('')
      notify(`Saved. Now at version ${next.version}.`)
      cfg.onSaved?.(next)
    }
  }

  const errorOf = (key: string): string | undefined => local[key] || form.fieldErrors[key] || undefined
  return { record, f, set, reason, setReason, local, conflict, toast, notify, form, submit, errorOf, reloadAfterConflict, adopt }
}

/** The shared footer of an editor form: the reason, the conflict notice, errors, and the live regions. */
export function EditorFooter({ editor, labels, reasonId }: { editor: Pick<ReturnType<typeof useRecordEditor>, 'reason' | 'setReason' | 'conflict' | 'toast' | 'form' | 'errorOf'>; labels: Record<string, string>; reasonId: string }) {
  const { form, conflict } = editor
  return (
    <>
      <ReasonField id={reasonId} value={editor.reason} onChange={editor.setReason} error={editor.errorOf('reason')} lead={OPTIONAL_REASON_LEAD} />
      {conflict !== null && <ConflictNotice key={conflict.n} keys={conflict.keys} labels={labels} />}
      {conflict === null && <FormError message={form.formError} />}
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <Toast message={editor.toast} />
    </>
  )
}

// ---- Delete: a reason is required -------------------------------------------------------------------------

interface DeleteDialogProps {
  open: boolean
  title: string
  intro: ReactNode
  onClose: () => void
  /** Sends the DELETE with `reason`; it throws the ApiError when the server refuses. */
  onDelete: (reason: string) => Promise<unknown>
  onDone: () => void
  /** The record changed elsewhere (409): the caller reloads and tells the user. */
  onStale: () => void
}

export function DeleteDialog({ open, title, intro, onClose, onDelete, onDone, onStale }: DeleteDialogProps) {
  const [busy, setBusy] = useState(false)
  return (
    <Dialog open={open} title={title} onClose={() => !busy && onClose()} dismissOnEscape={!busy}>
      {open && <DeleteForm intro={intro} onBusy={setBusy} onCancel={onClose} onDelete={onDelete} onDone={onDone} onStale={onStale} />}
    </Dialog>
  )
}

function DeleteForm({ intro, onBusy, onCancel, onDelete, onDone, onStale }: Pick<DeleteDialogProps, 'intro' | 'onDelete' | 'onDone' | 'onStale'> & { onBusy: (b: boolean) => void; onCancel: () => void }) {
  const form = useApiForm(['reason', 'version'])
  const [reason, setReason] = useState('')
  const [local, setLocal] = useState<Record<string, string>>({})

  useEffect(() => {
    onBusy(form.busy)
    return () => onBusy(false)
  }, [form.busy, onBusy])

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (reason.trim() === '') {
      setLocal({ reason: 'A reason is required.' })
      form.clearErrors()
      window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
      return
    }
    setLocal({})
    let stale = false
    const ok = await form.run(async () => {
      try {
        await onDelete(reason.trim())
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) stale = true
        throw error
      }
    })
    if (ok) onDone()
    else if (stale) onStale()
  }

  const errorOf = (k: string) => local[k] ?? form.fieldErrors[k]
  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      {intro}
      <ReasonField id="delete-reason" value={reason} onChange={setReason} error={errorOf('reason')} lead="Required. It is recorded in the audit log." />
      <FormError message={form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>
          Delete
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onCancel}>
          Cancel
        </button>
      </p>
    </form>
  )
}

// ---- Image upload (logo, photo) ---------------------------------------------------------------------------

export const IMAGE_TYPES = ['image/png', 'image/jpeg'] as const
export const MAX_IMAGE_BYTES = 1_048_576
export const IMAGE_NOTE = 'PNG or JPEG, at most 1 MB and 4,096 × 4,096 pixels; SVG is not accepted; photo metadata is removed.'

/** The client-side check. The server stays authoritative; this only spares a pointless upload. */
export function imageProblem(file: File): string | null {
  if (!(IMAGE_TYPES as readonly string[]).includes(file.type)) return 'Choose a PNG or JPEG image. SVG, GIF, WebP and PDF are not accepted.'
  if (file.size < 1) return 'The file is empty.'
  if (file.size > MAX_IMAGE_BYTES) return 'The image is larger than 1 MB.'
  return null
}

const cap = (s: string) => `${s.slice(0, 1).toUpperCase()}${s.slice(1)}`

type Preview = { kind: 'none' } | { kind: 'loading' } | { kind: 'unavailable' } | { kind: 'ready'; url: string }

interface ImagePanelProps<R> {
  field: 'logo' | 'photo'
  /** The saved record's name: the image's alt text. */
  ownerName: string
  image: ContentImage | null
  version: number
  upload: (file: File, version: number, reason: string) => Promise<R>
  remove: (version: number, reason: string) => Promise<R>
  onRecord: (record: R) => void
  onStale: () => void
}

/** The preview (through the admin route, A-9), upload, and remove for one image. Uploads are multipart. */
export function ImagePanel<R>({ field, ownerName, image, version, upload, remove, onRecord, onStale }: ImagePanelProps<R>) {
  const noun = field === 'logo' ? 'logo' : 'photo'
  const [preview, setPreview] = useState<Preview>({ kind: 'none' })
  const [file, setFile] = useState<File | null>(null)
  const [fileProblem, setFileProblem] = useState<string | null>(null)
  const [inputKey, setInputKey] = useState(0)
  const [reason, setReason] = useState('')
  const [toast, setToast] = useState('')
  const form = useApiForm([field, 'reason', 'version'])
  const url = image?.url ?? null

  useEffect(() => {
    if (url === null) return setPreview({ kind: 'none' })
    let cancelled = false
    let objectUrl: string | null = null
    setPreview({ kind: 'loading' })
    fetchAdminImage(url)
      .then(({ blob, contentType }) => {
        if (cancelled) return
        const type = previewTypeOf(contentType)
        if (type === null) return setPreview({ kind: 'unavailable' })
        objectUrl = previewUrl(blob, type)
        setPreview({ kind: 'ready', url: objectUrl })
      })
      .catch(() => {
        if (!cancelled) setPreview({ kind: 'unavailable' })
      })
    return () => {
      cancelled = true
      if (objectUrl !== null) URL.revokeObjectURL(objectUrl)
    }
  }, [url])

  function notify(text: string) {
    setToast('')
    window.setTimeout(() => setToast(text), 50)
  }

  function onPick(picked: File | null) {
    form.clearErrors()
    if (picked === null) {
      setFile(null)
      return setFileProblem(null)
    }
    const problem = imageProblem(picked)
    setFileProblem(problem)
    setFile(problem === null ? picked : null)
  }

  async function run(action: () => Promise<R>, done: string) {
    let stale = false
    let result: R | null = null
    const ok = await form.run(async () => {
      try {
        result = await action()
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) stale = true
        throw error
      }
    })
    if (ok && result !== null) {
      onRecord(result)
      setFile(null)
      setInputKey((n) => n + 1)
      setReason('')
      notify(done)
    } else if (stale) onStale()
  }

  const onUpload = (event: FormEvent) => {
    event.preventDefault()
    if (file === null) {
      setFileProblem((p) => p ?? `Choose a ${noun} file first.`)
      return
    }
    void run(() => upload(file, version, reason.trim()), `${cap(noun)} uploaded.`)
  }

  const problem = fileProblem ?? form.fieldErrors[field]
  const inputId = `image-${field}`
  const described = [problem ? `${inputId}-error` : null, `${inputId}-hint`].filter(Boolean).join(' ')
  return (
    <section aria-labelledby={`${inputId}-heading`}>
      <h2 id={`${inputId}-heading`}>{cap(noun)}</h2>
      {image === null && <p>No {noun} yet.</p>}
      {image !== null && (
        <>
          {preview.kind === 'loading' && <p role="status">Loading the {noun}…</p>}
          {preview.kind === 'unavailable' && <p role="alert">The {noun} could not be displayed.</p>}
          {preview.kind === 'ready' && (
            <p>
              <img src={preview.url} alt={`${ownerName} ${noun}`} className="content-preview" />
            </p>
          )}
          <p className="hint">
            Stored: {image.content_type}, {image.width} × {image.height} pixels, {Math.max(1, Math.round(image.byte_size / 1024))} KB, uploaded {formatInstant(image.uploaded_at)}.
          </p>
        </>
      )}
      <form onSubmit={onUpload} noValidate>
        <div className="field">
          <label htmlFor={inputId}>{image === null ? `Upload ${noun}` : `Replace ${noun}`}</label>
          <input
            key={inputKey}
            id={inputId}
            name={field}
            type="file"
            accept="image/png,image/jpeg"
            aria-invalid={problem ? true : undefined}
            aria-describedby={described}
            onChange={(e) => onPick(e.target.files?.[0] ?? null)}
          />
          <p id={`${inputId}-hint`} className="hint">
            {IMAGE_NOTE}
          </p>
          {problem && (
            <p id={`${inputId}-error`} className="field-error">
              {problem}
            </p>
          )}
        </div>
        <ReasonField id={`${inputId}-reason`} label={`Reason for the ${noun} change`} value={reason} onChange={setReason} error={form.fieldErrors.reason} lead={OPTIONAL_REASON_LEAD} />
        {form.formError !== null && <FormError message={form.formError} />}
        <RetryAfter message={form.retry.message} wait={form.retry.wait} />
        <p>
          <button type="submit" disabled={form.disabled}>
            {image === null ? 'Upload' : 'Replace'}
          </button>
          {image !== null && (
            <>
              {' '}
              <button type="button" className="button-secondary" disabled={form.disabled} onClick={() => void run(() => remove(version, reason.trim()), `${cap(noun)} removed.`)}>
                Remove {noun}
              </button>
            </>
          )}
        </p>
        <Toast message={toast} />
      </form>
    </section>
  )
}
