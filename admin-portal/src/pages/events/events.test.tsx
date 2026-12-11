import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
vi.mock('../dashboard/Cards', async () => (await import('../dashboard/cardsStub')).stubCards)
import type { Role } from '../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import { evReply, meAs, rows } from '../../test/events'
import { fakeCatalogItem, fakeEvent } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// Plan 4.3 section 13: the Events list, the navigation gate and the Exhibits screen.

const LIST = 'GET /api/admin/events?archived=false&page=1&page_size=25'

describe('capability-gated navigation', () => {
  it('shows the Events link to an Admin and to an Event Coordinator, and to no one else', async () => {
    for (const [role, shown] of [['ADMIN', true], ['EVENT_COORDINATOR', true], ['SIDEQUEST_MANAGER', false], ['VOLUNTEER', false]] as Array<[Role, boolean]>) {
      installFetch({ 'GET /api/auth/me': meAs(role) })
      const view = renderApp('/')
      const nav = await screen.findByRole('navigation', { name: 'Main' })
      expect(within(nav).queryByRole('link', { name: 'Events' }) !== null).toBe(shown)
      view.unmount()
    }
  })

  it.each(['VOLUNTEER', 'SIDEQUEST_MANAGER', 'COIN_MANAGER'] as Role[])('%s sees "No access" on every events page and no event request is made', async (role) => {
    for (const path of ['/events', '/events/12', '/events/12/schedule', '/events/12/staff', '/events/12/registrations', '/events/exhibits']) {
      const { calls } = installFetch({ 'GET /api/auth/me': meAs(role) })
      const view = renderApp(path)
      expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
      expect(calls.filter((c) => c.path !== '/api/auth/me')).toEqual([])
      view.unmount()
    }
  })

  it('an Event Coordinator sees "No access" on Exhibits and Lifecycle (Admin only), with no request', async () => {
    for (const path of ['/events/exhibits', '/events/12/lifecycle']) {
      const { calls } = installFetch({ 'GET /api/auth/me': meAs('EVENT_COORDINATOR') })
      const view = renderApp(path)
      expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
      expect(calls.filter((c) => c.path !== '/api/auth/me')).toEqual([])
      view.unmount()
    }
  })

  it('a path that is not an event id is "not found"', async () => {
    installFetch({ 'GET /api/auth/me': meAs('ADMIN') })
    renderApp('/events/abc')
    expect(await screen.findByRole('heading', { name: 'Event not found' })).toBeInTheDocument()
  })
})

describe('Events list', () => {
  const published = fakeEvent({ id: 12, title: 'Code Relay' })
  const draft = fakeEvent({ id: 13, title: 'Hack Night', state: 'DRAFT', exhibit: null, category: null, capacity_limit: null, places_taken: 0, places_reserved: 0, registration_opens_at: null, registration_closes_at: null })
  const archived = fakeEvent({ id: 14, title: 'Old Hunt', archived_at: '2027-01-02T00:00:00+05:30' })

  const adminRoutes = {
    'GET /api/admin/event-categories?page_size=200': rows([fakeCatalogItem(2, 'Competition')]),
    'GET /api/admin/exhibits?page_size=200': rows([{ id: 3, title: 'Tech Arena', slug: 'tech-arena', description: '', display_order: 0, version: 1, archived_at: null }]),
  }

  it('renders title, exhibit, category, state badge, places and window for an Admin, with New event', async () => {
    setCsrfCookie('tok')
    installFetch({ 'GET /api/auth/me': meAs('ADMIN'), [LIST]: rows([published, draft, archived]), ...adminRoutes })
    renderApp('/events')
    expect(await screen.findByRole('heading', { name: 'Events' })).toBeInTheDocument()
    const table = await screen.findByRole('table', { name: 'Events' })
    const [, r1, r2, r3] = within(table).getAllByRole('row')
    expect(within(r1 as HTMLElement).getByRole('link', { name: 'Code Relay' })).toHaveAttribute('href', '/events/12')
    expect(within(r1 as HTMLElement).getByText('Tech Arena')).toBeInTheDocument()
    expect(within(r1 as HTMLElement).getByText('Competition')).toBeInTheDocument()
    expect(within(r1 as HTMLElement).getByText('Published')).toBeInTheDocument()
    expect(within(r1 as HTMLElement).getByText('4 / 30')).toBeInTheDocument() // taken 3 + reserved 1 of the limit
    expect(within(r1 as HTMLElement).getByText(/to .*IST/)).toBeInTheDocument()
    expect(within(r2 as HTMLElement).getByText('0 / no limit')).toBeInTheDocument()
    expect(within(r2 as HTMLElement).getByText('Not set')).toBeInTheDocument()
    expect(within(r3 as HTMLElement).getByText('Archived')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'New event' })).toBeInTheDocument()
  })

  it('a Coordinator sees the assigned events the server returns, with no New event and no Admin list requests', async () => {
    setCsrfCookie('tok')
    const { calls } = installFetch({ 'GET /api/auth/me': meAs('EVENT_COORDINATOR'), [LIST]: rows([published]) })
    renderApp('/events')
    expect(await screen.findByRole('link', { name: 'Code Relay' })).toBeInTheDocument()
    expect(screen.getByText('These are the events assigned to you.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'New event' })).not.toBeInTheDocument()
    expect(calls.map((c) => c.path)).toEqual(['/api/auth/me', '/api/admin/events?archived=false&page=1&page_size=25'])
  })

  it('sends filters as query parameters and goes back to page 1', async () => {
    setCsrfCookie('tok')
    const { calls } = installFetch({
      'GET /api/auth/me': meAs('ADMIN'),
      [LIST]: rows([published]),
      'GET /api/admin/events?state=LIVE&archived=false&page=1&page_size=25': rows([]),
      'GET /api/admin/events?state=LIVE&archived=false&q=relay&page=1&page_size=25': rows([published]),
      ...adminRoutes,
    })
    const user = userEvent.setup()
    renderApp('/events')
    await screen.findByRole('link', { name: 'Code Relay' })
    await user.selectOptions(screen.getByLabelText('State'), 'LIVE')
    expect(await screen.findByText('No events to show.')).toBeInTheDocument()
    await user.type(screen.getByLabelText('Search events'), ' relay ')
    await user.click(screen.getByRole('button', { name: 'Search' }))
    expect(await screen.findByRole('link', { name: 'Code Relay' })).toBeInTheDocument()
    expect(calls.some((c) => c.path === '/api/admin/events?state=LIVE&archived=false&q=relay&page=1&page_size=25')).toBe(true)
  })

  it('asks for archived=all when "All events" is chosen (the server hides archived events by default)', async () => {
    // 4.3 reconciliation with the backend: omitting the filter would return non-archived events only.
    const { calls } = installFetch({
      'GET /api/auth/me': meAs('ADMIN'),
      [LIST]: rows([published]),
      'GET /api/admin/events?archived=all&page=1&page_size=25': rows([published]),
      ...adminRoutes,
    })
    const user = userEvent.setup()
    renderApp('/events')
    await screen.findByRole('link', { name: 'Code Relay' })
    await user.selectOptions(screen.getByLabelText('Archive'), 'all')
    await waitFor(() => expect(calls.some((c) => c.path === '/api/admin/events?archived=all&page=1&page_size=25')).toBe(true))
  })

  it('shows the server 403 without a retry button', async () => {
    installFetch({ 'GET /api/auth/me': meAs('ADMIN'), [LIST]: { status: 403, json: envelope('FORBIDDEN', 'No.') }, ...adminRoutes })
    renderApp('/events')
    expect(await screen.findByRole('alert')).toHaveTextContent('No.')
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
  })

  it('New event: derives the slug from the title, posts title and slug, and opens the new event', async () => {
    setCsrfCookie('tok')
    const created = fakeEvent({ id: 77, title: 'Hack Night', slug: 'hack-night', state: 'DRAFT', first_published_at: null })
    const { calls } = installFetch({
      'GET /api/auth/me': meAs('ADMIN'),
      [LIST]: rows([]),
      'POST /api/admin/events': evReply(created, 201),
      'GET /api/admin/events/77': evReply(created),
      'GET /api/admin/campuses?page_size=200': rows([]),
      'GET /api/admin/event-categories?page_size=200': rows([]),
      'GET /api/admin/exhibits?page_size=200': rows([]),
      'GET /api/admin/events?page_size=200': rows([]),
    })
    const user = userEvent.setup()
    renderApp('/events')
    await screen.findByText('No events to show.')
    await user.click(screen.getByRole('button', { name: 'New event' }))
    const dialog = await screen.findByRole('dialog', { name: 'New event' })
    await user.type(within(dialog).getByLabelText('Title'), 'Hack Night!')
    expect(within(dialog).getByLabelText('Slug')).toHaveValue('hack-night')
    await user.click(within(dialog).getByRole('button', { name: 'Create draft' }))
    expect(await screen.findByRole('heading', { name: 'Hack Night' })).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ title: 'Hack Night!', slug: 'hack-night' })
    expect(calls.find((c) => c.method === 'POST')?.headers.get('X-CSRFToken')).toBe('tok')
  })

  it('New event: a slug taken is shown against the slug field', async () => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': meAs('ADMIN'),
      [LIST]: rows([]),
      'POST /api/admin/events': { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { slug: 'This slug is already used.' }) },
      ...adminRoutes,
    })
    const user = userEvent.setup()
    renderApp('/events')
    await screen.findByText('No events to show.')
    await user.click(screen.getByRole('button', { name: 'New event' }))
    const dialog = await screen.findByRole('dialog', { name: 'New event' })
    await user.type(within(dialog).getByLabelText('Title'), 'Quiz')
    await user.click(within(dialog).getByRole('button', { name: 'Create draft' }))
    await waitFor(() => expect(within(dialog).getByLabelText('Slug')).toHaveAccessibleDescription(/This slug is already used\./))
  })
})
