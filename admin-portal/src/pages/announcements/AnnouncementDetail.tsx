import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Link, useLocation, useParams } from 'react-router'
import { ANNOUNCEMENT_REF, getAnnouncement, listDeliveries, unpublishAnnouncement } from '../../api/announcements'
import type { Announcement, Delivery } from '../../api/announcements'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { SelectField } from '../../components/Field'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { Pagination } from '../../components/Pagination'
import { ReasonDialog } from '../../components/ReasonDialog'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { useLoad } from '../../hooks/useLoad'
import { isStale, SeverityChip, STALE_TEXT, StateChip } from './shared'

// Slice 4.7b1 (plan section 14): one announcement for the Admin: its details, the email counts (re-read every 10
// seconds while the email is being queued), the per-recipient deliveries and the unpublish action. The server's
// `email_notice` is shown verbatim after an unpublish (AT-CNT-03).

/** How often the announcement is re-read while its email is being queued. */
export const REFRESH_MS = 10000
const DELIVERY_PAGE = 25

export function AnnouncementDetail() {
  const { ref = '' } = useParams()
  return <NavGate path="/announcements">{() => (ANNOUNCEMENT_REF.test(ref) ? <Loaded ref_={ref} /> : <Missing />)}</NavGate>
}

function Missing() {
  return (
    <>
      <PageHeading>Announcement not found</PageHeading>
      <p>There is no such announcement.</p>
      <Link to="/announcements" className="tap-link">Back to Announcements</Link>
    </>
  )
}

function Row({ term, children }: { term: string; children: ReactNode }) {
  return (
    <>
      <dt>{term}</dt>
      <dd>{children}</dd>
    </>
  )
}

function Loaded({ ref_ }: { ref_: string }) {
  const { state, reload } = useLoad(() => getAnnouncement(ref_), [ref_])
  const location = useLocation()
  const initialNotice = (location.state as { notice?: string } | null)?.notice ?? ''
  const [toast, setToast] = useState('')
  const [notice, setNotice] = useState('')
  const [emailNotice, setEmailNotice] = useState('')
  const [unpublishing, setUnpublishing] = useState(false)
  const notify = useCallback((text: string) => {
    setToast('')
    window.setTimeout(() => setToast(text), 50)
  }, [])
  useEffect(() => {
    if (initialNotice !== '') notify(initialNotice)
  }, [initialNotice, notify])

  const data = state.kind === 'ready' ? state.data : null
  const fanning = data !== null && data.email !== null && data.email.state === 'FANNING_OUT'
  useEffect(() => {
    if (!fanning) return
    const timer = window.setTimeout(() => reload(), REFRESH_MS)
    return () => window.clearTimeout(timer)
  }, [fanning, data, reload])

  if (state.kind === 'loading') return <Loading />
  if (state.kind === 'error') return <ErrorState message={state.message} onRetry={state.noAccess ? undefined : () => reload({ quiet: false })} />
  const a = state.data
  const canUnpublish = a.state === 'LIVE' || a.state === 'SCHEDULED' || a.state === 'EXPIRED'

  return (
    <>
      <PageHeading>Announcement {a.id}</PageHeading>
      <p>
        <Link to="/announcements" className="tap-link">Back to Announcements</Link>
      </p>
      <Toast message={toast} />
      {notice !== '' && <div role="alert" className="form-error"><p>{notice}</p></div>}
      {emailNotice !== '' && <p role="status" data-testid="email-notice">{emailNotice}</p>}
      <h2>{a.title}</h2>
      <pre aria-label="Announcement text (Markdown source)" style={{ whiteSpace: 'pre-wrap' }}>{a.body}</pre>
      <dl aria-label="Announcement details">
        <Row term="State"><StateChip state={a.state} /></Row>
        <Row term="Severity"><SeverityChip severity={a.severity} /></Row>
        <Row term="Event">{a.event === null ? 'The whole festival' : `${a.event.title} (${a.event.slug})`}</Row>
        <Row term="Published at">{a.published_at === null ? 'Not published' : formatInstant(a.published_at)}</Row>
        <Row term="Expires at">{a.expires_at === null ? 'Never' : formatInstant(a.expires_at)}</Row>
        <Row term="Pinned">{a.is_pinned ? 'Yes' : 'No'}</Row>
        <Row term="Created by">{a.created_by.name}</Row>
        {a.unpublished_at !== null && <Row term="Unpublished">{formatInstant(a.unpublished_at)}: {a.unpublish_reason}</Row>}
      </dl>
      <EmailBlock announcement={a} />
      <p>
        {a.state !== 'UNPUBLISHED' && <Link to={`/announcements/${a.id}/edit`} className="tap-link">Edit</Link>}{' '}
        {canUnpublish && <button type="button" onClick={() => setUnpublishing(true)}>Unpublish</button>}
      </p>
      <ReasonDialog
        open={unpublishing}
        title={`Unpublish announcement ${a.id}`}
        submitLabel="Unpublish"
        onClose={() => setUnpublishing(false)}
        extraFields={['version', 'announcement']}
        onSubmit={async (reason) => {
          try {
            const result = await unpublishAnnouncement(a.id, a.version, reason)
            setNotice('')
            setEmailNotice(result.email_notice ?? '')
            notify('Announcement unpublished.')
            reload()
          } catch (error) {
            if (isStale(error)) {
              setNotice(STALE_TEXT)
              reload()
            }
            throw error
          }
        }}
      >
        <p>It disappears from the public site and every dashboard. {a.email_dispatch ? 'Emails already sent cannot be recalled; emails still queued are cancelled.' : ''} This cannot be undone.</p>
      </ReasonDialog>
    </>
  )
}

function EmailBlock({ announcement: a }: { announcement: Announcement }) {
  const [filter, setFilter] = useState('')
  const [page, setPage] = useState(1)
  const email = a.email
  const { state: load } = useLoad(
    () => (email === null || email.state === 'WAITING' ? Promise.resolve(null) : listDeliveries(a.id, { state: filter, page, page_size: DELIVERY_PAGE })),
    [a.id, a.version, filter, page, email?.sent, email?.failed],
  )
  if (email === null) return <p>Not sent by email.</p>
  const audienceLabel =
    email.audience === 'EVENT_CONFIRMED'
      ? `Confirmed for ${a.event?.title ?? 'this event'}`
      : 'Everyone'
  const minutes = email.rate_per_minute === null || email.pending === 0 ? null : Math.ceil(email.pending / email.rate_per_minute)
  return (
    <section aria-label="Email">
      <h3>Email</h3>
      {email.state === 'WAITING' ? (
        <>
          <dl aria-label="Email audience">
            <Row term="Audience">{audienceLabel}</Row>
          </dl>
          <p>The email starts when the announcement is live.</p>
        </>
      ) : (
        <dl aria-label="Email counts">
          <Row term="Audience">{audienceLabel}</Row>
          <Row term="Progress">{email.state === 'FANNING_OUT' ? 'Queueing recipients' : email.state === 'QUEUED' ? 'All recipients queued' : 'Cancelled'}</Row>
          <Row term="Recipients">{email.recipients}</Row>
          <Row term="Opted out">{email.suppressed}</Row>
          <Row term="Sent">{email.sent}</Row>
          <Row term="Waiting">{email.pending}</Row>
          <Row term="Failed">{email.failed}</Row>
          <Row term="Cancelled">{email.cancelled}</Row>
        </dl>
      )}
      {minutes !== null && <p>About {minutes} {minutes === 1 ? 'minute' : 'minutes'} to go at {email.rate_per_minute} a minute.</p>}
      {email.state !== 'WAITING' && (
        <>
          <SelectField
            id="an-delivery-state"
            label="Show deliveries"
            value={filter}
            onChange={(x) => { setPage(1); setFilter(x) }}
            options={[{ value: '', label: 'All' }, { value: 'PENDING', label: 'Waiting' }, { value: 'SENT', label: 'Sent' }, { value: 'FAILED', label: 'Failed or cancelled' }]}
          />
          {load.kind === 'loading' && <Loading />}
          {load.kind === 'error' && <ErrorState message={load.message} />}
          {load.kind === 'ready' && load.data !== null && load.data.results.length === 0 && <Empty>No deliveries to show.</Empty>}
          {load.kind === 'ready' && load.data !== null && load.data.results.length > 0 && (
            <>
              <DataTable<Delivery>
                caption="Deliveries"
                rowKey={(r) => r.recipient.email}
                rows={load.data.results}
                columns={[
                  { header: 'Recipient', cell: (r) => `${r.recipient.full_name} (${r.recipient.email})` },
                  { header: 'State', cell: (r) => r.state },
                  { header: 'Attempts', cell: (r) => r.attempts },
                  { header: 'Error', cell: (r) => (r.last_error === '' ? '—' : r.last_error) },
                  { header: 'Sent at', cell: (r) => (r.sent_at === null ? '—' : formatInstant(r.sent_at)) },
                ]}
              />
              <Pagination page={page} pageSize={DELIVERY_PAGE} count={load.data.count} onPage={setPage} />
            </>
          )}
        </>
      )}
    </section>
  )
}
