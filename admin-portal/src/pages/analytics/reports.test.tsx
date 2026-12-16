import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Role } from '../../api/types'
import { installFetch } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { meAs } from '../../test/events'
import { renderApp } from '../../test/render'

// Slice 4.14a1 (plan A.8; CONVENTIONS 9w): the Reports section. Fake names and references only.

const AT = '2027-02-18T10:00:00+05:30'
const FUNNEL = {
  json: {
    ok: true, computed_at: AT,
    events: [{
      event: { ref: 'EV-AAAAAAAA', title: 'Hack Night' },
      stages: [
        { key: 'registered', label: 'Registered', count: 5, available: true },
        { key: 'paid', label: 'Paid', count: 0, available: false },
        { key: 'confirmed', label: 'Confirmed', count: 0, available: false },
        { key: 'checked_in', label: 'Checked in', count: 0, available: false },
      ],
      drop_off: [
        { from: 'registered', to: 'paid', label: 'Registered to Paid', count: 5, percent: 100, available: false },
        { from: 'paid', to: 'confirmed', label: 'Paid to Confirmed', count: 0, percent: null, available: false },
        { from: 'confirmed', to: 'checked_in', label: 'Confirmed to Checked in', count: 0, percent: null, available: false },
      ],
      teams: {
        paid: 2, confirmed: 1, waiting: 1, voided: 0,
        reasons: { invitations_outstanding: 1, accounts_not_activated: 0, below_minimum: 1, other: 0 },
        unconfirmed: [{ team: 'TM-AAAAAAAA', status: 'WAITING', reasons: ['invitations_outstanding', 'below_minimum'] }],
      },
    }],
  },
}
const OVERSIGHT = {
  json: {
    ok: true, computed_at: AT, window: { from: '2027-02-12', to: '2027-02-18' }, minimum_volume: 20,
    medians: { flag_rate: 5, approval_rate: null },
    results: [{ actor: { id: 8, name: 'Lab Volunteer', role: 'VOLUNTEER' }, started: 30, handled: 30, decided: 0, approved: 0, flagged: 29, proctored: 30, lab_flagged: 29, verified: 0, flag_rate: 96.7, approval_rate: null, outlier: ['flag_rate'] }],
  },
}
const CIRC = (balanced: boolean) => ({
  json: {
    ok: true, computed_at: AT, balanced, unmapped: balanced ? [] : [{ type: 'LEADERBOARD_REWARD', direction: null, entries: 1, coins: 300 }],
    lines: [
      { key: 'leaderboard', label: 'Leaderboard rewards', side: 'ISSUED', entries: 1, coins: 300 },
      { key: 'redeemed', label: 'Redeemed at stalls', side: 'REMOVED', entries: 2, coins: 70 },
    ],
    issued_total: 300, removed_total: 70, in_circulation: 230, held: 30, spendable: 200, purchased: 100, earned: 200,
    checks: { issued_minus_removed: 230, balances_sum: balanced ? 230 : 537, entries_effect_sum: 230 },
    differences: {}, inventory_value: 150, circulation_exceeds_inventory: true, excess_over_inventory: 50,
    rounding_surplus: { available: false, coins: 0 },
  },
})
const HOLDS = (next: number | null = null) => ({
  json: {
    ok: true, computed_at: AT, unresolved_markets: 1,
    totals: { count: 2, coins: 110, by_kind: [{ kind: 'REDEMPTION', count: 1, coins: 70, age_buckets: { lt_5_minutes: 1 } }] },
    results: [{ cursor: 1, ref: 'HD-AAAAAAAA', kind: 'REDEMPTION', unique_user_id: 'TF26-00000001', amount: 70, age_seconds: 400, created_at: AT, expires_at: null, source: { type: 'redemption', ref: 'RD-AAAAAAAA' } }],
    next_after: next,
  },
})
const STAFF = { json: { ok: true, computed_at: AT, window: { from: '2027-02-12', to: '2027-02-18' }, results: [{ actor: { id: 3, name: 'Coin Person', role: 'COIN_MANAGER' }, total: 4, actions: [{ action: 'coins.adjustment_requested', count: 4 }] }] } }
const MANAGERS = {
  json: {
    ok: true, computed_at: AT, window: { from: '2027-02-12', to: '2027-02-18' },
    coin_managers: [{ actor: { id: 3, name: 'Coin Person', role: 'COIN_MANAGER' }, manual_credit: { count: 2, value: 540 }, manual_debit: { count: 1, value: 30 }, adjustment_credit: { count: 0, value: 0 }, adjustment_debit: { count: 0, value: 0 }, reversal: { count: 0, value: 0 }, approvals_requested: 3, approvals_granted: 1, approvals_refused: 1, pending: 1, cancelled: 0 }],
    admins: [], decisions: [{ actor: { id: 1, name: 'Fest Admin', role: 'ADMIN' }, granted: 1, refused: 1 }],
  },
}
const indicator = (kind: string, label: string, over: Record<string, unknown> = {}) => ({
  json: { ok: true, computed_at: AT, defaults: {}, results: [{ kind, label, period: 'day', threshold: 3, default_threshold: 3, status: 'OK', rows: [], ...over }] },
})

function routes(over: Record<string, Handler> = {}, role: Role = 'ADMIN'): Record<string, Handler> {
  return {
    'GET /api/auth/me': meAs(role),
    'GET /api/admin/analytics/funnel': FUNNEL,
    'GET /api/admin/analytics/circulation': CIRC(true),
    'GET /api/admin/analytics/holds': HOLDS(),
    'GET /api/admin/analytics/staff-activity': STAFF,
    'GET /api/admin/analytics/coin-managers': MANAGERS,
    'GET /api/admin/analytics/oversight': OVERSIGHT,
    'GET /api/admin/analytics/indicators?kind=terminal_mismatch': indicator('terminal_mismatch', 'Results submitted from a terminal other than the assigned one', { threshold: 1, default_threshold: 1 }),
    'GET /api/admin/analytics/indicators?kind=lookup_keys': indicator('lookup_keys', 'One participant under different lookup keys'),
    'GET /api/admin/analytics/indicators?kind=proctor_outliers': indicator('proctor_outliers', 'Proctor approval or flag rate far from their peers', { period: 'period', rows: [{ unique_user_id: null, stall: null, period: '2027-02-12 to 2027-02-18', count: 30, actor: { id: 8, name: 'Lab Volunteer', role: 'VOLUNTEER' }, deviates: ['flag_rate'] }] }),
    'GET /api/admin/analytics/indicators?kind=refused_redemptions': indicator('refused_redemptions', 'Repeated redemptions refused for an insufficient balance', { rows: [{ unique_user_id: 'TF26-00000009', stall: null, period: '2027-02-18', count: 4 }] }),
    'GET /api/admin/analytics/indicators?kind=stall_concentration': indicator('stall_concentration', 'Redemptions concentrated at one stall'),
    'GET /api/admin/analytics/indicators?kind=topup_velocity': indicator('topup_velocity', 'Top-up velocity', { period: 'hour', status: 'NOT_AVAILABLE' }),
    ...over,
  }
}
async function open(path: string, over: Record<string, Handler> = {}, heading?: string) {
  const fetched = installFetch(routes(over))
  renderApp(path)
  await screen.findByRole('heading', { level: 1, name: heading ?? /./ })
  return fetched
}

describe('navigation and role gating (ED-35, ED-C16)', () => {
  it('shows the Reports link to the Admin only', async () => {
    await open('/reports', {}, 'Reports')
    expect(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Reports' })).toBeInTheDocument()
  })

  it.each(['COIN_MANAGER', 'EVENT_COORDINATOR', 'VOLUNTEER', 'VENDOR', 'SIDEQUEST_MANAGER'] as Role[])('%s sees "No access" and no request', async (role) => {
    for (const path of ['/reports', '/reports/funnel', '/reports/circulation', '/reports/holds', '/reports/staff', '/reports/coin-managers', '/reports/indicators', '/reports/oversight']) {
      const { calls } = installFetch({ 'GET /api/auth/me': meAs(role) })
      const view = renderApp(path)
      expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
      expect(calls.some((c) => c.path.includes('analytics'))).toBe(false)
      view.unmount()
    }
  })
})

describe('the funnel', () => {
  it('shows stages and drop-off, and says "No data yet" for a stage nobody produces yet', async () => {
    await open('/reports/funnel', {}, 'Registration funnel')
    const stages = await screen.findByRole('table', { name: 'Stages for Hack Night' })
    expect(within(stages).getByText('5')).toBeInTheDocument()
    expect(within(stages).getAllByText('No data yet')).toHaveLength(3)
    expect(await screen.findByText(/Computed at 10:00:00/)).toBeInTheDocument()
    const drop = screen.getByRole('table', { name: 'Drop-off for Hack Night' })
    expect(within(drop).getAllByText('No data yet').length).toBeGreaterThan(0)
  })

  it('offers an event picker that asks for one event', async () => {
    const { calls } = await open('/reports/funnel', { 'GET /api/admin/analytics/funnel?event=EV-AAAAAAAA': FUNNEL }, 'Registration funnel')
    await screen.findByRole('table', { name: 'Stages for Hack Night' })
    await waitFor(() => expect(screen.getByRole('option', { name: 'Hack Night' })).toBeInTheDocument())
    await userEvent.selectOptions(screen.getByRole('combobox', { name: /Event/ }), 'EV-AAAAAAAA')
    await waitFor(() => expect(calls.some((c) => c.path.includes('funnel?event=EV-AAAAAAAA'))).toBe(true))
  })

  it('shows an error with Retry when the report fails', async () => {
    await open('/reports/funnel', { 'GET /api/admin/analytics/funnel': { status: 500, json: { ok: false, code: 'SERVER_ERROR', message: 'Server broke.', errors: {} } } }, 'Registration funnel')
    expect((await screen.findAllByRole('alert')).length).toBeGreaterThan(0)
    expect(screen.getAllByRole('button', { name: 'Retry' }).length).toBeGreaterThan(0)
  })
})

describe('coin circulation', () => {
  it('shows the lines, the totals and the balanced status', async () => {
    await open('/reports/circulation', {}, 'Coin circulation')
    expect(await screen.findByText('The report balances: all three figures agree.')).toBeInTheDocument()
    const lines = screen.getByRole('table', { name: 'Coins by route' })
    expect(within(lines).getByText('Leaderboard rewards')).toBeInTheDocument()
    expect(screen.getByText(/Spendable coins exceed the inventory by 50 coins/)).toBeInTheDocument()
    expect(screen.getByText(/Rounding surplus from team coin splitting/)).toHaveTextContent('No data yet')
    expect(screen.queryByText('The coin circulation does not balance.')).toBeNull()
  })

  it('shows an imbalance as a red alert, not a footnote', async () => {
    await open('/reports/circulation', { 'GET /api/admin/analytics/circulation': CIRC(false) }, 'Coin circulation')
    const alert = (await screen.findByText('The coin circulation does not balance.')).closest('[role="alert"]')
    expect(alert).not.toBeNull()
    expect(alert).toHaveTextContent('LEADERBOARD_REWARD')
  })
})

describe('active holds', () => {
  it('lists the holds with type, participant, amount and age', async () => {
    await open('/reports/holds', {}, 'Active holds')
    const table = await screen.findByRole('table', { name: 'Active holds, oldest first' })
    expect(within(table).getByText('TF26-00000001')).toBeInTheDocument()
    expect(within(table).getByText('6 min')).toBeInTheDocument()
    expect(screen.getByText(/2 active holds, 110 coins held/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Next 100' })).toBeNull()
  })

  it('pages on, and filters by type', async () => {
    const { calls } = await open('/reports/holds', { 'GET /api/admin/analytics/holds': HOLDS(1), 'GET /api/admin/analytics/holds?after=1': HOLDS(), 'GET /api/admin/analytics/holds?kind=PREDICTION': HOLDS() }, 'Active holds')
    await userEvent.click(await screen.findByRole('button', { name: 'Next 100' }))
    await waitFor(() => expect(calls.some((c) => c.path.includes('holds?after=1'))).toBe(true))
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Type' }), 'PREDICTION')
    await waitFor(() => expect(calls.some((c) => c.path.includes('holds?kind=PREDICTION'))).toBe(true))
  })

  it('says so when there are none', async () => {
    await open('/reports/holds', { 'GET /api/admin/analytics/holds': { json: { ok: true, computed_at: AT, unresolved_markets: 0, totals: { count: 0, coins: 0, by_kind: [] }, results: [], next_after: null } } }, 'Active holds')
    expect(await screen.findByText('No active holds.')).toBeInTheDocument()
  })
})

describe('staff and Coin Manager reports', () => {
  it('shows each staff member with their action counts', async () => {
    await open('/reports/staff', {}, 'Staff activity')
    expect(await screen.findByText(/Coin Person \(Coin Manager\): 4 actions/)).toBeInTheDocument()
    expect(screen.getByText('coins.adjustment_requested')).toBeInTheDocument()
    expect(screen.getByText(/From 2027-02-12 to 2027-02-18/)).toBeInTheDocument()
  })

  it('shows the Coin Manager totals and the decisions', async () => {
    await open('/reports/coin-managers', {}, 'Coin Managers')
    const table = await screen.findByRole('table', { name: 'Coin Manager requests' })
    expect(within(table).getByText('2 (540 coins)')).toBeInTheDocument()
    expect(screen.getByRole('table', { name: 'Approvals decided' })).toBeInTheDocument()
  })
})

describe('teams in the funnel and Proctor oversight', () => {
  it('lists paid and unconfirmed teams with their reasons', async () => {
    await open('/reports/funnel', {}, 'Registration funnel')
    const table = await screen.findByRole('table', { name: 'Paid and not confirmed teams of Hack Night' })
    expect(within(table).getByText('TM-AAAAAAAA')).toBeInTheDocument()
    expect(within(table).getByText('Invitations outstanding, Below the minimum size')).toBeInTheDocument()
  })

  it('shows each Proctor with their rates and marks the outlier', async () => {
    await open('/reports/oversight', {}, 'Proctor oversight')
    const table = await screen.findByRole('table', { name: 'Proctors and reviewers' })
    expect(within(table).getByText('Lab Volunteer')).toBeInTheDocument()
    expect(within(table).getByText('96.7%')).toBeInTheDocument()
    expect(within(table).getByText('Look at: flag rate')).toBeInTheDocument()
  })

  it('names the staff member of an outlier indicator', async () => {
    await open('/reports/indicators', {}, 'Fraud indicators')
    const table = await screen.findByRole('table', { name: 'Rows for Proctor approval or flag rate far from their peers' })
    expect(within(table).getByText('Lab Volunteer')).toBeInTheDocument()
  })
})

describe('fraud indicators', () => {
  it('shows each indicator with its threshold, rows, and "not available" where the data does not exist', async () => {
    await open('/reports/indicators', {}, 'Fraud indicators')
    expect(await screen.findByText('TF26-00000009')).toBeInTheDocument()
    expect(await screen.findByText('Not available: its data does not exist yet.')).toBeInTheDocument()
    expect(screen.getByText(/Nothing is blocked, reversed or cancelled automatically/)).toBeInTheDocument()
  })

  it('asks again with the typed threshold for that indicator', async () => {
    const { calls } = await open('/reports/indicators', { 'GET /api/admin/analytics/indicators?kind=refused_redemptions&threshold=5': indicator('refused_redemptions', 'Repeated redemptions refused for an insufficient balance', { threshold: 5 }) }, 'Fraud indicators')
    await userEvent.type(await screen.findByLabelText('Threshold for Repeated redemptions refused for an insufficient balance'), '5')
    await waitFor(() => expect(calls.some((c) => c.path.includes('indicators?kind=refused_redemptions&threshold=5'))).toBe(true))
  })
})
