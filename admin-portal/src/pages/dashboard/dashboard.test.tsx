import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Role } from '../../api/types'
import { EVENT_STATES } from '../../api/events'
import { installFetch } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { meAs } from '../../test/events'
import { renderApp } from '../../test/render'

const page = (count: number, results: unknown[] = []) => ({ json: { ok: true, count, next: null, previous: null, results } })
const ROW = (n: number) => ({ audit_id: `a${n}`, created_at: '2027-02-18T10:00:00+05:30', action: 'ACCOUNT_SUSPENDED', module: 'ACCOUNTS' })

const FESTIVAL: Record<string, Handler> = {
  'GET /api/admin/config': { json: { ok: true, config: { festival_name: 'Techfiesta', edition: "'27", festival_start_date: '2027-02-18', festival_end_date: '2027-02-20' }, days: [], version: 1 } },
}
const EVENTS: Record<string, Handler> = {
  'GET /api/admin/events?page=1&page_size=1': page(7),
  ...Object.fromEntries(EVENT_STATES.map((s, i) => [`GET /api/admin/events?state=${s}&page=1&page_size=1`, page(i === 0 ? 3 : i === 1 ? 4 : 0)])),
}
const COINS: Record<string, Handler> = {
  'GET /api/admin/coins/adjustments?state=PENDING_APPROVAL&page=1&page_size=1': page(3),
  'GET /api/admin/coins/reversals?state=PENDING_APPROVAL&page=1&page_size=1': page(1),
}
// Slice 4.14a1 (plan A.8): the Admin's Home shows one card per analytics group, each loaded on its own.
const figure = (key: string, label: string, value: number | string, extra: Record<string, unknown> = {}) => ({
  key, label, value, unit: 'count', available: true, drill: null, ...extra,
})
const GROUP_FIGURES: Record<string, unknown[]> = {
  registrations: [figure('registrations.total', 'Total registrations', 12)],
  orders: [figure('orders.created', 'Orders created', 7, { drill: { route: '/audit', params: { action: 'registration.checkout_blocked' } } })],
  revenue: [figure('revenue.total', 'Total collected', 250000, { unit: 'paise' })],
  coins: [figure('coins.in_circulation', 'Total still in circulation', 1234567, { unit: 'coins' })],
  predictions: [figure('predictions.open', 'Open markets', 2)],
  vendors: [figure('vendors.redemptions', 'Total redemptions', 9)],
  accommodation: [figure('accommodation.housed.gender.TEST_G1', 'Housed: Test group one', '<5'), figure('accommodation.revenue', 'Accommodation revenue', 0, { unit: 'paise' })],
  accounts: [figure('accounts.participants', 'Total participants', 40)],
  health: [figure('health.indicator.topup_velocity', 'Top-up velocity', 0, { available: false })],
  teams: [figure('teams.at_risk', 'Teams at risk of voiding before roster lock', 3)],
  attendance: [figure('attendance.rate', 'Attendance rate against confirmed', 50, { unit: 'percent' })],
  sidequest: [figure('sidequest.unresolved_flags', 'Unresolved flags', 1)],
  challenges: [figure('challenges.failed', 'Failed', 4, { drill: { route: '/reports/records/challenge-assignments', params: { state: 'FAILED' } } })],
}
const answer = (group: string, extra: Record<string, unknown> = {}) => ({
  json: { ok: true, group, computed_at: '2027-02-18T10:00:00+05:30', figures: GROUP_FIGURES[group], available: true, ...extra },
})
const ANALYTICS: Record<string, Handler> = Object.fromEntries(
  Object.keys(GROUP_FIGURES).map((g) => [`GET /api/admin/analytics/dashboard/${g}`, answer(g, g === 'coins' ? { balanced: true } : {})]),
)
const AUDIT: Record<string, Handler> = { 'GET /api/admin/audit?page=1&page_size=5': page(2, [ROW(1), ROW(2)]) }
const MINE: Record<string, Handler> = { 'GET /api/audit/mine?page=1&page_size=5': page(1, [ROW(3)]) }
const FEST: Record<string, Handler> = {
  'GET /api/fest': { json: { ok: true, fest: { days: [{ day: 1, label: null, date: '2027-02-18' }, { day: 2, label: null, date: '2027-02-19' }] } } },
}

// Slice 4.14d (C-1): the scoped roles of SRS section 2.4 read their own figures from one route.
const SCOPED: Record<string, Handler> = {
  'GET /api/admin/staff-dashboard': { json: { ok: true, role: 'COIN_MANAGER', computed_at: '2027-02-18T10:00:00+05:30', figures: [], events: [] } },
}

const ROUTES: Record<Role, Record<string, Handler>> = {
  ADMIN: { ...FESTIVAL, ...ANALYTICS, ...AUDIT },
  COIN_MANAGER: { ...FEST, ...SCOPED, ...COINS, ...MINE },
  SIDEQUEST_MANAGER: { ...FEST, ...SCOPED, ...MINE },
  // Deliberate change, ED-C16 (SD-122): a Coordinator no longer reads accounts, so no People card or request.
  EVENT_COORDINATOR: { ...FEST, ...SCOPED, ...EVENTS, ...MINE },
  VOLUNTEER: { ...FEST, ...MINE },
  VENDOR: { ...FEST, ...SCOPED, ...MINE },
  PARTICIPANT: {},
}

const GROUP_TITLES = ['Registrations', 'Orders', 'Revenue', 'Coin economy', 'Predictions', 'Vendors', 'Accommodation', 'Accounts', 'Operational health', 'Teams', 'Attendance', 'SideQuest', 'Challenges']
const CARDS = ['Festival', ...GROUP_TITLES, 'Recent activity', 'Modules under development']
const EXPECTED: Record<string, string[]> = {
  ADMIN: CARDS,
  COIN_MANAGER: ['Festival', 'Your figures', 'Coins', 'Recent activity', 'Modules under development'],
  SIDEQUEST_MANAGER: ['Festival', 'Your figures', 'Recent activity', 'Modules under development'],
  EVENT_COORDINATOR: ['Festival', 'Your figures', 'Events', 'Recent activity', 'Modules under development'],
  VOLUNTEER: ['Festival', 'Recent activity', 'Modules under development'],
  VENDOR: ['Festival', 'Your figures', 'Recent activity', 'Modules under development'],
}

async function open(role: Role, extra: Record<string, Handler> = {}) {
  const fetched = installFetch({ 'GET /api/auth/me': meAs(role), ...ROUTES[role], ...extra })
  renderApp('/')
  await screen.findByRole('heading', { level: 1, name: 'Home' })
  return fetched
}
const card = (name: string) => screen.getByRole('region', { name })
const requests = (calls: Array<{ path: string }>) => calls.map((c) => c.path).filter((p) => p !== '/api/auth/me')

describe('dashboard cards per role', () => {
  it.each(Object.keys(EXPECTED))('%s gets exactly its cards and makes only its requests', async (role) => {
    const { calls } = await open(role as Role)
    await screen.findByText(/Dates not set|February/, undefined, { timeout: 3000 }).catch(() => undefined)
    const names = screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)
    expect(names).toEqual(EXPECTED[role])
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
    const expectedPaths = Object.keys(ROUTES[role as Role]).map((k) => k.replace('GET ', ''))
    await screen.findAllByRole('link')
    await waitFor(() => expect(new Set(requests(calls)).size).toBe(expectedPaths.length))
    expect(requests(calls).sort()).toEqual(expectedPaths.sort())
  })

  it('shows the Admin the analytics groups with their figures, drill links and computed-at times', async () => {
    await open('ADMIN')
    expect(await within(card('Festival')).findByText('Techfiesta')).toBeInTheDocument()
    const regs = card('Registrations')
    expect(await within(regs).findByText('Total registrations')).toBeInTheDocument()
    expect(within(regs).getByText('12')).toBeInTheDocument()
    expect(within(regs).getByText(/Computed at 10:00:00/)).toBeInTheDocument()
    expect(within(regs).getByRole('button', { name: 'Refresh' })).toBeInTheDocument()
    const orders = card('Orders')
    expect(await within(orders).findByRole('link', { name: 'Orders created' })).toHaveAttribute('href', '/audit?action=registration.checkout_blocked')
    expect(await within(card('Revenue')).findByText('\u20B92,500')).toBeInTheDocument()
    expect(await within(card('Coin economy')).findByText('12,34,567 coins')).toBeInTheDocument()
    expect(await within(card('Challenges')).findByRole('link', { name: 'Failed' })).toHaveAttribute('href', '/reports/records/challenge-assignments?state=FAILED')
    const stay = card('Accommodation')
    expect(await within(stay).findByText('<5')).toBeInTheDocument()
    expect(within(stay).getByText('Housed: Test group one').closest('a')).toBeNull()
    expect(await within(card('Operational health')).findByText('No data yet')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).toBeNull()
    expect(await within(card('Recent activity')).findAllByText('Account suspended')).toHaveLength(2)
    expect(within(card('Recent activity')).getByRole('link', { name: 'Open audit log' })).toHaveAttribute('href', '/audit')
  })

  it('shows a red banner at the top when the circulation does not balance', async () => {
    await open('ADMIN', { 'GET /api/admin/analytics/dashboard/coins': answer('coins', { balanced: false }) })
    const banner = await screen.findByRole('alert')
    expect(banner).toHaveTextContent('The coin circulation does not balance.')
    expect(within(banner).getByRole('link', { name: 'Open the circulation report' })).toHaveAttribute('href', '/reports/circulation')
  })

  it('refreshes one group on its own button', async () => {
    const { calls } = await open('ADMIN')
    const orders = card('Orders')
    await within(orders).findByText('Orders created')
    const before = calls.filter((c) => c.path === '/api/admin/analytics/dashboard/orders').length
    await userEvent.click(within(orders).getByRole('button', { name: 'Refresh' }))
    await waitFor(() => expect(calls.filter((c) => c.path === '/api/admin/analytics/dashboard/orders').length).toBe(before + 1))
    expect(calls.filter((c) => c.path === '/api/admin/analytics/dashboard/registrations')).toHaveLength(1)
  })

  it('shows a non-Admin their own history and the public dates, with no Admin requests', async () => {
    const { calls } = await open('VOLUNTEER')
    expect(await within(card('Festival')).findByText(/18 February 2027 to 19 February 2027/)).toBeInTheDocument()
    expect(await within(card('Recent activity')).findByText('Account suspended')).toBeInTheDocument()
    expect(requests(calls).some((p) => p.startsWith('/api/admin'))).toBe(false)
  })

  // Deliberate change, ED-C16 (SD-122): was "counts a Coordinator's accounts as Volunteers".
  it('gives a Coordinator no People card', async () => {
    await open('EVENT_COORDINATOR')
    expect(await within(card('Events')).findByText('7')).toBeInTheDocument()
    expect(screen.queryByText('People')).not.toBeInTheDocument()
  })

  it('says "Name not set" rather than showing a constant as the festival name', async () => {
    await open('ADMIN', {
      'GET /api/admin/config': { json: { ok: true, config: { festival_name: null, edition: null, festival_start_date: null, festival_end_date: null }, days: [], version: 1 } },
    })
    expect(await within(card('Festival')).findByText('Name not set')).toBeInTheDocument()
  })

  it('shows a non-Admin the published festival name and dates from the public endpoint', async () => {
    await open('COIN_MANAGER', {
      'GET /api/fest': { json: { ok: true, fest: { name: 'Public Fest Name', edition: '2027 Edition', start: '2027-02-18', end: '2027-02-20', days: [] } } },
    })
    expect(await within(card('Festival')).findByText('Public Fest Name')).toBeInTheDocument()
    expect(within(card('Festival')).getByText(/18 February 2027 to 20 February 2027/)).toBeInTheDocument()
  })

  it('says so when dates are not set and when a list is empty', async () => {
    await open('ADMIN', {
      'GET /api/admin/config': { json: { ok: true, config: { festival_name: 'Techfiesta', edition: null, festival_start_date: null, festival_end_date: null }, days: [], version: 1 } },
      'GET /api/admin/audit?page=1&page_size=5': page(0),
    })
    expect(await within(card('Festival')).findByText('Dates not set')).toBeInTheDocument()
    expect(await within(card('Recent activity')).findByText('No recent activity.')).toBeInTheDocument()
  })

  it('shows one failing group as an error with Retry while the others still render', async () => {
    await open('ADMIN', { 'GET /api/admin/analytics/dashboard/vendors': { status: 500, json: { ok: false, code: 'SERVER_ERROR', message: 'Server broke.', errors: {} } } })
    expect(await within(card('Vendors')).findByRole('alert')).toBeInTheDocument()
    expect(within(card('Vendors')).getByRole('button', { name: 'Retry' })).toBeInTheDocument()
    expect(await within(card('Registrations')).findByText('Total registrations')).toBeInTheDocument()
    expect(card('Modules under development')).toBeInTheDocument()
  })

  it('lists the modules under development as static text, with no request', async () => {
    await open('VENDOR')
    const list = within(card('Modules under development'))
    for (const m of ['Registration and checkout', 'Payments', 'SideQuest', 'Predictions', 'Redemption and vendors', 'Announcements', 'Accommodation']) {
      expect(list.getByText(m)).toBeInTheDocument()
    }
    expect(list.queryByText('Analytics and reports')).toBeNull()
  })
})

describe('demonstration banner', () => {
  it('shows in the development build (import.meta.env.DEV)', async () => {
    expect(import.meta.env.DEV).toBe(true)
    await open('VENDOR')
    expect(screen.getByText('Demonstration environment: every name and record here is sample data.')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).toBeNull()
  })
})
