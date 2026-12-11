import { useCallback, useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useParams } from 'react-router'
import { getEmailTemplate, listEmailTemplateVersions, previewEmailTemplate, resetEmailTemplate, saveEmailTemplate } from '../../api/emailTemplates'
import type { TemplateDetail, TemplateVersion } from '../../api/emailTemplates'
import { ApiError } from '../../api/errors'
import { presentError } from '../../api/messages'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { Dialog } from '../../components/Dialog'
import { Field } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { Pagination } from '../../components/Pagination'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { useApiForm } from '../../hooks/useApiForm'
import { useRetryAfter } from '../../hooks/useRetryAfter'
import { KindBadge, versionText } from './EmailTemplates'
import { ConflictNotice, errorMessage, SettingsPageShell } from './festivalShared'

// Plan 4.7a section 13 and review round 1: the template editor. Everything the API sends is rendered as text.

const HISTORY_PAGE = 10
const FIELD_LABELS: Record<string, string> = { subject: 'Subject', body: 'Body' }
const REASON_LEAD = 'Required. No personal data or credentials.'

interface Texts {
  subject: string
  body: string
}
const textsOf = (t: TemplateDetail): Texts => ({ subject: t.current.subject, body: t.current.body })

/** A field the user has not edited adopts the fresh value; an edited one is kept (as the Festival screen does). */
const rebase = (cur: Texts, old: Texts, fresh: Texts): Texts => ({
  subject: cur.subject === old.subject ? fresh.subject : cur.subject,
  body: cur.body === old.body ? fresh.body : cur.body,
})

type Load = { kind: 'loading' } | { kind: 'error'; message: string; noAccess: boolean } | { kind: 'ready'; detail: TemplateDetail }

export function EmailTemplateEditor() {
  const { key = '' } = useParams()
  return (
    <SettingsPageShell title="Email template">
      <EditorLoader key={key} templateKey={key} />
    </SettingsPageShell>
  )
}

function EditorLoader({ templateKey }: { templateKey: string }) {
  const [load, setLoad] = useState<Load>({ kind: 'loading' })
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let cancelled = false
    setLoad({ kind: 'loading' })
    getEmailTemplate(templateKey)
      .then((r) => {
        if (!cancelled) setLoad({ kind: 'ready', detail: r.template })
      })
      .catch((error: unknown) => {
        if (!cancelled) setLoad({ kind: 'error', ...errorMessage(error) })
      })
    return () => {
      cancelled = true
    }
  }, [templateKey, attempt])
  return (
    <>
      {load.kind === 'loading' && <Loading />}
      {load.kind === 'error' && <ErrorState message={load.message} onRetry={load.noAccess ? undefined : () => setAttempt((n) => n + 1)} />}
      {load.kind === 'ready' && <Editor initial={load.detail} />}
    </>
  )
}

function Editor({ initial }: { initial: TemplateDetail }) {
  const key = initial.key
  const [base, setBase] = useState(initial)
  const [f, setF] = useState<Texts>(() => textsOf(initial))
  const [reason, setReason] = useState('')
  const [local, setLocal] = useState<Record<string, string>>({})
  const [conflict, setConflict] = useState<{ n: number; keys: string[] } | null>(null)
  const [toast, setToast] = useState('')
  const [preview, setPreview] = useState<Texts | null>(null)
  const [previewErrors, setPreviewErrors] = useState<Record<string, string>>({})
  const [previewMessage, setPreviewMessage] = useState<string | null>(null)
  const [previewBusy, setPreviewBusy] = useState(false)
  const previewRetry = useRetryAfter()
  const [historyKey, setHistoryKey] = useState(0)
  const [resetOpen, setResetOpen] = useState(false)
  const [resetBusy, setResetBusy] = useState(false)
  const form = useApiForm(['subject', 'body', 'reason', 'version'])
  const sent = useRef(0)
  const subjectRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
  }, [previewErrors, form.formRef])

  // The delayed toast is cleared on unmount so it cannot fire after the page (or a test's jsdom) is gone.
  const toastTimer = useRef<number | undefined>(undefined)
  useEffect(() => () => window.clearTimeout(toastTimer.current), [])
  function notify(text: string) {
    setToast('')
    window.clearTimeout(toastTimer.current)
    toastTimer.current = window.setTimeout(() => setToast(text), 50)
  }

  const reloadBase = useCallback(async () => {
    const fresh = (await getEmailTemplate(key)).template
    setBase(fresh)
    return fresh
  }, [key])

  /** After a 409 on save or reset: reload, keep the user's edited fields, adopt the fresh text for the others,
   * and name what changed (ET-10; a reset's 409 must not leave stale text to overwrite the newer version). */
  const rebaseAfterConflict = useCallback(async () => {
    const old = textsOf(base)
    const fresh = await reloadBase()
    sent.current += 1
    const now = textsOf(fresh)
    setConflict({ n: sent.current, keys: (['subject', 'body'] as const).filter((k) => old[k] !== now[k]) })
    setF((cur) => rebase(cur, old, now))
    setHistoryKey((n) => n + 1)
    return fresh
  }, [base, reloadBase])

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    setConflict(null)
    setPreviewErrors({})
    const errors: Record<string, string> = {}
    if (f.subject.trim() === '') errors.subject = 'Enter a subject.'
    if (f.body.trim() === '') errors.body = 'Enter the body.'
    if (reason.trim() === '') errors.reason = 'A reason is required.'
    setLocal(errors)
    if (Object.keys(errors).length > 0) {
      form.clearErrors()
      window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
      return
    }
    let saved: TemplateDetail | null = null
    const ok = await form.run(async () => {
      try {
        saved = (await saveEmailTemplate(key, { version: base.current.version, subject: f.subject, body: f.body, reason: reason.trim() })).template
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          // Reload the current text and keep the user's edits for the fields they changed.
          try {
            await rebaseAfterConflict()
          } catch {
            /* the 409 message below still shows */
          }
        }
        throw error
      }
    })
    if (ok && saved !== null) {
      const next: TemplateDetail = saved
      setBase(next)
      setF(textsOf(next))
      setReason('')
      setPreview(null)
      setHistoryKey((n) => n + 1)
      notify(`Template saved. Now at version ${next.current.version}.`)
    }
  }

  async function onPreview() {
    if (previewBusy || previewRetry.wait > 0) return
    setPreviewBusy(true)
    setPreviewErrors({})
    setPreviewMessage(null)
    setLocal((l) => ({ ...l, subject: '', body: '' }))
    previewRetry.clear()
    try {
      const r = await previewEmailTemplate(key, { subject: f.subject, body: f.body })
      setPreview(r.preview)
    } catch (error) {
      setPreview(null)
      if (!(error instanceof ApiError)) return setPreviewMessage('Something went wrong. Try again.')
      const shown = presentError(error)
      if (shown.action === 'rate-limited') return previewRetry.start(error.retryAfter)
      const own: Record<string, string> = {}
      const other: string[] = []
      for (const [k, text] of Object.entries(error.errors)) {
        if (k === 'subject' || k === 'body') own[k] = text
        else other.push(text)
      }
      setPreviewErrors(own)
      if (other.length > 0 || Object.keys(own).length === 0) setPreviewMessage(other.join(' ') || (shown.action === 'no-access' || error.code === 'VALIDATION_FAILED' ? error.message : shown.message))
    } finally {
      setPreviewBusy(false)
    }
  }

  function loadVersion(v: TemplateVersion) {
    // A reset version has no text of its own; it stands for the built-in text.
    setF(v.uses_default || v.subject === null || v.body === null ? { ...base.built_in } : { subject: v.subject, body: v.body })
    setPreview(null)
    setConflict(null)
    form.clearErrors()
    setLocal({})
    setPreviewErrors({})
    notify(`Version ${v.version} loaded into the editor. It is not saved until you save.`)
    subjectRef.current?.focus()
  }

  const errorOf = (k: string) => local[k] || form.fieldErrors[k] || previewErrors[k] || undefined
  const current = base.current
  const subjectNames = base.placeholders.filter((p) => p.in_subject).map((p) => p.name)

  return (
    <>
      <p>
        <Link to="/settings/email-templates" className="tap-link">Back to email templates</Link>
      </p>
      <h2 tabIndex={-1}>
        {base.label} <KindBadge kind={base.kind} /> {!current.valid && <span className="badge badge-warn">Invalid: built-in in use</span>}
      </h2>
      <p>
        Sent when: {base.trigger}. In use: {versionText({ source: current.source, version: current.version })}.
        {current.changed_at ? ` Last changed ${formatInstant(current.changed_at)}${current.changed_by ? ` by ${current.changed_by.full_name}` : ''}.` : ''}
      </p>
      <p role="note">Applies to every email sent from now on, including queued ones.</p>
      {!current.valid && (
        <div role="alert" className="form-error">
          <p>The saved text no longer passes the checks, so the built-in text is sent instead. Fix it and save again.</p>
          {Object.keys(current.problems).length > 0 && (
            <ul>
              {Object.entries(current.problems).map(([field, message]) => (
                <li key={field}>
                  {field === 'subject' ? 'Subject' : field === 'body' ? 'Body' : field}: {message}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      <section aria-labelledby="tpl-placeholders">
        <h3 id="tpl-placeholders">Placeholders</h3>
        <p className="hint">Write a placeholder as {'{{ name }}'}. Only the placeholders listed here can be used.</p>
        <ul>
          {base.placeholders.map((p) => (
            <li key={p.name}>
              <code>{`{{ ${p.name} }}`}</code>: {p.description}
              {p.required ? ' Required in the body.' : ''}
              {p.in_subject ? ' Allowed in the subject.' : ''}
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="tpl-rules">
        <h3 id="tpl-rules">Rules{base.kind === 'CREDENTIAL' ? ' for credential emails' : base.kind === 'SECURITY' ? ' for security emails' : ''}</h3>
        {base.rules.length === 0 ? (
          <p>No extra rules.</p>
        ) : (
          <ul>
            {base.rules.map((r, i) => (
              <li key={i}>{r}</li>
            ))}
          </ul>
        )}
      </section>

      <form ref={form.formRef} onSubmit={onSubmit} noValidate>
        <p>Version {current.version}. Saving creates version {current.version + 1}.</p>
        <Field
          id="tpl-subject"
          label="Subject"
          value={f.subject}
          onChange={(v) => setF((s) => ({ ...s, subject: v }))}
          error={errorOf('subject')}
          inputRef={subjectRef}
          autoComplete="off"
          hint={`One line, up to 200 characters. ${subjectNames.length > 0 ? `Allowed placeholders: ${subjectNames.join(', ')}.` : 'No placeholders are allowed in the subject.'}`}
        />
        <Field id="tpl-body" label="Body" multiline rows={14} value={f.body} onChange={(v) => setF((s) => ({ ...s, body: v }))} error={errorOf('body')} hint="Plain text, up to 10,000 characters." />
        <ReasonField id="tpl-reason" value={reason} onChange={setReason} error={errorOf('reason')} lead={REASON_LEAD} />
        {conflict && <ConflictNotice key={conflict.n} keys={conflict.keys} labels={FIELD_LABELS} />}
        {!conflict && <FormError message={form.formError ?? form.fieldErrors.version ?? null} />}
        <RetryAfter message={form.retry.message} wait={form.retry.wait} />
        <p>
          <button type="submit" disabled={form.disabled}>
            Save template
          </button>{' '}
          <button type="button" className="button-secondary" disabled={previewBusy || previewRetry.wait > 0} onClick={onPreview}>
            Preview
          </button>{' '}
          <button type="button" className="button-secondary" onClick={() => setResetOpen(true)}>
            Reset to built-in
          </button>
        </p>
      </form>

      <section aria-labelledby="tpl-preview">
        <h3 id="tpl-preview">Preview</h3>
        <FormError message={previewMessage} />
        <RetryAfter message={previewRetry.message} wait={previewRetry.wait} />
        <div role="status">
          {preview === null ? (
            <p className="hint">Preview shows the text with sample values. Nothing is saved or sent.</p>
          ) : (
            <>
              <p>Subject</p>
              <pre data-testid="preview-subject">{preview.subject}</pre>
              <p>Body</p>
              <pre data-testid="preview-body">{preview.body}</pre>
            </>
          )}
        </div>
      </section>

      <History key={historyKey} templateKey={key} onLoad={loadVersion} />
      <Toast message={toast} />

      <Dialog open={resetOpen} title="Reset to built-in" onClose={() => !resetBusy && setResetOpen(false)} dismissOnEscape={!resetBusy}>
        <ResetForm
          templateKey={key}
          version={current.version}
          onBusy={setResetBusy}
          onCancel={() => setResetOpen(false)}
          reload={rebaseAfterConflict}
          onDone={(next) => {
            setResetOpen(false)
            setBase(next)
            setF(textsOf(next))
            setPreview(null)
            setConflict(null)
            setHistoryKey((n) => n + 1)
            notify('Reset to the built-in text.')
          }}
        />
      </Dialog>
    </>
  )
}

function ResetForm({ templateKey, version, onBusy, onCancel, onDone, reload }: { templateKey: string; version: number; onBusy: (b: boolean) => void; onCancel: () => void; onDone: (next: TemplateDetail) => void; reload: () => Promise<TemplateDetail> }) {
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
    let next: TemplateDetail | null = null
    const ok = await form.run(async () => {
      try {
        next = (await resetEmailTemplate(templateKey, { version, reason: reason.trim() })).template
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          try {
            await reload()
          } catch {
            /* the 409 message below still shows */
          }
        }
        throw error
      }
    })
    if (ok && next !== null) onDone(next)
  }

  const errorOf = (k: string) => local[k] ?? form.fieldErrors[k]
  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <p>The built-in text is used from now on, including for queued emails. The edited versions stay in the history.</p>
      <ReasonField id="reset-reason" value={reason} onChange={setReason} error={errorOf('reason')} lead={REASON_LEAD} />
      <FormError message={form.formError ?? form.fieldErrors.version ?? null} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>
          Reset
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onCancel}>
          Cancel
        </button>
      </p>
    </form>
  )
}

type HistoryLoad = { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; rows: TemplateVersion[]; count: number }

function History({ templateKey, onLoad }: { templateKey: string; onLoad: (v: TemplateVersion) => void }) {
  const [page, setPage] = useState(1)
  const [load, setLoad] = useState<HistoryLoad>({ kind: 'loading' })
  const [attempt, setAttempt] = useState(0)
  const [pending, setPending] = useState(false)
  const [quiet, setQuiet] = useState(false)

  useEffect(() => {
    let cancelled = false
    if (!quiet) setLoad({ kind: 'loading' })
    setPending(true)
    listEmailTemplateVersions(templateKey, page, HISTORY_PAGE)
      .then((r) => {
        if (cancelled) return
        setPending(false)
        setLoad({ kind: 'ready', rows: r.results, count: r.count })
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setPending(false)
        if (error instanceof ApiError && error.code === 'NOT_FOUND' && page > 1) return setPage(1)
        setLoad({ kind: 'error', message: errorMessage(error).message })
      })
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [templateKey, page, attempt])

  return (
    <section aria-labelledby="tpl-history">
      <h3 id="tpl-history">History</h3>
      {load.kind === 'loading' && <Loading />}
      {load.kind === 'error' && <ErrorState message={load.message} onRetry={() => { setQuiet(false); setAttempt((n) => n + 1) }} />}
      {load.kind === 'ready' &&
        (load.rows.length === 0 ? (
          <Empty>No edited versions yet. The built-in text is in use.</Empty>
        ) : (
          <>
            <DataTable<TemplateVersion>
              caption="Template history, newest first"
              rows={load.rows}
              rowKey={(r) => r.version}
              busy={pending}
              columns={[
                { header: 'Version', cell: (r) => (r.uses_default ? `${r.version} (reset to built-in)` : String(r.version)) },
                { header: 'When (IST)', cell: (r) => formatInstant(r.created_at) },
                { header: 'By', cell: (r) => r.changed_by?.full_name ?? '—' },
                { header: 'Reason', cell: (r) => r.reason },
                {
                  header: 'Text',
                  cell: (r) =>
                    r.uses_default || r.subject === null || r.body === null ? (
                      'Built-in text'
                    ) : (
                      <details>
                        <summary>Show text</summary>
                        <pre>{r.subject}</pre>
                        <pre>{r.body}</pre>
                      </details>
                    ),
                },
                {
                  header: 'Actions',
                  cell: (r) => (
                    <button type="button" className="button-secondary" aria-label={`Load version ${r.version} into editor`} onClick={() => onLoad(r)}>
                      Load into editor
                    </button>
                  ),
                },
              ]}
            />
            <Pagination page={page} pageSize={HISTORY_PAGE} count={load.count} busy={pending} onPage={(p) => { setQuiet(true); setPage(p) }} />
          </>
        ))}
    </section>
  )
}
