import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Market, MarketOutcome } from '../../api/predictions'
import type { Role } from '../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler, RecordedCall } from '../../test/fetchMock'
import { fakeAccount, fakeEvent } from '../../test/fixtures'
import { renderApp } from '../../test/render'
import { POLL_MS } from './MarketDetail'

// Slice 4.10 (plan section 12 as adopted; CONVENTIONS 9j): the Admin's prediction markets. Fake names only (A-10).

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const REF = 'PM-ABCD2345'
const PATH = `/api/admin/predictions/markets/${REF}`
const LIST = '/api/admin/predictions/markets'
const EVENTS = '/api/admin/events?page=1&page_size=100'
const STALE = { revision: 'The market changed while you were editing it. Reload it and try again.' }
const page = (results: unknown[]) => ({ ok: true, count: results.length, next: null, previous: null, results })

const outcome = (n: number, label: string, over: Partial<MarketOutcome> = {}): MarketOutcome => ({
  outcome: n, label, bonus_rate: n === 1 ? '1.50' : '2.00', stakes: 0, participants: 0, total_staked: 0, if_wins: { winners: 0, bonus_total: 0 }, ...over,
})
const market = (over: Partial<Market> = {}): Market => ({
  id: REF,
  event: { id: 12, ref: 'EV-7K3M9Q2D', title: 'Code Relay', state: 'LIVE' },
  question: 'Who wins the relay?',
  description: 'A fake market',
  outcomes: [outcome(1, 'Team Red'), outcome(2, 'Team Blue')],
  min_stake: 10, max_stake: 500,
  opens_at: '2027-02-18T10:00:00+05:30', closes_at: '2027-02-18T18:00:00+05:30',
  multiple_outcomes: false, exclude_registered: true, show_totals: false,
  state: 'DRAFT', basis_version: 1, revision: 4, has_stakes: false, progress: { stakes: 0, active: 0 }, resolution: null,
  created_at: '2027-02-10T09:00:00+05:30', opened_at: null, closed_at: null, completed_at: null,
  ...over,
})
const row = (m: Market) => ({ id: m.id, event: m.event, question: m.question, state: m.state, opens_at: m.opens_at, closes_at: m.closes_at, revision: m.revision, progress: m.progress, resolution: m.resolution?.kind ?? null })
const write = (m: Market, status = 200, extra: Record<string, unknown> = {}) => ({ status, json: { ok: true, market: m, replayed: false, ...extra } })
const gate = () => {
  let release: () => void = () => undefined
  const delay = new Promise<void>((r) => { release = r })
  return { delay, release: () => act(async () => { release(); await delay; await new Promise((r) => setTimeout(r, 50)) }) }
}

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
const detail = (m: Market, over: Record<string, Handler> = {}) => openAt(`/predictions/${REF}`, base({ [`GET ${PATH}`]: { json: { ok: true, market: m } }, ...over }), `Market ${REF}`)
const sent = (calls: RecordedCall[], method: string, path: string) => calls.filter((c) => c.method === method && c.path === path)

afterEach(() => vi.useRealTimers())

describe('navigation and role gating (AT-PRD-13)', () => {
  it('shows the Predictions link to the Admin, and the list loads', async () => {
    await openAt('/predictions', base({ [`GET ${LIST}?page=1&page_size=25`]: { json: page([row(market())]) } }), 'Predictions')
    expect(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Predictions' })).toBeInTheDocument()
    expect(await screen.findByRole('table', { name: 'Prediction markets' })).toBeInTheDocument()
  })

  it.each(['COIN_MANAGER', 'EVENT_COORDINATOR', 'VOLUNTEER', 'VENDOR', 'SIDEQUEST_MANAGER'] as Role[])('%s has no link and sees "No access" with no request', async (role) => {
    for (const path of ['/predictions', '/predictions/new', `/predictions/${REF}`, `/predictions/${REF}/edit`]) {
      setCsrfCookie('tok')
      const { calls } = installFetch({ 'GET /api/auth/me': meAs(role) })
      const view = renderApp(path)
      expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
      expect(screen.queryByRole('link', { name: 'Predictions' })).toBeNull()
      expect(calls.some((c) => c.path.includes('predictions'))).toBe(false)
      view.unmount()
    }
  })
})

describe('market list', () => {
  const m2 = market({ id: 'PM-EFGH6789', state: 'CLOSED', question: 'Second?', progress: { stakes: 7, active: 3 }, resolution: { kind: 'OUTCOME', winning_outcome: 1, reason: '', by: 'A', at: null } })

  it('shows each market with its state, event, window and progress', async () => {
    await openAt('/predictions', base({ [`GET ${LIST}?page=1&page_size=25`]: { json: page([row(market()), row(m2)]) } }), 'Predictions')
    const table = await screen.findByRole('table', { name: 'Prediction markets' })
    expect(within(table).getByRole('link', { name: `Open market ${REF}` })).toHaveAttribute('href', `/predictions/${REF}`)
    expect(within(table).getByText('7 placed, 3 active')).toBeInTheDocument()
    expect(within(table).getByText('Closed')).toBeInTheDocument()
    expect(within(table).getByText('Settled to an outcome')).toBeInTheDocument()
  })

  it('sends the state, event and unresolved filters once each', async () => {
    const final = `${LIST}?state=OPEN&event=12&unresolved=true&page=1&page_size=25`
    const { user, calls } = await openAt('/predictions', base({
      [`GET ${LIST}?page=1&page_size=25`]: { json: page([]) },
      [`GET ${LIST}?state=OPEN&page=1&page_size=25`]: { json: page([]) },
      [`GET ${LIST}?state=OPEN&event=12&page=1&page_size=25`]: { json: page([]) },
      [`GET ${final}`]: { json: page([row(market({ state: 'OPEN' }))]) },
    }), 'Predictions')
    expect(await screen.findByText('No markets to show.')).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('State'), 'OPEN')
    await waitFor(() => expect(within(screen.getByLabelText('Event')).getByRole('option', { name: /Code Relay/ })).toBeInTheDocument())
    await user.selectOptions(screen.getByLabelText('Event'), '12')
    await user.click(screen.getByLabelText('Unresolved only'))
    await screen.findByRole('table', { name: 'Prediction markets' })
    expect(calls.some((c) => c.path === final)).toBe(true)
  })

  it('shows a load failure with a retry', async () => {
    await openAt('/predictions', base({ [`GET ${LIST}?page=1&page_size=25`]: { status: 500, json: envelope('SERVER_ERROR', 'boom') } }), 'Predictions')
    expect(await screen.findByRole('alert')).toHaveTextContent('The server had a problem. Try again shortly.')
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })
})

describe('create a draft market', () => {
  async function fill(user: ReturnType<typeof userEvent.setup>) {
    await waitFor(() => expect(within(screen.getByLabelText('Event')).getByRole('option', { name: /Code Relay/ })).toBeInTheDocument())
    await user.selectOptions(screen.getByLabelText('Event'), '12')
    await user.type(screen.getByLabelText('Question'), 'Who wins?')
    await user.type(screen.getByLabelText('Minimum stake (coins)'), '10')
    await user.type(screen.getByLabelText('Maximum stake per participant (coins)'), '500')
    await user.type(screen.getByLabelText('Opens at'), '2027-02-18T10:00')
    await user.type(screen.getByLabelText('Closes at'), '2027-02-18T18:00')
    await user.type(screen.getByLabelText('Outcome 1 label'), 'Red')
    await user.type(screen.getByLabelText('Outcome 1 bonus rate'), '1.50')
    await user.type(screen.getByLabelText('Outcome 2 label'), 'Blue')
    await user.type(screen.getByLabelText('Outcome 2 bonus rate'), '2.00')
  }

  it('posts every field with rate strings and IST instants, then opens the new market', async () => {
    const created = market()
    const { user, calls } = await openAt('/predictions/new', base({ [`POST ${LIST}`]: write(created, 201), [`GET ${PATH}`]: { json: { ok: true, market: created } } }), 'Create a market')
    await fill(user)
    await user.click(screen.getByLabelText('Show totals to participants'))
    await user.click(screen.getByRole('button', { name: 'Create draft market' }))
    await screen.findByRole('heading', { level: 1, name: `Market ${REF}` })
    const [post] = sent(calls, 'POST', LIST)
    expect(post?.headers.get('X-CSRFToken')).toBe('tok')
    expect(post?.body).toEqual({
      event_id: 12, question: 'Who wins?', description: '', min_stake: 10, max_stake: 500,
      opens_at: '2027-02-18T10:00:00+05:30', closes_at: '2027-02-18T18:00:00+05:30',
      multiple_outcomes: false, exclude_registered: true, show_totals: true,
      outcomes: [{ label: 'Red', bonus_rate: '1.50' }, { label: 'Blue', bonus_rate: '2.00' }],
    })
  })

  it('keeps 2 to 20 outcome rows and shows the largest possible bonus', async () => {
    const { user } = await openAt('/predictions/new', base(), 'Create a market')
    expect(screen.queryByRole('button', { name: /Remove outcome/ })).toBeNull()
    await user.type(screen.getByLabelText('Maximum stake per participant (coins)'), '500')
    await user.type(screen.getByLabelText('Outcome 1 bonus rate'), '1.50')
    expect(screen.getByText(/Bonus: 1.50 × stake\. Largest possible bonus for one participant: 750 coins\./)).toBeInTheDocument()
    for (let i = 0; i < 18; i++) await user.click(screen.getByRole('button', { name: 'Add an outcome' }))
    expect(screen.getByLabelText('Outcome 20 label')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Add an outcome' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Remove outcome 20' }))
    expect(screen.queryByLabelText('Outcome 20 label')).toBeNull()
  })

  it('maps server errors, including an indexed outcome path, onto their inputs', async () => {
    const errors = { question: 'Required.', 'outcomes[1].bonus_rate': 'Must be from 0.01 to 100.00.', max_stake: 'Must be at least the minimum stake.' }
    const { user } = await openAt('/predictions/new', base({ [`POST ${LIST}`]: { status: 400, json: envelope('VALIDATION_FAILED', 'The request is invalid.', errors) } }), 'Create a market')
    await user.click(screen.getByRole('button', { name: 'Create draft market' }))
    const rate = await screen.findByLabelText('Outcome 2 bonus rate')
    await waitFor(() => expect(rate).toHaveAttribute('aria-invalid', 'true'))
    expect(rate).toHaveAccessibleDescription(/Must be from 0.01 to 100.00./)
    expect(screen.getByLabelText('Question')).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByLabelText('Maximum stake per participant (coins)')).toHaveAccessibleDescription(/Must be at least the minimum stake./)
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('shows an error that belongs to no input as a form message', async () => {
    const { user } = await openAt('/predictions/new', base({ [`POST ${LIST}`]: { status: 400, json: envelope('VALIDATION_FAILED', 'The request is invalid.', { body: 'Send a JSON object.' }) } }), 'Create a market')
    await user.click(screen.getByRole('button', { name: 'Create draft market' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Send a JSON object.')
  })

  it('never double-submits', async () => {
    const { delay, release } = gate()
    const created = market()
    const { user, calls } = await openAt('/predictions/new', base({ [`POST ${LIST}`]: { ...write(created, 201), delay }, [`GET ${PATH}`]: { json: { ok: true, market: created } } }), 'Create a market')
    await user.dblClick(screen.getByRole('button', { name: 'Create draft market' }))
    expect(sent(calls, 'POST', LIST)).toHaveLength(1)
    await release()
    await screen.findByRole('heading', { level: 1, name: `Market ${REF}` })
  })

  it('shows the Retry-After countdown on a 429', async () => {
    const { user } = await openAt('/predictions/new', base({ [`POST ${LIST}`]: { status: 429, headers: { 'Retry-After': '30' }, json: envelope('RATE_LIMITED', 'Slow down.') } }), 'Create a market')
    await user.click(screen.getByRole('button', { name: 'Create draft market' }))
    expect(await screen.findByText(/You can try again in 30 seconds/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Create draft market' })).toBeDisabled()
  })
})

describe('edit a market', () => {
  it('a DRAFT edit sends only the changed fields and the revision; a reason is optional', async () => {
    const { user, calls } = await openAt(`/predictions/${REF}/edit`, base({ [`GET ${PATH}`]: { json: { ok: true, market: market() } }, [`PATCH ${PATH}`]: write(market({ question: 'New?', revision: 5 })) }), `Edit market ${REF}`)
    expect(screen.getByLabelText('Opens at')).toHaveValue('2027-02-18T10:00')
    const q = screen.getByLabelText('Question')
    await user.clear(q)
    await user.type(q, 'New?')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    await screen.findByRole('heading', { level: 1, name: `Market ${REF}` })
    expect(sent(calls, 'PATCH', PATH)[0]?.body).toEqual({ revision: 4, question: 'New?' })
  })

  it('an OPEN market edits only the closing time and rates, and needs a reason', async () => {
    const o = market({ state: 'OPEN', opened_at: '2027-02-18T09:00:00+05:30' })
    const { user, calls } = await openAt(`/predictions/${REF}/edit`, base({ [`GET ${PATH}`]: { json: { ok: true, market: o } }, [`PATCH ${PATH}`]: write(o) }), `Edit market ${REF}`)
    expect(screen.getByLabelText('Question')).toHaveAttribute('readonly')
    expect(screen.getByLabelText('Outcome 1 label')).toHaveAttribute('readonly')
    expect(screen.getByLabelText('Outcome 1 bonus rate')).not.toHaveAttribute('readonly')
    expect(screen.queryByRole('button', { name: 'Add an outcome' })).toBeNull()
    const rate = screen.getByLabelText('Outcome 2 bonus rate')
    await user.clear(rate)
    await user.type(rate, '3.00')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByText('A reason is required.')).toBeInTheDocument()
    expect(sent(calls, 'PATCH', PATH)).toHaveLength(0)
    await user.type(screen.getByLabelText('Reason'), 'fix rate')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    await screen.findByRole('heading', { level: 1, name: `Market ${REF}` })
    expect(sent(calls, 'PATCH', PATH)[0]?.body).toEqual({ revision: 4, outcomes: [{ outcome: 1, bonus_rate: '1.50' }, { outcome: 2, bonus_rate: '3.00' }], reason: 'fix rate' })
  })

  it('shows a frozen-field 409 from the server on its field', async () => {
    const { user } = await openAt(`/predictions/${REF}/edit`, base({ [`GET ${PATH}`]: { json: { ok: true, market: market() } }, [`PATCH ${PATH}`]: { status: 409, json: envelope('VALIDATION_FAILED', 'This cannot be changed once the market is open.', { question: 'This cannot be changed once the market is open.' }) } }), `Edit market ${REF}`)
    await user.type(screen.getByLabelText('Question'), '?')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(screen.getByLabelText('Question')).toHaveAccessibleDescription(/cannot be changed once the market is open/))
  })

  it('locks the rates once a stake exists', async () => {
    await openAt(`/predictions/${REF}/edit`, base({ [`GET ${PATH}`]: { json: { ok: true, market: market({ state: 'OPEN', has_stakes: true }) } } }), `Edit market ${REF}`)
    expect(screen.getByLabelText('Outcome 1 bonus rate')).toHaveAttribute('readonly')
    expect(screen.getByText('Stakes have been placed, so the rates can no longer change.')).toBeInTheDocument()
  })

  it('a stale revision (409) says so, and the latest version can be loaded', async () => {
    let gets = 0
    const get: Handler = () => ({ json: { ok: true, market: gets++ === 0 ? market() : market({ revision: 5, question: 'Changed elsewhere?' }) } })
    const { user } = await openAt(`/predictions/${REF}/edit`, base({ [`GET ${PATH}`]: get, [`PATCH ${PATH}`]: { status: 409, json: envelope('VALIDATION_FAILED', 'stale', STALE) } }), `Edit market ${REF}`)
    await user.type(screen.getByLabelText('Description (optional)'), ' more')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByText(/The market changed while you were working on it/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Show the latest version' }))
    await waitFor(() => expect(screen.getByLabelText('Question')).toHaveValue('Changed elsewhere?'))
    expect(screen.queryByText(/The market changed while you were working/)).toBeNull()
  })

  it('refuses to edit a closed market', async () => {
    await openAt(`/predictions/${REF}/edit`, base({ [`GET ${PATH}`]: { json: { ok: true, market: market({ state: 'CLOSED' }) } } }), `Edit market ${REF}`)
    expect(screen.getByText('A closed market can no longer be edited.')).toBeInTheDocument()
  })
})

describe('detail view', () => {
  it('shows outcomes with the server totals and the state history', async () => {
    const m = market({
      state: 'CLOSED', opened_at: '2027-02-18T09:00:00+05:30', closed_at: '2027-02-18T18:00:00+05:30',
      outcomes: [outcome(1, 'Team Red', { stakes: 3, participants: 2, total_staked: 250, if_wins: { winners: 2, bonus_total: 375 } }), outcome(2, 'Team Blue')],
    })
    await detail(m)
    const table = screen.getByRole('table', { name: 'Outcomes and stake totals' })
    expect(within(table).getByText('250 coins')).toBeInTheDocument()
    expect(within(table).getByText('2 winners, bonus total 375 coins')).toBeInTheDocument()
    expect(within(table).getByText('1.50 × stake')).toBeInTheDocument()
    const history = within(screen.getByRole('region', { name: 'State history' })).getByRole('list')
    expect(history).toHaveTextContent('Created as a draft')
    expect(history).toHaveTextContent('Opened')
    expect(history).toHaveTextContent('Closed')
  })

  it.each([
    ['DRAFT', ['Edit market', 'Open market']],
    ['OPEN', ['Edit closing time or rates', 'Close market', 'Void market']],
    ['CLOSED', ['Settle market', 'Void market']],
  ] as const)('a %s market offers its actions', async (state, names) => {
    await detail(market({ state, event: { id: 12, ref: 'EV-7K3M9Q2D', title: 'Code Relay', state: 'ADMIN_FINALIZED' } }))
    const actions = screen.getByRole('region', { name: 'Actions' })
    for (const name of names) expect(within(actions).getByRole(name.startsWith('Edit') ? 'link' : 'button', { name })).toBeInTheDocument()
  })

  it('a settled market has no actions', async () => {
    await detail(market({ state: 'SETTLED', resolution: { kind: 'OUTCOME', winning_outcome: 2, reason: 'ok', by: 'Fake Admin', at: '2027-02-19T10:00:00+05:30' }, completed_at: '2027-02-19T10:00:05+05:30', progress: { stakes: 4, active: 0 } }))
    expect(screen.getByText('No actions are available for this market.')).toBeInTheDocument()
    expect(screen.getByText(/Settled to Team Blue by Fake Admin/)).toBeInTheDocument()
    expect(screen.getByText('All 4 stakes are resolved.')).toBeInTheDocument()
  })

  it('an unknown reference is "not found" and makes no market request', async () => {
    setCsrfCookie('tok')
    const { calls } = installFetch(base())
    renderApp('/predictions/not-a-market')
    expect(await screen.findByRole('heading', { name: 'Market not found' })).toBeInTheDocument()
    expect(calls.some((c) => c.path.includes('predictions/markets'))).toBe(false)
  })
})

describe('open', () => {
  it('confirms, then posts the revision', async () => {
    const d = market()
    const o = market({ state: 'OPEN', revision: 5 })
    let opened = false
    const { user, calls } = await detail(d, { [`GET ${PATH}`]: () => ({ json: { ok: true, market: opened ? o : d } }), [`POST ${PATH}/open`]: () => { opened = true; return write(o) } })
    await user.click(screen.getByRole('button', { name: 'Open market' }))
    const dialog = await screen.findByRole('dialog', { name: `Open market ${REF}` })
    await user.click(within(dialog).getByRole('button', { name: 'Open market' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Close market' })).toBeInTheDocument())
    expect(sent(calls, 'POST', `${PATH}/open`)[0]?.body).toEqual({ revision: 4 })
  })

  it('shows the server error inside the dialog and keeps it open', async () => {
    const message = 'The event is not in a state a market can open for.'
    const { user } = await detail(market(), { [`POST ${PATH}/open`]: { status: 409, json: envelope('VALIDATION_FAILED', message, { event: message }) } })
    await user.click(screen.getByRole('button', { name: 'Open market' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Open market' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(message)
  })

  it('does not double-submit', async () => {
    const { delay, release } = gate()
    const { user, calls } = await detail(market(), { [`POST ${PATH}/open`]: { ...write(market({ state: 'OPEN', revision: 5 })), delay } })
    await user.click(screen.getByRole('button', { name: 'Open market' }))
    const dialog = await screen.findByRole('dialog')
    await user.dblClick(within(dialog).getByRole('button', { name: 'Open market' }))
    expect(sent(calls, 'POST', `${PATH}/open`)).toHaveLength(1)
    await release()
  })

  it('a stale revision refetches the market and says so', async () => {
    let gets = 0
    const { user } = await detail(market(), {
      [`GET ${PATH}`]: () => ({ json: { ok: true, market: ++gets === 1 ? market() : market({ revision: 6, question: 'Renamed elsewhere?' }) } }),
      [`POST ${PATH}/open`]: { status: 409, json: envelope('VALIDATION_FAILED', 'stale', STALE) },
    })
    await user.click(screen.getByRole('button', { name: 'Open market' }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Open market' }))
    expect(await screen.findByText(/The market changed while you were working on it/)).toBeInTheDocument()
    expect(await screen.findByRole('heading', { level: 2, name: 'Renamed elsewhere?' })).toBeInTheDocument()
  })
})

describe('close and void reason dialogs', () => {
  const opened = market({ state: 'OPEN', revision: 6 })

  it('close requires a reason before any request, then posts it with the revision', async () => {
    const { user, calls } = await detail(opened, { [`POST ${PATH}/close`]: write(market({ state: 'CLOSED', revision: 7 })) })
    await user.click(screen.getByRole('button', { name: 'Close market' }))
    const dialog = await screen.findByRole('dialog', { name: `Close market ${REF}` })
    await user.click(within(dialog).getByRole('button', { name: 'Close market' }))
    expect(await within(dialog).findByText('A reason is required.')).toBeInTheDocument()
    expect(sent(calls, 'POST', `${PATH}/close`)).toHaveLength(0)
    await user.type(within(dialog).getByLabelText('Reason'), 'event cancelled')
    await user.click(within(dialog).getByRole('button', { name: 'Close market' }))
    await waitFor(() => expect(sent(calls, 'POST', `${PATH}/close`)).toHaveLength(1))
    expect(sent(calls, 'POST', `${PATH}/close`)[0]?.body).toEqual({ revision: 6, reason: 'event cancelled' })
  })

  it('shows the server reason error on the field', async () => {
    const { user } = await detail(opened, { [`POST ${PATH}/close`]: { status: 400, json: envelope('VALIDATION_FAILED', 'bad', { reason: 'A reason is required to close a market early.' }) } })
    await user.click(screen.getByRole('button', { name: 'Close market' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Reason'), 'x')
    await user.click(within(dialog).getByRole('button', { name: 'Close market' }))
    expect(await within(dialog).findByText('A reason is required to close a market early.')).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Reason')).toHaveAttribute('aria-invalid', 'true')
  })

  it('void of a CLOSED market needs a reason, then posts it with the revision', async () => {
    const voided = market({ state: 'CLOSED', revision: 8, resolution: { kind: 'VOID', winning_outcome: null, reason: 'r', by: 'A', at: null }, progress: { stakes: 2, active: 2 } })
    const { user, calls } = await detail(market({ state: 'CLOSED', revision: 7 }), { [`POST ${PATH}/void`]: write(voided, 202, { progress: { stakes: 2, active: 2 } }) })
    await user.click(screen.getByRole('button', { name: 'Void market' }))
    const dialog = await screen.findByRole('dialog', { name: `Void market ${REF}` })
    await user.click(within(dialog).getByRole('button', { name: 'Void market' }))
    expect(await within(dialog).findByText('A reason is required.')).toBeInTheDocument()
    await user.type(within(dialog).getByLabelText('Reason'), 'wrong question')
    await user.click(within(dialog).getByRole('button', { name: 'Void market' }))
    await waitFor(() => expect(sent(calls, 'POST', `${PATH}/void`)).toHaveLength(1))
    expect(sent(calls, 'POST', `${PATH}/void`)[0]?.body).toEqual({ revision: 7, reason: 'wrong question' })
  })

  it('void of an OPEN market closes it first and then voids with the new revision', async () => {
    const { user, calls } = await detail(opened, {
      [`POST ${PATH}/close`]: write(market({ state: 'CLOSED', revision: 7 })),
      [`POST ${PATH}/void`]: write(market({ state: 'VOIDED', revision: 8 })),
    })
    await user.click(screen.getByRole('button', { name: 'Void market' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(/closed first/)).toBeInTheDocument()
    await user.type(within(dialog).getByLabelText('Reason'), 'cancelled')
    await user.click(within(dialog).getByRole('button', { name: 'Void market' }))
    await waitFor(() => expect(sent(calls, 'POST', `${PATH}/void`)).toHaveLength(1))
    expect(sent(calls, 'POST', `${PATH}/close`)[0]?.body).toEqual({ revision: 6, reason: 'cancelled' })
    expect(sent(calls, 'POST', `${PATH}/void`)[0]?.body).toEqual({ revision: 7, reason: 'cancelled' })
  })

  it('does not double-submit a void', async () => {
    const { delay, release } = gate()
    const { user, calls } = await detail(market({ state: 'CLOSED', revision: 7 }), { [`POST ${PATH}/void`]: { ...write(market({ state: 'VOIDED' })), delay } })
    await user.click(screen.getByRole('button', { name: 'Void market' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Reason'), 'x')
    await user.dblClick(within(dialog).getByRole('button', { name: 'Void market' }))
    expect(sent(calls, 'POST', `${PATH}/void`)).toHaveLength(1)
    await release()
  })

  it('a stale close refetches and keeps the dialog with the error', async () => {
    let gets = 0
    const { user } = await detail(opened, {
      [`GET ${PATH}`]: () => ({ json: { ok: true, market: gets++ === 0 ? opened : market({ state: 'CLOSED', revision: 9 }) } }),
      [`POST ${PATH}/close`]: { status: 409, json: envelope('VALIDATION_FAILED', 'stale', STALE) },
    })
    await user.click(screen.getByRole('button', { name: 'Close market' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Reason'), 'x')
    await user.click(within(dialog).getByRole('button', { name: 'Close market' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('The market changed while you were editing it.')
    expect((await screen.findAllByText(/The market changed while you were working on it/)).length).toBeGreaterThan(0)
  })
})

describe('settle', () => {
  const closed = (state: string) => market({
    state: 'CLOSED', revision: 7, event: { id: 12, ref: 'EV-7K3M9Q2D', title: 'Code Relay', state },
    outcomes: [
      outcome(1, 'Team Red', { stakes: 3, participants: 2, total_staked: 250, if_wins: { winners: 2, bonus_total: 375 } }),
      outcome(2, 'Team Blue', { stakes: 1, participants: 1, total_staked: 40, if_wins: { winners: 1, bonus_total: 80 } }),
    ],
  })
  const CONFIRM = /Type the winning outcome's label/

  it('is disabled until the event is finalised, and says why', async () => {
    await detail(closed('LIVE'))
    const button = screen.getByRole('button', { name: 'Settle market' })
    expect(button).toBeDisabled()
    expect(button).toHaveAccessibleDescription(/Settling needs the event to be finalised; it is live now/)
  })

  it('shows the server preview, asks for the typed label, then posts the outcome', async () => {
    const after = market({ state: 'CLOSED', revision: 8, resolution: { kind: 'OUTCOME', winning_outcome: 1, reason: '', by: 'A', at: '2027-02-19T10:00:00+05:30' }, progress: { stakes: 4, active: 4 } })
    const { user, calls } = await detail(closed('ADMIN_FINALIZED'), { [`POST ${PATH}/settle`]: write(after, 202, { progress: { stakes: 4, active: 4 } }) })
    await user.click(screen.getByRole('button', { name: 'Settle market' }))
    const dialog = await screen.findByRole('dialog', { name: `Settle market ${REF}` })
    await user.click(within(dialog).getByRole('button', { name: 'Settle market' }))
    expect(await within(dialog).findByText('Choose the winning outcome.')).toBeInTheDocument()
    await user.click(within(dialog).getByLabelText('Team Red'))
    const preview = within(dialog).getByTestId('settle-preview')
    expect(preview).toHaveTextContent('2 participants win, and the bonus total is 375 coins')
    expect(preview).toHaveTextContent('Team Blue: 1 stake, 40 coins lost')
    await user.type(within(dialog).getByLabelText(CONFIRM), 'team red')
    await user.click(within(dialog).getByRole('button', { name: 'Settle market' }))
    expect(await within(dialog).findByText(/Type the outcome label exactly to confirm: Team Red/)).toBeInTheDocument()
    expect(sent(calls, 'POST', `${PATH}/settle`)).toHaveLength(0)
    await user.clear(within(dialog).getByLabelText(CONFIRM))
    await user.type(within(dialog).getByLabelText(CONFIRM), 'Team Red')
    await user.type(within(dialog).getByLabelText('Note (optional)'), 'confirmed by judge')
    await user.click(within(dialog).getByRole('button', { name: 'Settle market' }))
    await waitFor(() => expect(sent(calls, 'POST', `${PATH}/settle`)).toHaveLength(1))
    expect(sent(calls, 'POST', `${PATH}/settle`)[0]?.body).toEqual({ revision: 7, winning_outcome: 1, note: 'confirmed by judge' })
  })

  it('omits an empty note and shows the event error from the server', async () => {
    const message = "The event's results are not final yet (FR-PRD-6)."
    const { user, calls } = await detail(closed('ADMIN_FINALIZED'), { [`POST ${PATH}/settle`]: { status: 409, json: envelope('VALIDATION_FAILED', 'no', { event: message }) } })
    await user.click(screen.getByRole('button', { name: 'Settle market' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByLabelText('Team Blue'))
    await user.type(within(dialog).getByLabelText(CONFIRM), 'Team Blue')
    await user.click(within(dialog).getByRole('button', { name: 'Settle market' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(message)
    expect(sent(calls, 'POST', `${PATH}/settle`)[0]?.body).toEqual({ revision: 7, winning_outcome: 2 })
  })

  it('shows a winning_outcome error on the choice', async () => {
    const { user } = await detail(closed('ADMIN_FINALIZED'), { [`POST ${PATH}/settle`]: { status: 400, json: envelope('VALIDATION_FAILED', 'bad', { winning_outcome: 'There is no such outcome.' }) } })
    await user.click(screen.getByRole('button', { name: 'Settle market' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByLabelText('Team Red'))
    await user.type(within(dialog).getByLabelText(CONFIRM), 'Team Red')
    await user.click(within(dialog).getByRole('button', { name: 'Settle market' }))
    expect(await within(dialog).findByText('There is no such outcome.')).toBeInTheDocument()
  })

  it('does not double-submit a settle', async () => {
    const { delay, release } = gate()
    const { user, calls } = await detail(closed('ADMIN_FINALIZED'), { [`POST ${PATH}/settle`]: { ...write(market({ state: 'SETTLED' })), delay } })
    await user.click(screen.getByRole('button', { name: 'Settle market' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByLabelText('Team Red'))
    await user.type(within(dialog).getByLabelText(CONFIRM), 'Team Red')
    await user.dblClick(within(dialog).getByRole('button', { name: 'Settle market' }))
    expect(sent(calls, 'POST', `${PATH}/settle`)).toHaveLength(1)
    await release()
  })

  it('a stale settle refetches the market', async () => {
    let gets = 0
    const { user } = await detail(closed('ADMIN_FINALIZED'), {
      [`GET ${PATH}`]: () => ({ json: { ok: true, market: gets++ === 0 ? closed('ADMIN_FINALIZED') : { ...closed('ADMIN_FINALIZED'), revision: 9 } } }),
      [`POST ${PATH}/settle`]: { status: 409, json: envelope('VALIDATION_FAILED', 'stale', STALE) },
    })
    await user.click(screen.getByRole('button', { name: 'Settle market' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByLabelText('Team Red'))
    await user.type(within(dialog).getByLabelText(CONFIRM), 'Team Red')
    await user.click(within(dialog).getByRole('button', { name: 'Settle market' }))
    expect((await screen.findAllByText(/The market changed while you were working on it/)).length).toBeGreaterThan(0)
    await waitFor(() => expect(gets).toBe(2))
  })
})

describe('resolution progress', () => {
  it('polls while stakes are being applied, then shows the finished market and stops', async () => {
    const resolution = { kind: 'OUTCOME' as const, winning_outcome: 1, reason: '', by: 'A', at: '2027-02-19T10:00:00+05:30' }
    let gets = 0
    setCsrfCookie('tok')
    installFetch(base({
      [`GET ${PATH}`]: () => ({
        json: {
          ok: true,
          market: gets++ === 0
            ? market({ state: 'CLOSED', resolution, progress: { stakes: 4, active: 3 } })
            : market({ state: 'SETTLED', resolution, progress: { stakes: 4, active: 0 }, completed_at: '2027-02-19T10:00:04+05:30' }),
        },
      }),
    }))
    vi.useFakeTimers({ shouldAdvanceTime: true })
    renderApp(`/predictions/${REF}`)
    expect(await screen.findByText('1 of 4 stakes resolved. This page updates by itself.')).toBeInTheDocument()
    expect(screen.getByRole('progressbar', { name: 'Stakes resolved' })).toHaveAttribute('value', '1')
    await act(async () => { await vi.advanceTimersByTimeAsync(POLL_MS + 100) })
    expect(await screen.findByText('All 4 stakes are resolved.')).toBeInTheDocument()
    await act(async () => { await vi.advanceTimersByTimeAsync(POLL_MS * 3) })
    expect(gets).toBe(2)
  })
})

describe('accessible names', () => {
  it('every control on the create and edit forms has a name', async () => {
    await openAt('/predictions/new', base(), 'Create a market')
    for (const control of document.querySelectorAll<HTMLElement>('input:not([type="hidden"]), select, textarea')) expect(control).toHaveAccessibleName()
  })
})
