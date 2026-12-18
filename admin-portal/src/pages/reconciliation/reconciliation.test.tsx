import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Role } from '../../api/types'
import { installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// Slice 4.14b1 (plan B.8; CONVENTIONS 9u): reconciliation, close-out and exports. Fake values only (A-10).

const pickers: Record<string, Handler> = {
  'GET /api/admin/events?page_size=200': { json: { ok: true, count: 1, next: null, previous: null, results: [{ ref: 'EV-AAAAAAAA', title: 'Robo Race' }] } },
  'GET /api/admin/sidequest/activities': { json: { ok: true, results: [] } },
}
const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const SHA = 'a'.repeat(64)
const run = (over: Record<string, unknown> = {}) => ({
  ref: 'RR-AAAAAAAA', flow: 'ACCOMMODATION', scope: 'FULL', state: 'DONE', since: null, until: null,
  counts: { total: 2, by_class: {}, refetch_capped: false }, error_code: null, requested_by: 'Fest Admin',
  requested_at: '2027-02-20T10:00:00+05:30', started_at: null, finished_at: '2027-02-20T10:01:00+05:30', current: true, ...over,
})
const summary = (over: Record<string, unknown> = {}) => ({
  ok: true,
  flows: {
    REGISTRATION: { latest_run: null, last_completed_run: null, unacknowledged: 0 },
    TOPUP: { latest_run: null, last_completed_run: null, unacknowledged: 0 },
    ACCOMMODATION: { latest_run: run(), last_completed_run: 'RR-AAAAAAAA', unacknowledged: 2 },
  },
  orders: {}, shortfalls: { entries: 0, coins: 0, unacknowledged: 0 },
  closeout: { state: 'OPEN', closed_at: null, integrity_ok: true }, ...over,
})
const base = (over: Record<string, Handler> = {}, role: Role = 'ADMIN'): Record<string, Handler> => ({
  'GET /api/auth/me': meAs(role),
  'GET /api/admin/reconciliation/summary': { json: summary() },
  'GET /api/admin/reconciliation/orders': { json: { ok: true, results: [], next: null } },
  'GET /api/admin/reconciliation/shortfalls': { json: { ok: true, results: [], next: null, entries: 0, coins: 0 } },
  'GET /api/admin/reconciliation/vendors': { json: { ok: true, results: [], next: null } },
  ...over,
})
async function open(path: string, routes: Record<string, Handler>, heading: string | RegExp) {
  setCsrfCookie('tok')
  const fetch = installFetch(routes)
  const user = userEvent.setup()
  renderApp(path)
  await screen.findByRole('heading', { level: 1, name: heading })
  return { ...fetch, user }
}

describe('navigation and gating (ED-35)', () => {
  it('offers the three links to the Admin only', async () => {
    await open('/reconciliation', base(), 'Reconciliation')
    const nav = within(screen.getByRole('navigation', { name: 'Main' }))
    for (const name of ['Reconciliation', 'Close-out', 'Exports']) expect(nav.getByRole('link', { name })).toBeInTheDocument()
  })
  const paths = ['/reconciliation', '/closeout', '/exports', '/reconciliation/runs/RR-AAAAAAAA']
  it.each(['COIN_MANAGER', 'EVENT_COORDINATOR', 'VOLUNTEER', 'VENDOR', 'SIDEQUEST_MANAGER'].flatMap((role) => paths.map((path) => [role, path] as [Role, string])))('%s on %s sees "No access" and no request', async (role, path) => {
    const { calls } = await open(path, { 'GET /api/auth/me': meAs(role) }, 'No access')
    expect(calls.filter((c) => c.path.includes('/admin/reconciliation') || c.path.includes('/admin/exports'))).toHaveLength(0)
  })
})

describe('reconciliation overview', () => {
  it('shows the flow cards and starts a full run with CSRF', async () => {
    const { user, calls } = await open('/reconciliation', base({ 'POST /api/admin/reconciliation/runs': { status: 202, json: { ok: true, run: run({ state: 'QUEUED' }) } } }), 'Reconciliation')
    const card = await screen.findByRole('article', { name: 'Accommodation' })
    expect(within(card).getByText(/finished, up to date/)).toBeInTheDocument()
    await user.click(within(card).getByRole('button', { name: 'Run reconciliation' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path === '/api/admin/reconciliation/runs')).toBe(true))
    const post = calls.find((c) => c.method === 'POST')
    expect(post?.body).toEqual({ flow: 'ACCOMMODATION', scope: 'FULL' })
    expect(post?.headers.get('X-CSRFToken')).toBe('tok')
  })
  it('shows a run already active as the server states it', async () => {
    const { user } = await open('/reconciliation', base({ 'POST /api/admin/reconciliation/runs': { status: 409, json: { ok: false, code: 'VALIDATION_FAILED', message: 'A reconciliation run is already queued or running for this flow.', errors: { flow: 'x' }, detail_code: 'RUN_ACTIVE' } } }), 'Reconciliation')
    await user.click(within(await screen.findByRole('article', { name: 'Topups'.replace('ups', '-ups') })).getByRole('button', { name: 'Run reconciliation' }))
    expect(await screen.findByText(/already queued or running/)).toBeInTheDocument()
  })
  it('explains a shortfall with a disposition and a reason', async () => {
    const row = { entry: 'TX-AAAAAAAA', type: 'REVERSAL', participant: 'TF26-00000001', amount: 100, shortfall: 70, reversed_entry: 'TX-BBBBBBBB', created_at: 'x', subject_key: 'SHORTFALL:TX-AAAAAAAA', acknowledgement: null }
    const { user, calls } = await open(
      '/reconciliation',
      base({
        'GET /api/admin/reconciliation/shortfalls': { json: { ok: true, results: [row], next: null, entries: 1, coins: 70 } },
        'POST /api/admin/reconciliation/acknowledgements': { status: 201, json: { ok: true, acknowledgement: { subject_key: row.subject_key, disposition: 'ACCEPTED_LOSS', created_at: 'x', note: 1 } } },
      }),
      'Reconciliation',
    )
    await user.click(await screen.findByRole('button', { name: 'Explain SHORTFALL:TX-AAAAAAAA' }))
    const dialog = await screen.findByRole('dialog')
    await user.selectOptions(within(dialog).getByLabelText('What happened'), 'ACCEPTED_LOSS')
    await user.click(within(dialog).getByRole('button', { name: 'Save explanation' }))
    expect(await within(dialog).findByText('A reason is required.')).toBeInTheDocument()
    await user.type(within(dialog).getByLabelText(/Reason/), 'The participant spent the coins')
    await user.click(within(dialog).getByRole('button', { name: 'Save explanation' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path.endsWith('/acknowledgements'))).toBe(true))
    const post = calls.find((c) => c.path.endsWith('/acknowledgements'))
    expect(post?.body).toEqual({ subject_key: 'SHORTFALL:TX-AAAAAAAA', disposition: 'ACCEPTED_LOSS', reason: 'The participant spent the coins' })
    expect(post?.headers.get('Idempotency-Key')).toMatch(/^[0-9a-f]{32}$/)
  })
})

describe('vendor divergences (4.14b2)', () => {
  it('pages past the first 100 rows so every one can be explained', async () => {
    const row = (ref: string) => ({ subject_key: `VENDOR:UNATTRIBUTED:${ref}`, class: 'UNATTRIBUTED_DEBIT', stall: null, item: null, entry: ref, flags: ['UNATTRIBUTED_DEBIT'], coins_net: null, expected_coins: null, difference_coins: null, units_dispensed: null, acknowledgement: null })
    const second = 'GET /api/admin/reconciliation/vendors?after=VENDOR%3AUNATTRIBUTED%3ATX-FIRST'
    const { user, calls } = await open('/reconciliation', base({ 'GET /api/admin/reconciliation/vendors': { json: { ok: true, results: [row('TX-FIRST')], next: 'VENDOR:UNATTRIBUTED:TX-FIRST' } }, [second]: { json: { ok: true, results: [row('TX-SECOND')], next: null } } }), 'Reconciliation')
    await user.click(await screen.findByRole('button', { name: 'Next vendor rows' }))
    expect(await screen.findByRole('button', { name: 'Explain VENDOR:UNATTRIBUTED:TX-SECOND' })).toBeInTheDocument()
    expect(calls.filter((c) => c.path.includes('/vendors')).length).toBe(2)
    expect(screen.getByRole('button', { name: 'First vendor rows' })).toBeInTheDocument()
  })

  it('explains a divergent row by its fingerprinted key', async () => {
    const key = 'VENDOR:VN-AAAAAAAA:IT-AAAAAAAA:0123456789ab'
    const row = { subject_key: key, class: 'STOCK_WITHOUT_COINS', stall: 'VN-AAAAAAAA', item: 'IT-AAAAAAAA', entry: null, flags: ['STOCK_WITHOUT_COINS'], coins_net: 0, expected_coins: 70, difference_coins: -70, units_dispensed: 1, acknowledgement: null }
    const { user, calls } = await open(
      '/reconciliation',
      base({
        'GET /api/admin/reconciliation/vendors': { json: { ok: true, results: [row], next: null } },
        'POST /api/admin/reconciliation/acknowledgements': { status: 201, json: { ok: true, acknowledgement: { subject_key: key, disposition: 'EXPLAINED', created_at: 'x', note: 1 } } },
      }),
      'Reconciliation',
    )
    await user.click(await screen.findByRole('button', { name: `Explain ${key}` }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText(/Reason/), 'Counted at the stall')
    await user.click(within(dialog).getByRole('button', { name: 'Save explanation' }))
    await waitFor(() => expect(calls.some((c) => c.path.endsWith('/acknowledgements'))).toBe(true))
    expect(calls.find((c) => c.path.endsWith('/acknowledgements'))?.body).toEqual({ subject_key: key, disposition: 'EXPLAINED', reason: 'Counted at the stall' })
  })
})

describe('run detail and applying a missed payment', () => {
  it('applies a missed payment with a reason', async () => {
    const item = { class: 'GATEWAY_ONLY', subject_key: 'PAYMENT:GATEWAY_ONLY:PY-AAAAAAAA', payment: 'PY-AAAAAAAA', gateway_order_id: 'order_1', gateway_payment_id: 'pay_1', system_amount_paise: 50000, gateway_amount_paise: 50000, acknowledgement: null }
    const { user, calls } = await open(
      '/reconciliation/runs/RR-AAAAAAAA',
      base({
        'GET /api/admin/reconciliation/runs/RR-AAAAAAAA?page=1': { json: { ok: true, count: 1, next: null, previous: null, results: [item], run: run() } },
        'POST /api/admin/reconciliation/payments/PY-AAAAAAAA/apply': { json: { ok: true, payment: 'PY-AAAAAAAA', outcome: 'APPLIED' } },
      }),
      'Reconciliation run RR-AAAAAAAA',
    )
    await user.click(await screen.findByRole('button', { name: 'Apply PY-AAAAAAAA' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(/normal confirmation/)).toBeInTheDocument()
    await user.type(within(dialog).getByLabelText(/Reason/), 'The webhook was missed')
    await user.click(within(dialog).getByRole('button', { name: 'Apply payment' }))
    await waitFor(() => expect(calls.some((c) => c.path.endsWith('/apply'))).toBe(true))
    expect(calls.find((c) => c.path.endsWith('/apply'))?.body).toEqual({ reason: 'The webhook was missed' })
  })
})

const check = (id: string, status: string, note = '') => ({ id, title: `Check ${id}`, status, code: '', note, counts: {}, refs: [], detail: {}, acknowledgeable: false, sub_slice: 'b1' })
const closeoutState = (over: Record<string, unknown> = {}) => ({ ok: true, state: 'OPEN', closed_at: null, integrity_ok: true, events: [], drift: [], required_checks: [], ...over })

describe('close-out', () => {
  it('shows a not-built check plainly and offers no close', async () => {
    const { user } = await open(
      '/closeout',
      base({
        'GET /api/admin/reconciliation/closeout': { json: closeoutState() },
        'POST /api/admin/reconciliation/closeout/preview': { json: { ok: true, report: { computed_at: 'x', counts: {} }, report_sha256: SHA, checks: [check('P-3', 'PASS'), check('E-1', 'NOT_BUILT', 'Not built yet: 4.6f (event settlement).')], can_close: false } },
      }),
      'Close-out',
    )
    await user.click(await screen.findByRole('button', { name: 'Run dry run' }))
    const table = await screen.findByRole('table', { name: 'Required checks' })
    expect(within(table).getAllByText('Not built yet').length).toBeGreaterThan(0)
    expect(within(table).getByText('Not built yet: 4.6f (event settlement).')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Close reconciliation' })).not.toBeInTheDocument()
    expect(screen.getByText(/A check that is not built yet blocks it/)).toBeInTheDocument()
  })
  it('closes with the typed phrase, a reason and the digest', async () => {
    const { user, calls } = await open(
      '/closeout',
      base({
        'GET /api/admin/reconciliation/closeout': { json: closeoutState() },
        'POST /api/admin/reconciliation/closeout/preview': { json: { ok: true, report: { computed_at: 'x', counts: {} }, report_sha256: SHA, checks: [check('P-3', 'PASS')], can_close: true } },
        'POST /api/admin/reconciliation/closeout/close': { status: 201, json: { ok: true, event: { seq: 1, kind: 'CLOSED', actor: 'Fest Admin', reason: 'r', report_sha256: SHA, created_at: null } } },
      }),
      'Close-out',
    )
    await user.click(await screen.findByRole('button', { name: 'Run dry run' }))
    await user.click(await screen.findByRole('button', { name: 'Close reconciliation' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(/cannot be reopened/)).toBeInTheDocument()
    await user.type(within(dialog).getByLabelText(/Type CLOSE RECONCILIATION/), 'CLOSE RECONCILIATION')
    await user.type(within(dialog).getByLabelText(/Reason/), 'Festival over and every check passes')
    await user.click(within(dialog).getByRole('button', { name: 'Close reconciliation' }))
    await waitFor(() => expect(calls.some((c) => c.path.endsWith('/closeout/close'))).toBe(true))
    const post = calls.find((c) => c.path.endsWith('/closeout/close'))
    expect(post?.body).toEqual({ reason: 'Festival over and every check passes', confirm: 'CLOSE RECONCILIATION', report_sha256: SHA })
    expect(post?.headers.get('Idempotency-Key')).toMatch(/^[0-9a-f]{32}$/)
  })
  it('shows the closed state, the drift and the refusal after a purge', async () => {
    const { user } = await open(
      '/closeout',
      base({
        'GET /api/admin/reconciliation/closeout': {
          json: closeoutState({ state: 'CLOSED', closed_at: '2027-03-01T10:00:00+05:30', drift: [{ kind: 'PAYMENTS_CHANGED', id: 'payments', count: 2, acknowledged: false }], events: [{ seq: 1, kind: 'CLOSED', actor: 'Fest Admin', reason: 'Done', report_sha256: SHA, created_at: '2027-03-01T10:00:00+05:30' }] }),
        },
        'POST /api/admin/reconciliation/closeout/reopen': { status: 409, json: { ok: false, code: 'VALIDATION_FAILED', message: 'Personal data has already been purged, so reconciliation cannot be reopened.', errors: { state: 'Personal data has already been purged, so reconciliation cannot be reopened.' }, detail_code: 'PURGE_STARTED' } },
      }),
      'Close-out',
    )
    expect(await screen.findByText('Changed since reconciliation was closed: 1')).toBeInTheDocument()
    expect(screen.getByText('2 payments changed.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Reopen reconciliation' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText(/Type REOPEN RECONCILIATION/), 'REOPEN RECONCILIATION')
    await user.type(within(dialog).getByLabelText(/Reason/), 'A wrong note must be replaced')
    await user.click(within(dialog).getByRole('button', { name: 'Reopen reconciliation' }))
    expect(await within(dialog).findByText(/cannot be reopened/)).toBeInTheDocument()
  })
})

describe('the close-out report (4.14b2)', () => {
  it('shows the stored report from the audited export', async () => {
    const csv = '\uFEFF"Section","Item","Field","Value"\r\n"check","V-1","status","PASS"\r\n"report","","note","a ""quoted"", value"\r\n'
    const { user, calls } = await open(
      '/closeout',
      base({
        'GET /api/admin/reconciliation/closeout': { json: closeoutState({ events: [{ seq: 1, kind: 'CLOSED', actor: 'Fest Admin', reason: 'Done', report_sha256: SHA, created_at: null }] }) },
        'GET /api/admin/exports/closeout_report?seq=1': { text: csv, headers: { 'Content-Type': 'text/csv' } },
      }),
      'Close-out',
    )
    await user.click(await screen.findByRole('button', { name: 'Print view of report 1' }))
    const table = await screen.findByRole('table', { name: 'Close-out report 1' }, { timeout: 8000 })
    expect(within(table).getByText('V-1')).toBeInTheDocument()
    expect(within(table).getByText('a "quoted", value')).toBeInTheDocument()
    expect(calls.some((c) => c.path.startsWith('/api/admin/exports/closeout_report'))).toBe(true)
  })
})

describe('exports', () => {
  it('needs the handling-rule tick, then downloads and audits through the route', async () => {
    const { user, calls } = await open('/exports', { ...pickers, 'GET /api/auth/me': meAs('ADMIN'), 'GET /api/admin/exports/participants': { text: 'a,b', headers: { 'Content-Type': 'text/csv' } } }, 'Exports')
    for (const name of ['Registrations', 'Participants', 'Payments of one flow', 'Coin ledger', 'Prediction markets', 'Attendance of one event', 'SideQuest attempts', 'Challenge assignments']) expect(screen.getByRole('region', { name })).toBeInTheDocument()
    const button = screen.getByRole('button', { name: 'Download Participants' })
    expect(button).toBeDisabled()
    await user.click(screen.getByRole('checkbox', { name: /handling rule/ }))
    expect(button).toBeEnabled()
    URL.createObjectURL = () => 'blob:x'
    URL.revokeObjectURL = () => undefined
    await user.click(button)
    await waitFor(() => expect(calls.some((c) => c.path === '/api/admin/exports/participants')).toBe(true))
  })
  it('asks for the event before the attendance export', async () => {
    const { user, calls } = await open(
      '/exports',
      {
        ...pickers,
        'GET /api/auth/me': meAs('ADMIN'),
        'GET /api/admin/exports/attendance?event=EV-AAAAAAAA': { text: 'a,b', headers: { 'Content-Type': 'text/csv' } },
      },
      'Exports',
    )
    await user.click(screen.getByRole('checkbox', { name: /handling rule/ }))
    const button = screen.getByRole('button', { name: 'Download Attendance of one event' })
    expect(button).toBeDisabled()
    await screen.findByRole('option', { name: 'Robo Race' })
    await user.selectOptions(screen.getByLabelText('Event'), 'EV-AAAAAAAA')
    URL.createObjectURL = () => 'blob:x'
    URL.revokeObjectURL = () => undefined
    await user.click(button)
    await waitFor(() => expect(calls.some((c) => c.path.startsWith('/api/admin/exports/attendance'))).toBe(true))
  })
})
