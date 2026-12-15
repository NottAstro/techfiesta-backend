import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Role } from '../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'
import { normaliseCode } from './code'

// Slice 4.12a (plan 4.12 sections 6 and 14): the stall screen. Fake names only (A-10).

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const stall = { ref: 'VN-ABCD2345', stall_name: 'Swag Corner', location: 'Hall A', operating_hours: '10:00 to 18:00', state: 'ACTIVE', qr_rotated_at: '2026-12-10T10:00:00+05:30' }
const row = { redemption: 'RD-7K2M9QXA', participant_name: 'Fake Person', item: { ref: 'IT-ABCD2345', name: 'Fake T-shirt', category: 'MERCHANDISE' }, price_coins: 150, created_at: '2026-12-11T10:00:00+05:30', expires_at: '2026-12-11T10:10:00+05:30' }
const stockRows = [
  { item: { ref: 'IT-ABCD2345', name: 'Fake T-shirt', category: 'MERCHANDISE' }, scope: 'PLATFORM', stock_remaining: 3, reserved: 1, low_stock: true, out_of_stock: false },
  { item: { ref: 'IT-EFGH2345', name: 'Fake Sticker', category: 'SWAG' }, scope: 'PER_VENDOR', stock_remaining: 0, reserved: 0, low_stock: false, out_of_stock: true },
]
const ownSettlement = { stall: { ref: 'VN-ABCD2345', stall_name: 'Swag Corner' }, redemptions_completed: 2, coins_redeemed: 300, coins_reversed: 0, items_dispensed: { total: 2, by_category: [{ category: 'MERCHANDISE', units: 2 }], by_item: [{ item: { ref: 'IT-ABCD2345', name: 'Fake T-shirt' }, units: 2 }] }, stock: [] }
const LOOKUP = 'POST /api/vendor/redemptions/lookup'
const CONFIRM = 'POST /api/vendor/redemptions/confirm'
const base = (over: Record<string, Handler> = {}, role: Role = 'VENDOR'): Record<string, Handler> => ({
  'GET /api/auth/me': meAs(role),
  'GET /api/vendor/stall': { json: { ok: true, stall } },
  'GET /api/vendor/holds': { json: { ok: true, results: [row] } },
  'GET /api/vendor/inventory': { json: { ok: true, results: stockRows } },
  'GET /api/vendor/settlement': { json: { ok: true, settlement: ownSettlement } },
  ...over,
})
async function open(routes: Record<string, Handler> = {}, role: Role = 'VENDOR') {
  setCsrfCookie('tok')
  const fetch = installFetch(base(routes, role))
  const user = userEvent.setup()
  renderApp('/stall')
  await screen.findByRole('heading', { name: 'Stall' })
  return { ...fetch, user }
}
const posts = (calls: Array<{ method: string; path: string }>, path: string) => calls.filter((c) => c.method === 'POST' && c.path === path) as Array<{ method: string; path: string; body?: unknown; headers: Headers; credentials?: RequestCredentials }>
async function find(user: ReturnType<typeof userEvent.setup>, text: string) {
  await user.clear(screen.getByLabelText('Collection code'))
  await user.type(screen.getByLabelText('Collection code'), text)
  await user.click(screen.getByRole('button', { name: 'Find' }))
}

describe('navigation per role', () => {
  it('a Vendor sees the Stall screen and its link', async () => {
    await open()
    expect(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Stall' })).toBeInTheDocument()
    expect(await screen.findByText(/Swag Corner, Hall A/)).toBeInTheDocument()
  })

  it.each(['ADMIN', 'COIN_MANAGER'] as Role[])('%s sees "No access" and no stall request', async (role) => {
    setCsrfCookie('tok')
    const { calls } = installFetch({ 'GET /api/auth/me': meAs(role) })
    renderApp('/stall')
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    expect(calls.some((c) => c.path.includes('/vendor'))).toBe(false)
  })

  it('a Volunteer without a live assignment sees the 403 refusal and sends no holds or inventory requests', async () => {
    setCsrfCookie('tok')
    const { calls } = installFetch({
      'GET /api/auth/me': meAs('VOLUNTEER'),
      'GET /api/vendor/stall': { status: 403, json: envelope('FORBIDDEN', 'This Volunteer has no live stall assignment.') },
    })
    renderApp('/stall')
    expect(await screen.findByText(/no live stall assignment/i)).toBeInTheDocument()
    expect(calls.some((c) => c.path.includes('/vendor/holds') || c.path.includes('/vendor/inventory'))).toBe(false)
  })

  it('an assigned Volunteer sees Desk and Redemptions (scoped), with QR and settlement hidden', async () => {
    setCsrfCookie('tok')
    const opRedemptions = [
      {
        redemption: 'RD-7K2M9QXA',
        participant_name: 'Fake Person',
        item: { ref: 'IT-ABCD2345', name: 'Fake T-shirt', category: 'MERCHANDISE' },
        price_coins: 150,
        state: 'CONFIRMED',
        created_at: '2026-12-11T10:00:00+05:30',
        confirmed_at: '2026-12-11T10:02:00+05:30',
        method: 'SELECTION',
      },
    ]
    const { user, calls } = await open(
      {
        'GET /api/vendor/stall': { json: { ok: true, stall: { ref: 'VN-ABCD2345', stall_name: 'Swag Corner', location: 'Hall A', operating_hours: '10:00 to 18:00', state: 'ACTIVE' } } },
        'GET /api/vendor/redemptions?state=CONFIRMED&page=1': { json: { ok: true, count: 1, next: null, previous: null, results: opRedemptions } },
      },
      'VOLUNTEER',
    )
    expect(await screen.findByText(/Swag Corner, Hall A/)).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Show QR' })).not.toBeInTheDocument()
    expect(screen.queryByRole('img', { name: /QR code/ })).not.toBeInTheDocument()
    expect(calls.some((c) => c.path.includes('/vendor/settlement'))).toBe(false)

    await user.click(screen.getByRole('tab', { name: 'Redemptions' }))
    const table = await screen.findByRole('table', { name: 'Stall redemptions' })
    expect(within(table).getByText('Fake Person')).toBeInTheDocument()
    expect(within(table).queryByText('Operator')).not.toBeInTheDocument()
  })
})

describe('the code', () => {
  it('normalises: upper case, O to 0, I and L to 1', () => {
    expect(normaliseCode('  oilab2 ')).toBe('011AB2')
  })

  it('looks up the normalised code with the exact body', async () => {
    const { user, calls } = await open({ [LOOKUP]: { json: { ok: true, ...row } } })
    await find(user, 'oilab2')
    await screen.findByText('Check the participant')
    expect(posts(calls, '/api/vendor/redemptions/lookup')[0]?.body).toEqual({ code: '011AB2' })
    expect(screen.getByLabelText('Collection code')).toHaveValue('011AB2')
  })

  it('refuses a malformed code without a request', async () => {
    const { user, calls } = await open()
    await find(user, 'abc')
    expect(await screen.findByText(/Enter the 6-character code/)).toBeInTheDocument()
    expect(posts(calls, '/api/vendor/redemptions/lookup')).toHaveLength(0)
  })

  it('shows a not-found or already-collected code inline', async () => {
    const { user } = await open({ [LOOKUP]: { status: 409, json: envelope('VALIDATION_FAILED', 'Conflict.', { code: 'This code was already collected.' }) } })
    await find(user, 'ABC234')
    expect(await screen.findByText('This code was already collected.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Confirm handover' })).not.toBeInTheDocument()
  })
})

describe('the preview card (AT-RDM-16)', () => {
  it('shows name, item and price, and sends no confirmation before the vendor presses Confirm', async () => {
    const { user, calls } = await open({ [LOOKUP]: { json: { ok: true, ...row } } })
    await find(user, 'ABC234')
    await screen.findByText('Check the participant')
    const card = screen.getByText('Check the participant').closest('section') as HTMLElement
    expect(within(card).getByText('Fake Person')).toBeInTheDocument()
    expect(within(card).getByText('Fake T-shirt')).toBeInTheDocument()
    expect(within(card).getByText('150 coins')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Confirm handover' })).toBeInTheDocument()
    expect(posts(calls, '/api/vendor/redemptions/confirm')).toHaveLength(0)
  })

  it('"Not this person" closes the card and sends nothing', async () => {
    const { user, calls } = await open({ [LOOKUP]: { json: { ok: true, ...row } } })
    await find(user, 'ABC234')
    await user.click(await screen.findByRole('button', { name: 'Not this person' }))
    expect(screen.queryByText('Check the participant')).not.toBeInTheDocument()
    expect(posts(calls, '/api/vendor/redemptions/confirm')).toHaveLength(0)
  })

  it('confirms with the exact body and headers, then says it is handed over', async () => {
    const { user, calls } = await open({
      [LOOKUP]: { json: { ok: true, ...row } },
      [CONFIRM]: { json: { ok: true, replayed: false, redemption: { state: 'CONFIRMED', confirmed_at: '2026-12-11T10:05:00+05:30', method: 'CODE' } } },
    })
    await find(user, 'ABC234')
    await user.click(await screen.findByRole('button', { name: 'Confirm handover' }))
    await screen.findByText('Handed over')
    const call = posts(calls, '/api/vendor/redemptions/confirm')[0]
    expect(call?.body).toEqual({ redemption: 'RD-7K2M9QXA', code: 'ABC234' })
    expect(call?.headers.get('Idempotency-Key')).toMatch(/^[A-Za-z0-9_-]{8,64}$/)
    expect(call?.headers.get('X-CSRFToken')).toBe('tok')
    expect(call?.credentials).toBe('same-origin')
  })

  it('shows a 409 on the code inline', async () => {
    const { user } = await open({
      [LOOKUP]: { json: { ok: true, ...row } },
      [CONFIRM]: { status: 409, json: envelope('VALIDATION_FAILED', 'Conflict.', { code: 'This code has expired.' }) },
    })
    await find(user, 'ABC234')
    await user.click(await screen.findByRole('button', { name: 'Confirm handover' }))
    expect(await screen.findByText('This code has expired.')).toBeInTheDocument()
  })
})

describe('Idempotency-Key', () => {
  it('reuses the key on a retry after a network failure, and uses a new key after an edit', async () => {
    let n = 0
    const { user, calls } = await open({
      [LOOKUP]: { json: { ok: true, ...row } },
      [CONFIRM]: () => (++n === 1 ? { networkError: true } : { json: { ok: true, replayed: n === 2, redemption: { state: 'CONFIRMED', confirmed_at: 'x', method: 'CODE' } } }),
    })
    await find(user, 'ABC234')
    await user.click(await screen.findByRole('button', { name: 'Confirm handover' }))
    expect(await screen.findByText('Not confirmed: check the connection and try again.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Confirm handover' }))
    await screen.findByText('Handed over')
    const keys = posts(calls, '/api/vendor/redemptions/confirm').map((c) => c.headers.get('Idempotency-Key'))
    expect(keys).toHaveLength(2)
    expect(keys[0]).toBe(keys[1])

    await user.click(screen.getByRole('button', { name: 'Done' }))
    await find(user, 'DEF567')
    await user.click(await screen.findByRole('button', { name: 'Confirm handover' }))
    await waitFor(() => expect(posts(calls, '/api/vendor/redemptions/confirm')).toHaveLength(3))
    const third = posts(calls, '/api/vendor/redemptions/confirm')[2]
    expect(third?.body).toEqual({ redemption: 'RD-7K2M9QXA', code: 'DEF567' })
    expect(third?.headers.get('Idempotency-Key')).not.toBe(keys[0])
  })
})

describe('waiting for collection', () => {
  it('a selected row opens the same card, and confirms by reference alone', async () => {
    const { user, calls } = await open({ [CONFIRM]: { json: { ok: true, replayed: false, redemption: { state: 'CONFIRMED', confirmed_at: 'x', method: 'SELECTION' } } } })
    await user.click(await screen.findByRole('button', { name: 'Open the card for Fake Person, Fake T-shirt' }))
    expect(await screen.findByText('Check the participant')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Confirm handover' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Confirm handover' }))
    await screen.findByText('Handed over')
    expect(posts(calls, '/api/vendor/redemptions/confirm')[0]?.body).toEqual({ redemption: 'RD-7K2M9QXA' })
  })

  it('polls the list every 10 seconds', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const { calls } = await open()
    await screen.findByRole('button', { name: /Open the card for Fake Person/ })
    const count = () => calls.filter((c) => c.path === '/api/vendor/holds').length
    const before = count()
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000)
    })
    expect(count()).toBe(before + 1)
  })
})

describe('stock and QR', () => {
  it('shows free and reserved counts with low and out badges', async () => {
    await open()
    const table = await screen.findByRole('table', { name: 'Stock at this stall' })
    expect(within(table).getByText('Low stock')).toBeInTheDocument()
    expect(within(table).getByText('Out of stock')).toBeInTheDocument()
    expect(within(table).getByText('Free', { selector: 'th' })).toBeInTheDocument()
  })

  it('shows the QR as an image from the same-origin route, with a print link', async () => {
    await open()
    const img = await screen.findByRole('img', { name: 'QR code for Swag Corner' })
    expect(img).toHaveAttribute('src', '/api/vendor/stall/qr.svg')
    expect(screen.getByRole('link', { name: /print/i })).toHaveAttribute('href', '/api/vendor/stall/qr.svg')
  })
})

describe('nothing is kept on the device (AT-RDM-20)', () => {
  it('writes nothing to web storage or IndexedDB, even after a failed confirmation', async () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem')
    const { user } = await open({ [LOOKUP]: { json: { ok: true, ...row } }, [CONFIRM]: { networkError: true } })
    await find(user, 'ABC234')
    await user.click(await screen.findByRole('button', { name: 'Confirm handover' }))
    await screen.findByText('Not confirmed: check the connection and try again.')
    expect(setItem).not.toHaveBeenCalled()
    expect((globalThis as { indexedDB?: unknown }).indexedDB).toBeUndefined()
    setItem.mockRestore()
  })
})

describe('the stall reads its own settlement (4.12b1, FR-RDM-26)', () => {
  it('shows its own figures and asks for no stall or participant', async () => {
    const { calls } = await open()
    expect(await screen.findByText(/Handovers completed: 2\. Coins redeemed: 300\./)).toBeInTheDocument()
    expect(await screen.findByRole('table', { name: 'Items dispensed' })).toBeInTheDocument()
    expect(calls.filter((c) => c.path.startsWith('/api/vendor/settlement')).map((c) => c.path)).toEqual(['/api/vendor/settlement'])
  })

  it('shows a refusal in place and keeps the rest of the screen', async () => {
    await open({ 'GET /api/vendor/settlement': { status: 403, json: envelope('FORBIDDEN', 'This account has no stall.') } })
    expect(await screen.findByText(/no stall/)).toBeInTheDocument()
    expect(screen.getByLabelText('Collection code')).toBeInTheDocument()
  })

  it('a Vendor can open the Redemptions tab and see operator names', async () => {
    const vendorRows = [
      {
        redemption: 'RD-7K2M9QXA',
        participant_name: 'Fake Person',
        item: { ref: 'IT-ABCD2345', name: 'Fake T-shirt', category: 'MERCHANDISE' },
        price_coins: 150,
        state: 'CONFIRMED',
        created_at: '2026-12-11T10:00:00+05:30',
        confirmed_at: '2026-12-11T10:02:00+05:30',
        method: 'CODE',
        operator: { name: 'Fake Vol Operator' },
      },
    ]
    const { user } = await open({
      'GET /api/vendor/redemptions?page=1': { json: { ok: true, count: 1, next: null, previous: null, results: vendorRows } },
    })
    await user.click(screen.getByRole('tab', { name: 'Redemptions' }))
    const table = await screen.findByRole('table', { name: 'Stall redemptions' })
    expect(within(table).getByText('Fake Vol Operator')).toBeInTheDocument()
    expect(within(table).getByText('Operator')).toBeInTheDocument()
  })
})
