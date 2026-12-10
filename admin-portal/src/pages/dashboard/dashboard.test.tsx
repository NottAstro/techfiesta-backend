import { screen, within } from '@testing-library/react'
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
const CONTENT: Record<string, Handler> = {
  'GET /api/admin/sponsors?page=1&page_size=1': page(12),
  'GET /api/admin/speakers?page=1&page_size=1': page(5),
  'GET /api/admin/faq?page=1&page_size=1': page(9),
}
const PEOPLE: Record<string, Handler> = {
  'GET /api/admin/accounts?page=1&page_size=1': page(6),
  'GET /api/admin/accounts?role=PARTICIPANT&page=1&page_size=1': page(1),
  'GET /api/admin/accounts/external?page=1&page_size=1': page(2),
}
const COINS: Record<string, Handler> = {
  'GET /api/admin/coins/adjustments?state=PENDING_APPROVAL&page=1&page_size=1': page(3),
  'GET /api/admin/coins/reversals?state=PENDING_APPROVAL&page=1&page_size=1': page(1),
}
const AUDIT: Record<string, Handler> = { 'GET /api/admin/audit?page=1&page_size=5': page(2, [ROW(1), ROW(2)]) }
const MINE: Record<string, Handler> = { 'GET /api/audit/mine?page=1&page_size=5': page(1, [ROW(3)]) }
const FEST: Record<string, Handler> = {
  'GET /api/fest': { json: { ok: true, fest: { days: [{ day: 1, label: null, date: '2027-02-18' }, { day: 2, label: null, date: '2027-02-19' }] } } },
}

const ROUTES: Record<Role, Record<string, Handler>> = {
  ADMIN: { ...FESTIVAL, ...EVENTS, ...CONTENT, ...PEOPLE, ...COINS, ...AUDIT },
  COIN_MANAGER: { ...FEST, ...COINS, ...MINE },
  SIDEQUEST_MANAGER: { ...FEST, ...MINE },
  // The server narrows a Coordinator's accounts list to Volunteers (D-4): no participant request for them.
  EVENT_COORDINATOR: { ...FEST, ...EVENTS, 'GET /api/admin/accounts?page=1&page_size=1': page(3), ...MINE },
  VOLUNTEER: { ...FEST, ...MINE },
  VENDOR: { ...FEST, ...MINE },
  PARTICIPANT: {},
}

const CARDS = ['Festival', 'Events', 'Public content', 'People', 'Coins', 'Recent activity', 'Modules under development']
const EXPECTED: Record<string, string[]> = {
  ADMIN: CARDS,
  COIN_MANAGER: ['Festival', 'Coins', 'Recent activity', 'Modules under development'],
  SIDEQUEST_MANAGER: ['Festival', 'Recent activity', 'Modules under development'],
  EVENT_COORDINATOR: ['Festival', 'Events', 'People', 'Recent activity', 'Modules under development'],
  VOLUNTEER: ['Festival', 'Recent activity', 'Modules under development'],
  VENDOR: ['Festival', 'Recent activity', 'Modules under development'],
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
    expect(requests(calls).sort()).toEqual(expectedPaths.sort())
  })

  it('shows the Admin the real numbers', async () => {
    await open('ADMIN')
    expect(await within(card('Festival')).findByText('Techfiesta')).toBeInTheDocument()
    expect(within(card('Festival')).getByText(/18 February 2027 to 20 February 2027/)).toBeInTheDocument()
    const events = card('Events')
    expect(await within(events).findByText('7')).toBeInTheDocument()
    expect(within(events).getByText('Draft').nextSibling).toHaveTextContent('3')
    expect(within(events).getByText('Published').nextSibling).toHaveTextContent('4')
    const content = card('Public content')
    expect(await within(content).findByText('12')).toBeInTheDocument()
    expect(within(content).getByText('Speakers and judges').nextSibling).toHaveTextContent('5')
    expect(within(content).getByText('FAQ entries').nextSibling).toHaveTextContent('9')
    const people = card('People')
    expect(await within(people).findByText('Staff accounts')).toBeInTheDocument()
    // 6 accounts of every role, 1 of them a participant: 5 staff.
    expect(within(people).getByText('Staff accounts').nextSibling).toHaveTextContent('5')
    expect(within(people).getByText('Participants').nextSibling).toHaveTextContent('1')
    expect(within(people).getByText('External participants waiting for approval').nextSibling).toHaveTextContent('2')
    expect(await within(card('Coins')).findByText('4')).toBeInTheDocument()
    const activity = card('Recent activity')
    expect(await within(activity).findAllByText('Account suspended')).toHaveLength(2)
    expect(within(activity).getByRole('link', { name: 'Open audit log' })).toHaveAttribute('href', '/audit')
  })

  it('shows a non-Admin their own history and the public dates, with no Admin requests', async () => {
    const { calls } = await open('VOLUNTEER')
    expect(await within(card('Festival')).findByText(/18 February 2027 to 19 February 2027/)).toBeInTheDocument()
    expect(await within(card('Recent activity')).findByText('Account suspended')).toBeInTheDocument()
    expect(requests(calls).some((p) => p.startsWith('/api/admin'))).toBe(false)
  })

  it('counts a Coordinator’s accounts as Volunteers (the server narrows their list), with no participant line', async () => {
    await open('EVENT_COORDINATOR')
    const people = card('People')
    expect(await within(people).findByText('Volunteers')).toBeInTheDocument()
    expect(within(people).getByText('Volunteers').nextSibling).toHaveTextContent('3')
    expect(within(people).queryByText('Participants')).not.toBeInTheDocument()
    expect(within(people).queryByText('Staff accounts')).not.toBeInTheDocument()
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

  it('shows one failing card as an error while the others still render', async () => {
    await open('ADMIN', { 'GET /api/admin/sponsors?page=1&page_size=1': { status: 500, json: { ok: false, code: 'SERVER_ERROR', message: 'Server broke.', errors: {} } } })
    expect(await within(card('Public content')).findByRole('alert')).toBeInTheDocument()
    expect(within(card('Public content')).getByRole('button', { name: 'Retry' })).toBeInTheDocument()
    expect(await within(card('Events')).findByText('7')).toBeInTheDocument()
    expect(await within(card('Coins')).findByText('4')).toBeInTheDocument()
    expect(card('Modules under development')).toBeInTheDocument()
  })

  it('lists the modules under development as static text, with no request', async () => {
    await open('VENDOR')
    const list = within(card('Modules under development'))
    for (const m of ['Registration and checkout', 'Payments', 'SideQuest', 'Predictions', 'Redemption and vendors', 'Announcements', 'Accommodation', 'Analytics and reports']) {
      expect(list.getByText(m)).toBeInTheDocument()
    }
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
