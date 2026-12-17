import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { ISSUED_LINES } from '../../api/analytics'
import type { Role } from '../../api/types'
import { installFetch } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { meAs } from '../../test/events'
import { renderApp } from '../../test/render'

// FR-ANL-3 / AT-ANL-06: the records behind two dashboard figures. Fake names and references only.

const AT = '2027-02-18T10:00:00+05:30'
const answer = (results: unknown[], count = results.length, total = 70): Handler => ({
  json: { ok: true, computed_at: AT, count, next: null, previous: null, total_coins: total, results },
})
const REDEMPTION = {
  ref: 'RD-AAAAAAAA', unique_user_id: 'TF26-00000001', stall: { ref: 'VN-AAAAAAAA', name: 'Chai Stall' },
  item: { ref: 'IT-AAAAAAAA', name: 'Chai' }, coins: 70, confirm_method: 'CODE', confirmed_at: AT, transaction_id: 'TX-AAAAAAAA',
}
const ISSUED = {
  transaction_id: 'TX-BBBBBBBB', unique_user_id: 'TF26-00000002', type: 'QUEST_REWARD', line: 'quest',
  line_label: 'SideQuest attempt rewards', coins: 70, source_type: 'attempt', created_at: AT,
}
const BASE = 'GET /api/admin/analytics'

async function open(path: string, routes: Record<string, Handler>, heading: string) {
  const fetched = installFetch({ 'GET /api/auth/me': meAs('ADMIN'), ...routes })
  renderApp(path)
  await screen.findByRole('heading', { level: 1, name: heading })
  return fetched
}

describe('redemption records', () => {
  it('lists the redemptions with the server totals and no name or contact detail', async () => {
    await open('/reports/redemptions', { [`${BASE}/redemptions`]: answer([REDEMPTION]) }, 'Redemptions')
    const table = await screen.findByRole('table', { name: 'Confirmed redemptions' })
    for (const text of ['RD-AAAAAAAA', 'TF26-00000001', 'Chai Stall (VN-AAAAAAAA)', 'Chai (IT-AAAAAAAA)', 'TX-AAAAAAAA']) {
      expect(within(table).getByText(text)).toBeInTheDocument()
    }
    expect(screen.getByText('1 redemptions, 70 coins.')).toBeInTheDocument()
    expect(screen.getByText(/Computed at 10:00:00/)).toBeInTheDocument()
  })

  it('asks with the filters of the drill link, and pages on keeping them', async () => {
    const first = `${BASE}/redemptions?vendor=VN-AAAAAAAA`
    const second = `${BASE}/redemptions?vendor=VN-AAAAAAAA&page=2`
    const { calls } = await open('/reports/redemptions?vendor=VN-AAAAAAAA', { [first]: answer([REDEMPTION], 51), [second]: answer([REDEMPTION], 51) }, 'Redemptions')
    expect(await screen.findByText('51 redemptions, 70 coins.')).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'Stall reference' })).toHaveValue('VN-AAAAAAAA')
    await userEvent.click(screen.getByRole('button', { name: 'Next' }))
    await waitFor(() => expect(calls.some((c) => c.path.endsWith('redemptions?vendor=VN-AAAAAAAA&page=2'))).toBe(true))
  })

  it('sends a typed filter only when applied, and can clear it', async () => {
    const filtered = `${BASE}/redemptions?item=IT-AAAAAAAA`
    const { calls } = await open('/reports/redemptions', { [`${BASE}/redemptions`]: answer([], 0, 0), [filtered]: answer([REDEMPTION]) }, 'Redemptions')
    expect(await screen.findByText('No records match.')).toBeInTheDocument()
    await userEvent.type(screen.getByRole('textbox', { name: 'Item reference' }), 'IT-AAAAAAAA')
    expect(calls.some((c) => c.path.includes('item='))).toBe(false)
    await userEvent.click(screen.getByRole('button', { name: 'Apply filters' }))
    expect(await screen.findByRole('table', { name: 'Confirmed redemptions' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
    expect(await screen.findByText('No records match.')).toBeInTheDocument()
  })

  it('shows the server refusal with Retry', async () => {
    await open('/reports/redemptions?vendor=nope', { [`${BASE}/redemptions?vendor=nope`]: { status: 400, json: { ok: false, code: 'VALIDATION_FAILED', message: 'The request is invalid.', errors: { vendor: 'Use a reference.' } } } }, 'Redemptions')
    expect(await screen.findByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })
})

describe('issued coin records', () => {
  it('lists the entries, filtered to the route the figure linked', async () => {
    await open('/reports/issued-coins?line=quest', { [`${BASE}/issued-coins?line=quest`]: answer([ISSUED]) }, 'Coins issued')
    const table = await screen.findByRole('table', { name: 'Entries that issued coins' })
    expect(within(table).getByText('TX-BBBBBBBB')).toBeInTheDocument()
    expect(within(table).getByText('SideQuest attempt rewards')).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Route' })).toHaveValue('quest')
    expect(screen.getByText('1 entries, 70 coins.')).toBeInTheDocument()
  })

  it('the route filter offers exactly the issued lines of the circulation report', () => {
    const files = import.meta.glob('../../../../backend/apps/analytics/reports/circulation.py', { query: '?raw', import: 'default', eager: true }) as Record<string, string>
    const text = Object.values(files)[0] ?? ''
    const backend = [...text.matchAll(/"(\w+)": \("([^"]+)", ISSUED\)/g)].map((m) => [m[1], m[2]])
    expect(backend.length).toBeGreaterThan(0)
    expect(ISSUED_LINES).toEqual(backend)
  })
})

describe('the dashboard links reach the records (ED-35: Admin only)', () => {
  it('follows "Total redemptions" from Home to the list', async () => {
    const group = (name: string): Handler => ({
      json: {
        ok: true, group: name, computed_at: AT, available: true,
        figures: name === 'vendors' ? [{ key: 'vendors.redemptions', label: 'Total redemptions', value: 1, unit: 'count', available: true, drill: { route: '/reports/redemptions', params: {} } }] : [],
      },
    })
    const groups = Object.fromEntries(
      ['registrations', 'orders', 'revenue', 'coins', 'predictions', 'vendors', 'accommodation', 'accounts', 'health', 'teams', 'attendance', 'sidequest', 'challenges'].map((g) => [`${BASE}/dashboard/${g}`, group(g)]),
    )
    // the other Home cards are not under test: each shows its own error
    const unused: Handler = { status: 500, json: { ok: false, code: 'SERVER_ERROR', message: 'Not mocked here.', errors: {} } }
    const others = Object.fromEntries(['config', 'audit?page=1&page_size=5'].map((p) => [`GET /api/admin/${p}`, unused]))
    installFetch({ 'GET /api/auth/me': meAs('ADMIN'), ...others, ...groups, [`${BASE}/redemptions`]: answer([REDEMPTION]) })
    renderApp('/')
    await userEvent.click(await screen.findByRole('link', { name: 'Total redemptions' }))
    expect(await screen.findByRole('table', { name: 'Confirmed redemptions' })).toBeInTheDocument()
  })

  it.each(['COIN_MANAGER', 'EVENT_COORDINATOR', 'VOLUNTEER', 'VENDOR', 'SIDEQUEST_MANAGER'] as Role[])('%s sees "No access" and no request', async (role) => {
    for (const path of ['/reports/redemptions', '/reports/issued-coins']) {
      const { calls } = installFetch({ 'GET /api/auth/me': meAs(role) })
      const view = renderApp(path)
      expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
      expect(calls.some((c) => c.path.includes('analytics'))).toBe(false)
      view.unmount()
    }
  })
})
