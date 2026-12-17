import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Role } from '../../api/types'
import { EVENT_STATES } from '../../api/events'
import * as blobs from '../../api/blobs'
import { installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { meAs } from '../../test/events'
import { renderApp } from '../../test/render'

// Slice 4.14d (C-1, C-2): the scoped "Your figures" card and the Coordinator's export. Fake values only.

const figure = (key: string, label: string, value: number, unit = 'count') => ({ key, label, value, unit, available: true, drill: null })
const answer = (role: Role, figures: unknown[], events: unknown[] = []) => ({
  json: { ok: true, role, computed_at: '2027-02-18T10:00:00+05:30', figures, events },
})
const EVENT = { ref: 'EV-AAAAAAAA', title: 'Robo race', state: 'LIVE', registered: 5, confirmed: 4, checked_in: 3 }
const BASE: Record<string, Handler> = {
  'GET /api/fest': { json: { ok: true, fest: { days: [] } } },
  'GET /api/audit/mine?page=1&page_size=5': { json: { ok: true, count: 0, next: null, previous: null, results: [] } },
  'GET /api/admin/events?page=1&page_size=1': { json: { ok: true, count: 1, next: null, previous: null, results: [] } },
  'GET /api/admin/coins/adjustments?state=PENDING_APPROVAL&page=1&page_size=1': { json: { ok: true, count: 0, results: [] } },
  'GET /api/admin/coins/reversals?state=PENDING_APPROVAL&page=1&page_size=1': { json: { ok: true, count: 0, results: [] } },
  ...Object.fromEntries(
    EVENT_STATES.map((s) => [
      `GET /api/admin/events?state=${s}&page=1&page_size=1`,
      { json: { ok: true, count: 0, next: null, previous: null, results: [] } },
    ]),
  ),
}
const MINE = 'GET /api/admin/staff-dashboard'

async function open(role: Role, routes: Record<string, Handler>) {
  setCsrfCookie('t')
  const all = { 'GET /api/auth/me': meAs(role), ...BASE, ...routes }
  const fetched = installFetch(all)
  renderApp('/')
  await screen.findByRole('heading', { level: 1, name: 'Home' })
  return fetched
}
const card = () => screen.getByRole('region', { name: 'Your figures' })

afterEach(() => vi.restoreAllMocks())

describe('scoped dashboard', () => {
  it.each(['COIN_MANAGER', 'SIDEQUEST_MANAGER', 'VENDOR'] as const)('%s sees its own figures and no export', async (role) => {
    await open(role, { [MINE]: answer(role, [figure('x.one', 'Own figure', 42, 'coins')]) })
    expect(await within(card()).findByText('Own figure')).toBeInTheDocument()
    expect(within(card()).getByText('42 coins')).toBeInTheDocument()
    expect(within(card()).queryByRole('checkbox')).toBeNull()
  })

  it.each(['ADMIN', 'VOLUNTEER'] as const)('%s has no scoped card and makes no request for it', async (role) => {
    const admin: Record<string, Handler> =
      role === 'ADMIN'
        ? Object.fromEntries([
            ['GET /api/admin/config', { status: 500, json: { ok: false, code: 'SERVER_ERROR', message: 'x', errors: {} } }],
            ['GET /api/admin/audit?page=1&page_size=5', { json: { ok: true, count: 0, results: [] } }],
            ...['registrations', 'orders', 'revenue', 'coins', 'predictions', 'vendors', 'accommodation', 'accounts', 'health', 'teams', 'attendance', 'sidequest', 'challenges'].map((g) => [
              `GET /api/admin/analytics/dashboard/${g}`,
              { status: 500, json: { ok: false, code: 'SERVER_ERROR', message: 'x', errors: {} } },
            ]),
          ])
        : {}
    const { calls } = await open(role, admin)
    expect(screen.queryByRole('region', { name: 'Your figures' })).toBeNull()
    expect(calls.some((c) => c.path.includes('staff-dashboard'))).toBe(false)
  })

  it('lets a Coordinator export an assigned event only after ticking the handling rule', async () => {
    const save = vi.spyOn(blobs, 'saveBlob').mockImplementation(() => undefined)
    const { calls } = await open('EVENT_COORDINATOR', {
      [MINE]: answer('EVENT_COORDINATOR', [figure('events.assigned', 'Events assigned to you', 1)], [EVENT]),
      'POST /api/admin/event-exports/EV-AAAAAAAA': { status: 201, json: { ok: true, export: { token: 'tkn', expires_in: 600, row_count: 5 } } },
      'POST /api/admin/event-exports/EV-AAAAAAAA/download': { text: 'a,b', headers: { 'Content-Type': 'text/csv' } },
    })
    const row = await within(card()).findByRole('row', { name: /Robo race/ })
    expect(within(row).getAllByRole('cell').map((c) => c.textContent).slice(0, 3)).toEqual(['5', '4', '3'])
    const button = within(card()).getByRole('button', { name: 'Export registrations for Robo race' })
    expect(button).toBeDisabled()
    await userEvent.click(within(card()).getByRole('checkbox'))
    await userEvent.click(button)
    await waitFor(() => expect(save).toHaveBeenCalledWith(expect.anything(), 'tf-event-EV-AAAAAAAA.csv'))
    const post = calls.find((c) => c.path.endsWith('/download'))
    expect(post?.body).toEqual({ token: 'tkn' })
  })

  it('shows the refusal when the Coordinator is no longer assigned at download', async () => {
    const save = vi.spyOn(blobs, 'saveBlob').mockImplementation(() => undefined)
    await open('EVENT_COORDINATOR', {
      [MINE]: answer('EVENT_COORDINATOR', [], [EVENT]),
      'POST /api/admin/event-exports/EV-AAAAAAAA': { status: 201, json: { ok: true, export: { token: 'tkn', expires_in: 600, row_count: 5 } } },
      'POST /api/admin/event-exports/EV-AAAAAAAA/download': { status: 403, json: { ok: false, code: 'FORBIDDEN', message: 'You may use only the events you are assigned to.', errors: {} } },
    })
    await userEvent.click(await within(card()).findByRole('checkbox'))
    await userEvent.click(within(card()).getByRole('button', { name: 'Export registrations for Robo race' }))
    expect(await within(card()).findByRole('alert')).toHaveTextContent('You do not have access to this.')
    expect(save).not.toHaveBeenCalled()
  })
})
