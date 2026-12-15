import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { ANNOUNCEMENT_REF, createAnnouncement, EMAIL_WARNING, getAnnouncement, SEVERITIES, updateAnnouncement } from '../../api/announcements'
import type { Announcement, AnnouncementInput, AnnouncementPatch, Severity } from '../../api/announcements'
import { Dialog } from '../../components/Dialog'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { RetryAfter } from '../../components/RetryAfter'
import { ErrorState, Loading } from '../../components/states/States'
import { useApiForm } from '../../hooks/useApiForm'
import { useLoad } from '../../hooks/useLoad'
import { MARKDOWN_NOTE } from '../content/contentShared'
import { istLocal } from '../events/eventShared'
import { useEventOptions, istToIso } from '../predictions/shared'
import { FORM_KEYS, isStale, SEVERITY_LABEL, STALE_TEXT } from './shared'

// Slice 4.7b1 (plan section 14): create a draft, a scheduled or a live announcement, and edit one that is not
// unpublished. Turning on "Also send by email" opens a confirmation with the irrevocable-send warning before
// anything is saved; the request then carries `acknowledge_email_irrevocable: true` (AN-7).

type When = 'draft' | 'now' | 'schedule'

export function CreateAnnouncement() {
  return <NavGate path="/announcements">{() => <FormPage ref_={null} />}</NavGate>
}

export function EditAnnouncement() {
  const { ref = '' } = useParams()
  return <NavGate path="/announcements">{() => <FormPage ref_={ref} />}</NavGate>
}

function FormPage({ ref_ }: { ref_: string | null }) {
  if (ref_ === null) return <FormBody announcement={null} onReload={() => undefined} />
  if (!ANNOUNCEMENT_REF.test(ref_)) return <NotFound />
  return <EditLoader ref_={ref_} />
}

function NotFound() {
  return (
    <>
      <PageHeading>Announcement not found</PageHeading>
      <p>There is no such announcement.</p>
      <Link to="/announcements" className="tap-link">Back to Announcements</Link>
    </>
  )
}

function EditLoader({ ref_ }: { ref_: string }) {
  const { state, reload } = useLoad(() => getAnnouncement(ref_), [ref_])
  const [generation, setGeneration] = useState(0)
  if (state.kind === 'loading') return <Loading />
  if (state.kind === 'error') return <ErrorState message={state.message} onRetry={state.noAccess ? undefined : () => reload({ quiet: false })} />
  return (
    <FormBody
      key={`${state.data.version}-${generation}`}
      announcement={state.data}
      onReload={() => {
        setGeneration((n) => n + 1)
        reload()
      }}
    />
  )
}

interface Values {
  title: string
  body: string
  severity: Severity
  event_id: string
  when: When
  published_at: string
  expires_at: string
  is_pinned: boolean
  email_dispatch: boolean
}

function initial(a: Announcement | null): Values {
  if (a === null) {
    return { title: '', body: '', severity: 'INFO', event_id: '', when: 'draft', published_at: '', expires_at: '', is_pinned: false, email_dispatch: false }
  }
  return {
    title: a.title, body: a.body, severity: a.severity, event_id: a.event === null ? '' : String(a.event.id),
    when: a.published_at === null ? 'draft' : 'schedule', published_at: istLocal(a.published_at), expires_at: istLocal(a.expires_at),
    is_pinned: a.is_pinned, email_dispatch: a.email_dispatch,
  }
}

function FormBody({ announcement, onReload }: { announcement: Announcement | null; onReload: () => void }) {
  const navigate = useNavigate()
  const form = useApiForm(FORM_KEYS)
  const { events, failed } = useEventOptions()
  const [v, setV] = useState<Values>(() => initial(announcement))
  const [stale, setStale] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const original = initial(announcement)
  const creating = announcement === null
  const started = announcement?.email !== null && announcement?.email !== undefined && announcement.email.state !== 'WAITING'
  const published = announcement !== null && announcement.published_at !== null && (announcement.state === 'LIVE' || announcement.state === 'EXPIRED')
  const set = <K extends keyof Values>(key: K, value: Values[K]) => setV((s) => ({ ...s, [key]: value }))
  const err = (key: string) => form.fieldErrors[key]

  useEffect(() => {
    if (stale) document.getElementById('an-stale')?.focus()
  }, [stale])

  if (announcement !== null && announcement.state === 'UNPUBLISHED') {
    return (
      <>
        <PageHeading>Edit announcement {announcement.id}</PageHeading>
        <p role="status">This announcement was unpublished. To publish it again, create a new one.</p>
        <Link to={`/announcements/${announcement.id}`} className="tap-link">Back to the announcement</Link>
      </>
    )
  }

  const publishedAt = (): string | null => {
    if (v.when === 'draft') return null
    if (v.when === 'now') return new Date().toISOString()
    return istToIso(v.published_at)
  }
  const expiresAt = (): string | null => (v.expires_at.trim() === '' ? null : istToIso(v.expires_at))

  async function send(acknowledged: boolean) {
    setStale(false)
    let run: () => Promise<{ announcement: { id: string } }>
    if (announcement === null) {
      const body: AnnouncementInput = {
        title: v.title.trim(), body: v.body, severity: v.severity,
        event_id: v.event_id === '' ? null : Number(v.event_id),
        published_at: publishedAt(), expires_at: expiresAt(), is_pinned: v.is_pinned, email_dispatch: v.email_dispatch,
      }
      if (acknowledged) body.acknowledge_email_irrevocable = true
      run = () => createAnnouncement(body)
    } else {
      const body: AnnouncementPatch = { version: announcement.version }
      if (v.title !== original.title) body.title = v.title.trim()
      if (v.body !== original.body) body.body = v.body
      if (v.severity !== original.severity) body.severity = v.severity
      if (v.event_id !== original.event_id) body.event_id = v.event_id === '' ? null : Number(v.event_id)
      if (!published && (v.when !== original.when || v.published_at !== original.published_at)) body.published_at = publishedAt()
      if (v.expires_at !== original.expires_at) body.expires_at = expiresAt()
      if (v.is_pinned !== original.is_pinned) body.is_pinned = v.is_pinned
      if (v.email_dispatch !== original.email_dispatch) {
        body.email_dispatch = v.email_dispatch
        if (acknowledged) body.acknowledge_email_irrevocable = true
      }
      run = () => updateAnnouncement(announcement.id, body)
    }
    let saved: string | undefined
    const ok = await form.run(async () => {
      try {
        saved = (await run()).announcement.id
      } catch (error) {
        if (isStale(error)) setStale(true)
        throw error
      }
    })
    if (ok && saved !== undefined) navigate(`/announcements/${saved}`, { state: { notice: creating ? 'Announcement saved.' : 'Announcement updated.' } })
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    const turningOn = v.email_dispatch && !original.email_dispatch
    if (turningOn) {
      form.clearErrors()
      setConfirming(true)
      return
    }
    void send(false)
  }

  const title = creating ? 'Create an announcement' : `Edit announcement ${announcement.id}`
  const hasEvent = v.event_id !== ''
  const selectedEvent = hasEvent
    ? (events?.find((e) => String(e.id) === v.event_id)
      ?? (announcement?.event && String(announcement.event.id) === v.event_id ? announcement.event : null))
    : null
  const eventScopeText = selectedEvent
    ? `Only participants with a confirmed registration for ${selectedEvent.title} will receive it.`
    : 'Only participants with a confirmed registration for this event will receive it.'
  return (
    <>
      <PageHeading>{title}</PageHeading>
      {!creating && <Link to={`/announcements/${announcement.id}`} className="tap-link">Back to the announcement</Link>}
      <form ref={form.formRef} onSubmit={submit} noValidate aria-label={title}>
        <Field id="an-title" label="Title" value={v.title} onChange={(x) => set('title', x)} error={err('title')} hint="Plain text, 2 to 150 characters." />
        <Field id="an-body" label="Text" multiline rows={8} value={v.body} onChange={(x) => set('body', x)} error={err('body')} hint={MARKDOWN_NOTE} />
        <SelectField
          id="an-severity"
          label="Severity"
          value={v.severity}
          onChange={(x) => set('severity', x as Severity)}
          error={err('severity')}
          options={SEVERITIES.map((s) => ({ value: s, label: SEVERITY_LABEL[s] }))}
        />
        <SelectField
          id="an-event_id"
          label="Event (optional)"
          value={v.event_id}
          onChange={(x) => set('event_id', x)}
          error={err('event_id')}
          options={[{ value: '', label: 'The whole festival' }, ...(events ?? []).map((e) => ({ value: String(e.id), label: `${e.title} (${e.ref})` }))]}
        />
        {failed && <p className="hint">The event list could not be loaded, so an event cannot be chosen now.</p>}
        <fieldset>
          <legend>Publication</legend>
          {published ? (
            <p>Published. A published announcement keeps its publication time.</p>
          ) : (
            <>
              {(['draft', 'now', 'schedule'] as const).map((w) => (
                <label key={w} htmlFor={`an-when-${w}`}>
                  <input id={`an-when-${w}`} type="radio" name="when" checked={v.when === w} onChange={() => set('when', w)} />{' '}
                  {w === 'draft' ? 'Save as a draft' : w === 'now' ? 'Publish now' : 'Schedule for a time'}
                  <br />
                </label>
              ))}
              {v.when === 'schedule' && (
                <Field id="an-published_at" label="Publish at" type="datetime-local" value={v.published_at} onChange={(x) => set('published_at', x)} error={err('published_at')} hint="Indian Standard Time (UTC+05:30), at most 90 days ahead." />
              )}
            </>
          )}
          <Field id="an-expires_at" label="Expires at (optional)" type="datetime-local" value={v.expires_at} onChange={(x) => set('expires_at', x)} error={err('expires_at')} hint="Indian Standard Time (UTC+05:30), at most 180 days after publication." />
        </fieldset>
        <label htmlFor="an-is_pinned">
          <input id="an-is_pinned" type="checkbox" checked={v.is_pinned} onChange={(e) => set('is_pinned', e.target.checked)} /> Pin to the top (at most 10 at once)
        </label>
        {err('is_pinned') && <p className="field-error">{err('is_pinned')}</p>}
        <br />
        <label htmlFor="an-email_dispatch">
          <input id="an-email_dispatch" type="checkbox" checked={v.email_dispatch} disabled={started} onChange={(e) => set('email_dispatch', e.target.checked)} /> Also send by email
        </label>
        <p className="hint">
          {started
            ? 'The email has already started, so this can no longer change.'
            : hasEvent
              ? `${eventScopeText} Sent once when the announcement goes live.`
              : 'Sent once to every active participant who has not turned announcement email off, when the announcement goes live.'}
        </p>
        {(err('email_dispatch') ?? err('acknowledge_email_irrevocable')) && <p className="field-error">{err('email_dispatch') ?? err('acknowledge_email_irrevocable')}</p>}
        {stale && (
          <div role="alert" className="form-error">
            <p id="an-stale" tabIndex={-1}>{STALE_TEXT}</p>
            <button type="button" onClick={onReload}>Show the latest version</button>
          </div>
        )}
        <FormError message={stale ? null : form.formError} />
        <RetryAfter message={form.retry.message} wait={form.retry.wait} />
        <p>
          <button type="submit" disabled={form.disabled}>{creating ? 'Save announcement' : 'Save changes'}</button>{' '}
          <Link to={creating ? '/announcements' : `/announcements/${announcement.id}`} className="tap-link">Cancel</Link>
        </p>
      </form>
      <Dialog open={confirming} title="Send this announcement by email?" onClose={() => setConfirming(false)}>
        <p>{EMAIL_WARNING}</p>
        {hasEvent && <p>{eventScopeText}</p>}
        <p>
          <button type="button" onClick={() => { setConfirming(false); void send(true) }}>Save and send by email</button>{' '}
          <button type="button" className="button-secondary" onClick={() => setConfirming(false)}>Go back</button>
        </p>
      </Dialog>
    </>
  )
}
