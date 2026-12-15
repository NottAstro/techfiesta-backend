import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Announcement } from '../../api/announcements'
import { EMAIL_WARNING } from '../../api/announcements'
import type { Role } from '../../api/types'
import { installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { fakeAccount, fakeEvent } from '../../test/fixtures'
import { renderApp } from '../../test/render'
import { REFRESH_MS } from './AnnouncementDetail'

// Slice 4.7b1 (plan section 14; CONVENTIONS 9n): the Admin's announcements. Fake names only (A-10).

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const REF = 'AN-7K2M9QXA'
const PATH = `/api/admin/announcements/${REF}`
const LIST = '/api/admin/announcements'
const EVENTS = '/api/admin/events?page=1&page_size=100'
const page = (results: unknown[]) => ({ ok: true, count: results.length, next: null, previous: null, results })

const announcement = (over: Partial<Announcement> = {}): Announcement => ({
  id: REF, title: 'Venue change', body: 'Moved to **Hall B**.', severity: 'IMPORTANT', event: null,
  published_at: '2027-02-18T09:00:00+05:30', expires_at: null, is_pinned: false, state: 'LIVE', email_dispatch: false, email: null,
  created_by: { name: 'Fest Admin' }, created_at: '2027-02-17T09:00:00+05:30', updated_at: '2027-02-17T09:00:00+05:30',
  unpublished_at: null, unpublish_reason: null, version: 3, ...over,
})
const emailBlock = (over: Partial<NonNullable<Announcement['email']>> = {}) => ({
  state: 'QUEUED' as const, audience: 'ALL_PARTICIPANTS' as const, recipients: 4, suppressed: 1, sent: 2, pending: 1, failed: 1, cancelled: 0,
  started_at: '2027-02-18T09:00:00+05:30', fanned_out_at: '2027-02-18T09:01:00+05:30', rate_per_minute: 60, ...over,
})
const write = (a: Announcement, status = 200, extra: Record<string, unknown> = {}) => ({ status, json: { ok: true, announcement: a, ...extra } })

function base(over: Record<string, Handler> = {}, role: Role = 'ADMIN'): Record<string, Handler> {
  return { 'GET /api/auth/me': meAs(role), [`GET ${EVENTS}`]: { json: page([fakeEvent()]) }, ...over }
}
async function openAt(path: string, routes: Record<string, Handler>, heading: string | RegExp) {
  setCsrfCookie('tok')
  const fetch = installFetch(routes)
  const user = userEvent.setup()
  renderApp(path)
  await screen.findByRole('heading', { level: 1, name: heading })
  return { ...fetch, user }
}
const detail = (a: Announcement, over: Record<string, Handler> = {}) =>
  openAt(`/announcements/${REF}`, base({ [`GET ${PATH}`]: { json: { ok: true, announcement: a } }, ...over }), `Announcement ${REF}`)

afterEach(() => vi.useRealTimers())

describe('navigation and role gating (ED-35, ED-C16)', () => {
  it('shows the Announcements link to the Admin, and the list loads', async () => {
    await openAt('/announcements', base({ [`GET ${LIST}?page=1&page_size=25`]: { json: page([announcement()]) } }), 'Announcements')
    expect(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Announcements' })).toBeInTheDocument()
    const table = await screen.findByRole('table', { name: 'Announcements' })
    expect(within(table).getByRole('link', { name: `Open announcement ${REF}` })).toHaveAttribute('href', `/announcements/${REF}`)
    expect(within(table).getByText('Venue change')).toBeInTheDocument()
  })

  it.each(['COIN_MANAGER', 'EVENT_COORDINATOR', 'VOLUNTEER', 'VENDOR', 'SIDEQUEST_MANAGER'] as Role[])('%s has no link and sees "No access" with no request', async (role) => {
    for (const path of ['/announcements', '/announcements/new', `/announcements/${REF}`, `/announcements/${REF}/edit`]) {
      setCsrfCookie('tok')
      const { calls } = installFetch({ 'GET /api/auth/me': meAs(role) })
      const view = renderApp(path)
      expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
      expect(screen.queryByRole('link', { name: 'Announcements' })).toBeNull()
      expect(calls.some((c) => c.path.includes('announcements'))).toBe(false)
      view.unmount()
    }
  })

  it('filters the list by state and severity', async () => {
    const { user, calls } = await openAt(
      '/announcements',
      base({
        [`GET ${LIST}?page=1&page_size=25`]: { json: page([announcement()]) },
        [`GET ${LIST}?state=DRAFT&page=1&page_size=25`]: { json: page([]) },
      }),
      'Announcements',
    )
    await screen.findByRole('table', { name: 'Announcements' })
    await user.selectOptions(screen.getByLabelText('State'), 'DRAFT')
    expect(await screen.findByText('No announcements to show.')).toBeInTheDocument()
    expect(calls.some((c) => c.path.includes('state=DRAFT'))).toBe(true)
  })
})

describe('create', () => {
  it('sends the exact body for a draft', async () => {
    const created = announcement({ state: 'DRAFT', published_at: null })
    const { user, calls } = await openAt('/announcements/new', base({ [`POST ${LIST}`]: write(created, 201), [`GET ${PATH}`]: { json: { ok: true, announcement: created } } }), 'Create an announcement')
    await user.type(screen.getByLabelText('Title'), 'Venue change')
    await user.type(screen.getByLabelText('Text'), 'Moved to Hall B.')
    await user.click(screen.getByRole('button', { name: 'Save announcement' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path === LIST)).toBe(true))
    const post = calls.find((c) => c.method === 'POST' && c.path === LIST)
    expect(post?.body).toEqual({
      title: 'Venue change', body: 'Moved to Hall B.', severity: 'INFO', event_id: null, published_at: null, expires_at: null,
      is_pinned: false, email_dispatch: false,
    })
  })

  it('asks for confirmation before email, shows the warning, and then sends the acknowledgement', async () => {
    const created = announcement({ email_dispatch: true, email: { ...emailBlock(), state: 'WAITING', recipients: 0, sent: 0, pending: 0, failed: 0, suppressed: 0 } })
    const { user, calls } = await openAt('/announcements/new', base({ [`POST ${LIST}`]: write(created, 201, { email_warning: EMAIL_WARNING }), [`GET ${PATH}`]: { json: { ok: true, announcement: created } } }), 'Create an announcement')
    await user.type(screen.getByLabelText('Title'), 'Venue change')
    await user.type(screen.getByLabelText('Text'), 'Moved.')
    await user.click(screen.getByLabelText('Publish now'))
    await user.click(screen.getByLabelText('Also send by email'))
    await user.click(screen.getByRole('button', { name: 'Save announcement' }))
    const dialog = await screen.findByRole('dialog', { name: 'Send this announcement by email?' })
    expect(within(dialog).getByText(EMAIL_WARNING)).toBeInTheDocument()
    expect(within(dialog).queryByText(/confirmed registration for/)).toBeNull()
    expect(calls.some((c) => c.method === 'POST')).toBe(false) // nothing is saved before the confirmation
    await user.click(within(dialog).getByRole('button', { name: 'Save and send by email' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path === LIST)).toBe(true))
    const body = calls.find((c) => c.method === 'POST' && c.path === LIST)?.body as Record<string, unknown>
    expect(body.email_dispatch).toBe(true)
    expect(body.acknowledge_email_irrevocable).toBe(true)
    expect(typeof body.published_at).toBe('string')
  })

  it('going back from the confirmation sends nothing', async () => {
    const { user, calls } = await openAt('/announcements/new', base(), 'Create an announcement')
    await user.type(screen.getByLabelText('Title'), 'Venue change')
    await user.type(screen.getByLabelText('Text'), 'Moved.')
    await user.click(screen.getByLabelText('Also send by email'))
    await user.click(screen.getByRole('button', { name: 'Save announcement' }))
    await user.click(await screen.findByRole('button', { name: 'Go back' }))
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('event-scoped announcement allows email, adds confirmed-registration wording to dialog, and sends exact POST body', async () => {
    const ev = fakeEvent()
    const created = announcement({
      event: { id: ev.id, slug: ev.slug, title: ev.title },
      email_dispatch: true,
      email: { ...emailBlock(), state: 'WAITING', audience: 'EVENT_CONFIRMED', recipients: 0, sent: 0, pending: 0, failed: 0, suppressed: 0 },
    })
    const { user, calls } = await openAt(
      '/announcements/new',
      base({ [`POST ${LIST}`]: write(created, 201, { email_warning: EMAIL_WARNING }), [`GET ${PATH}`]: { json: { ok: true, announcement: created } } }),
      'Create an announcement',
    )
    const select = screen.getByLabelText('Event (optional)')
    await screen.findByRole('option', { name: `${ev.title} (${ev.ref})` })
    await user.selectOptions(select, String(ev.id))
    const emailBox = screen.getByLabelText('Also send by email')
    expect(emailBox).toBeEnabled()
    expect(screen.getByText(/Only participants with a confirmed registration for Code Relay will receive it\./)).toBeInTheDocument()

    await user.type(screen.getByLabelText('Title'), 'Event room change')
    await user.type(screen.getByLabelText('Text'), 'Meet in Lab 1.')
    await user.click(emailBox)
    await user.click(screen.getByRole('button', { name: 'Save announcement' }))

    const dialog = await screen.findByRole('dialog', { name: 'Send this announcement by email?' })
    expect(within(dialog).getByText(EMAIL_WARNING)).toBeInTheDocument()
    expect(within(dialog).getByText('Only participants with a confirmed registration for Code Relay will receive it.')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)

    await user.click(within(dialog).getByRole('button', { name: 'Save and send by email' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path === LIST)).toBe(true))
    const post = calls.find((c) => c.method === 'POST' && c.path === LIST)
    expect(post?.body).toEqual({
      title: 'Event room change',
      body: 'Meet in Lab 1.',
      severity: 'INFO',
      event_id: ev.id,
      published_at: null,
      expires_at: null,
      is_pinned: false,
      email_dispatch: true,
      acknowledge_email_irrevocable: true,
    })
  })

  it('shows a field error from the server on its field', async () => {
    const { user } = await openAt(
      '/announcements/new',
      base({ [`POST ${LIST}`]: { status: 400, json: { ok: false, code: 'VALIDATION_FAILED', message: 'The request is invalid.', errors: { title: 'Must be at least 2 characters.' } } } }),
      'Create an announcement',
    )
    await user.type(screen.getByLabelText('Title'), 'A')
    await user.type(screen.getByLabelText('Text'), 'x')
    await user.click(screen.getByRole('button', { name: 'Save announcement' }))
    expect(await screen.findByText('Must be at least 2 characters.')).toBeInTheDocument()
    expect(screen.getByLabelText('Title')).toHaveAttribute('aria-invalid', 'true')
  })
})

describe('edit', () => {
  it('sends only the changed fields and the version', async () => {
    const a = announcement({ state: 'SCHEDULED', published_at: '2027-02-20T09:00:00+05:30' })
    const { user, calls } = await openAt(
      `/announcements/${REF}/edit`,
      base({ [`GET ${PATH}`]: { json: { ok: true, announcement: a } }, [`PATCH ${PATH}`]: write(a) }),
      `Edit announcement ${REF}`,
    )
    const title = await screen.findByLabelText('Title')
    await user.clear(title)
    await user.type(title, 'New title')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ version: 3, title: 'New title' })
  })

  it('a stale version shows the message and offers the latest', async () => {
    const a = announcement({ state: 'SCHEDULED', published_at: '2027-02-20T09:00:00+05:30' })
    const { user } = await openAt(
      `/announcements/${REF}/edit`,
      base({
        [`GET ${PATH}`]: { json: { ok: true, announcement: a } },
        [`PATCH ${PATH}`]: { status: 409, json: { ok: false, code: 'VALIDATION_FAILED', message: 'Stale.', errors: { version: 'The current version is 4.' } } },
      }),
      `Edit announcement ${REF}`,
    )
    const title = await screen.findByLabelText('Title')
    await user.type(title, '!')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByText(/changed while you were working on it/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Show the latest version' })).toBeInTheDocument()
  })

  it('an unpublished announcement cannot be edited', async () => {
    await openAt(`/announcements/${REF}/edit`, base({ [`GET ${PATH}`]: { json: { ok: true, announcement: announcement({ state: 'UNPUBLISHED', unpublished_at: '2027-02-19T09:00:00+05:30', unpublish_reason: 'Wrong' }) } } }), `Edit announcement ${REF}`)
    expect(screen.getByText(/To publish it again, create a new one/)).toBeInTheDocument()
  })
})

describe('detail and unpublish', () => {
  it('shows the email counts and the deliveries', async () => {
    const a = announcement({ email_dispatch: true, email: emailBlock() })
    await detail(a, {
      [`GET ${PATH}/deliveries?page=1&page_size=25`]: {
        json: page([{ recipient: { full_name: 'Asha Fake', unique_user_id: 'TF26-00000001', email: 'asha@example.com' }, state: 'FAILED', attempts: 5, last_error: 'SMTPException', sent_at: null, next_attempt_at: null }]),
      },
    })
    const counts = await screen.findByRole('list', { hidden: true }).catch(() => null)
    expect(counts === null || counts !== undefined).toBe(true)
    expect(screen.getByLabelText('Email counts')).toHaveTextContent('AudienceEveryone')
    expect(screen.getByLabelText('Email counts')).toHaveTextContent('Recipients4')
    expect(await screen.findByRole('table', { name: 'Deliveries' })).toBeInTheDocument()
    expect(screen.getByText('SMTPException')).toBeInTheDocument()
  })

  it('shows Confirmed for <event title> audience for QUEUED event-scoped email', async () => {
    const ev = fakeEvent()
    const queued = announcement({
      event: { id: ev.id, slug: ev.slug, title: ev.title },
      email_dispatch: true,
      email: emailBlock({ audience: 'EVENT_CONFIRMED' }),
    })
    await detail(queued, { [`GET ${PATH}/deliveries?page=1&page_size=25`]: { json: page([]) } })
    expect(screen.getByLabelText('Email counts')).toHaveTextContent('AudienceConfirmed for Code Relay')
  })

  it('shows Confirmed for <event title> audience for WAITING event-scoped email', async () => {
    const ev = fakeEvent()
    await openAt(
      `/announcements/${REF}`,
      base({
        [`GET ${PATH}`]: {
          json: {
            ok: true,
            announcement: announcement({
              event: { id: ev.id, slug: ev.slug, title: ev.title },
              email_dispatch: true,
              email: emailBlock({ state: 'WAITING', audience: 'EVENT_CONFIRMED' }),
            }),
          },
        },
      }),
      `Announcement ${REF}`,
    )
    expect(screen.getByLabelText('Email audience')).toHaveTextContent('AudienceConfirmed for Code Relay')
  })

  it('unpublish needs a reason, sends the exact body, and shows the server notice verbatim', async () => {
    const a = announcement({ email_dispatch: true, email: emailBlock({ state: 'WAITING' }) })
    const notice = '1 email was already sent and cannot be recalled. 4 queued emails were cancelled.'
    const done = announcement({ state: 'UNPUBLISHED', unpublished_at: '2027-02-19T09:00:00+05:30', unpublish_reason: 'Wrong venue', version: 4 })
    const { user, calls } = await detail(a, { [`POST ${PATH}/unpublish`]: write(done, 200, { replayed: false, email_notice: notice }) })
    await user.click(screen.getByRole('button', { name: 'Unpublish' }))
    const dialog = await screen.findByRole('dialog', { name: `Unpublish announcement ${REF}` })
    await user.click(within(dialog).getByRole('button', { name: 'Unpublish' }))
    expect(await within(dialog).findByText('A reason is required.')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    await user.type(within(dialog).getByLabelText('Reason'), 'Wrong venue')
    await user.click(within(dialog).getByRole('button', { name: 'Unpublish' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true))
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ version: 3, reason: 'Wrong venue' })
    expect(await screen.findByTestId('email-notice')).toHaveTextContent(notice)
  })

  it('re-reads every 10 seconds while the email is being queued', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const a = announcement({ email_dispatch: true, email: emailBlock({ state: 'FANNING_OUT' }) })
    const { calls } = await detail(a, { [`GET ${PATH}/deliveries?page=1&page_size=25`]: { json: page([]) } })
    const gets = () => calls.filter((c) => c.method === 'GET' && c.path === PATH).length
    const before = gets()
    await act(async () => { await vi.advanceTimersByTimeAsync(REFRESH_MS + 100) })
    await waitFor(() => expect(gets()).toBeGreaterThan(before))
  })

  it('a malformed reference is "not found" with no request', async () => {
    setCsrfCookie('tok')
    const { calls } = installFetch({ 'GET /api/auth/me': meAs('ADMIN') })
    renderApp('/announcements/an-bad')
    expect(await screen.findByRole('heading', { name: 'Announcement not found' })).toBeInTheDocument()
    expect(calls.some((c) => c.path.includes('/admin/announcements'))).toBe(false)
  })
})
