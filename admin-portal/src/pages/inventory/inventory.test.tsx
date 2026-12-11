import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Role } from '../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'
import { REASON_GUIDANCE } from '../../components/ReasonField'

// Slice 4.12a (plan 4.12 sections 8, 9 and 14): Inventory. Fake names only (A-10).

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const ITEM_PATH = '/api/admin/inventory/items/IT-ABCD2345'
const item = (over: Record<string, unknown> = {}) => ({
  ref: 'IT-ABCD2345', name: 'Fake T-shirt', description: 'Cotton', category: 'MERCHANDISE', price_coins: 150,
  stock_scope: 'PLATFORM', low_stock_threshold: 5, stock_total: 10, stock_remaining: 4, reserved: 1, dispensed: 5,
  vendors: [{ ref: 'VN-ABCD2345', stall_name: 'Swag Corner', active: true }], archived: false, version: 3, ...over,
})
const page = (results: unknown[], extra: Record<string, unknown> = {}) => ({ ok: true, count: results.length, next: null, previous: null, results, ...extra })
const pool = { item: { ref: 'IT-ABCD2345', name: 'Fake T-shirt', category: 'MERCHANDISE' }, scope: 'PLATFORM', vendor: null, stock_remaining: 4, reserved: 1, low_stock_threshold: 5, low_stock: true, out_of_stock: false }
const stockOf = (low: number, out: number) => ({ json: page([pool], { summary: { low_stock: low, out_of_stock: out } }) })
const vendorRow = { ref: 'VN-ABCD2345', stall_name: 'Swag Corner', location: '', operating_hours: '', state: 'ACTIVE', account: { id: 7, full_name: 'Fake Vendor', state: 'ACTIVE' }, item_count: 1, qr_rotated_at: null, version: 1 }

function routes(over: Record<string, Handler> = {}, role: Role = 'COIN_MANAGER', items: unknown[] = [item()]): Record<string, Handler> {
  return {
    'GET /api/auth/me': meAs(role),
    'GET /api/admin/inventory/stock?page=1': stockOf(2, 1),
    'GET /api/admin/vendors?page=1&page_size=100': { json: page([vendorRow]) },
    'GET /api/admin/inventory/items?page=1&page_size=25': { json: page(items) },
    ...over,
  }
}
async function open(over: Record<string, Handler> = {}, role: Role = 'COIN_MANAGER', items?: unknown[]) {
  setCsrfCookie('tok')
  const fetch = installFetch(routes(over, role, items))
  const user = userEvent.setup()
  renderApp('/inventory')
  await screen.findByRole('heading', { name: 'Inventory' })
  return { ...fetch, user }
}
async function openItems(over: Record<string, Handler> = {}, role: Role = 'COIN_MANAGER') {
  const ctx = await open(over, role)
  await ctx.user.click(screen.getByRole('button', { name: 'Items' }))
  await screen.findByRole('table', { name: 'Items' })
  return ctx
}
const sent = (calls: Array<{ method: string; path: string }>, method: string, path: string) => calls.filter((c) => c.method === method && c.path === path) as Array<{ method: string; path: string; body?: unknown; headers: Headers }>

describe('navigation per role', () => {
  it.each(['ADMIN', 'COIN_MANAGER'] as Role[])('%s sees the Inventory screen and its link', async (role) => {
    await open({}, role)
    expect(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Inventory' })).toBeInTheDocument()
    expect(await screen.findByRole('table', { name: 'Stock by pool' })).toBeInTheDocument()
  })

  it.each(['VENDOR', 'VOLUNTEER', 'EVENT_COORDINATOR'] as Role[])('%s sees "No access" and no inventory request', async (role) => {
    setCsrfCookie('tok')
    const { calls } = installFetch({ 'GET /api/auth/me': meAs(role) })
    renderApp('/inventory')
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    expect(calls.some((c) => c.path.includes('/inventory'))).toBe(false)
  })
})

describe('live stock and the banner (AT-RDM-15)', () => {
  it('shows the low and out counts of the summary in a banner, and a badge per pool', async () => {
    await open()
    expect(await screen.findByTestId('stock-banner')).toHaveTextContent('2 low on stock, 1 out of stock.')
    expect(within(screen.getByRole('table', { name: 'Stock by pool' })).getByText('Low stock')).toBeInTheDocument()
  })

  it('says there are no warnings when both counts are zero', async () => {
    await open({ 'GET /api/admin/inventory/stock?page=1': stockOf(0, 0) })
    expect(await screen.findByTestId('stock-banner')).toHaveTextContent('No stock warnings.')
  })

  it('sends only the chosen filters, once each', async () => {
    const { user, calls } = await open({ 'GET /api/admin/inventory/stock?low=true&category=SWAG&page=1': stockOf(1, 0) })
    await screen.findByTestId('stock-banner')
    await user.click(screen.getByLabelText('Low stock only'))
    await user.selectOptions(screen.getByLabelText('Category'), 'SWAG')
    await user.click(screen.getByRole('button', { name: 'Apply filters' }))
    await waitFor(() => expect(calls.some((c) => c.path === '/api/admin/inventory/stock?low=true&category=SWAG&page=1')).toBe(true))
  })
})

describe('item create and edit', () => {
  it('a Coin Manager sees scope and threshold disabled with the reason, and they are not sent', async () => {
    const created = item({ name: 'Fake Mug' })
    const { user, calls } = await openItems({ 'POST /api/admin/inventory/items': { status: 201, json: { ok: true, item: created } } })
    await user.click(screen.getByRole('button', { name: 'New item' }))
    const dialog = await screen.findByRole('dialog', { name: 'New item' })
    expect(within(dialog).getByLabelText('Stock scope')).toBeDisabled()
    expect(within(dialog).getByLabelText('Low-stock threshold')).toBeDisabled()
    expect(within(dialog).getByText('Only an Admin can change the stock scope and the low-stock threshold.')).toBeInTheDocument()
    await user.type(within(dialog).getByLabelText('Name'), 'Fake Mug')
    await user.type(within(dialog).getByLabelText('Price (coins)'), '80')
    await user.click(within(dialog).getByRole('button', { name: 'Create item' }))
    await waitFor(() => expect(sent(calls, 'POST', '/api/admin/inventory/items')).toHaveLength(1))
    expect(sent(calls, 'POST', '/api/admin/inventory/items')[0]?.body).toEqual({ name: 'Fake Mug', description: '', category: 'MERCHANDISE', price_coins: 80 })
  })

  it('an Admin sends the scope and the threshold too', async () => {
    const { user, calls } = await openItems({ 'POST /api/admin/inventory/items': { status: 201, json: { ok: true, item: item() } } }, 'ADMIN')
    await user.click(screen.getByRole('button', { name: 'New item' }))
    const dialog = await screen.findByRole('dialog', { name: 'New item' })
    await user.type(within(dialog).getByLabelText('Name'), 'Fake Mug')
    await user.type(within(dialog).getByLabelText('Price (coins)'), '80')
    await user.selectOptions(within(dialog).getByLabelText('Stock scope'), 'PER_VENDOR')
    await user.clear(within(dialog).getByLabelText('Low-stock threshold'))
    await user.type(within(dialog).getByLabelText('Low-stock threshold'), '3')
    await user.click(within(dialog).getByRole('button', { name: 'Create item' }))
    await waitFor(() => expect(sent(calls, 'POST', '/api/admin/inventory/items')).toHaveLength(1))
    expect(sent(calls, 'POST', '/api/admin/inventory/items')[0]?.body).toEqual({ name: 'Fake Mug', description: '', category: 'MERCHANDISE', price_coins: 80, stock_scope: 'PER_VENDOR', low_stock_threshold: 3 })
  })

  it('validates the price before any request, and shows a server field error inline', async () => {
    const { user, calls } = await openItems({ 'POST /api/admin/inventory/items': { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { name: 'An item with this name exists.' }) } })
    await user.click(screen.getByRole('button', { name: 'New item' }))
    const dialog = await screen.findByRole('dialog', { name: 'New item' })
    await user.type(within(dialog).getByLabelText('Name'), 'Fake Mug')
    await user.type(within(dialog).getByLabelText('Price (coins)'), '0')
    await user.click(within(dialog).getByRole('button', { name: 'Create item' }))
    expect(await within(dialog).findByText(/from 1 to 1,000,000/)).toBeInTheDocument()
    expect(sent(calls, 'POST', '/api/admin/inventory/items')).toHaveLength(0)
    await user.clear(within(dialog).getByLabelText('Price (coins)'))
    await user.type(within(dialog).getByLabelText('Price (coins)'), '10')
    await user.click(within(dialog).getByRole('button', { name: 'Create item' }))
    expect(await within(dialog).findByText('An item with this name exists.')).toBeInTheDocument()
  })

  it('an edit sends only the changed fields with the version, and a 409 on version is shown inline', async () => {
    const { user, calls } = await openItems({ [`PATCH ${ITEM_PATH}`]: { status: 409, json: envelope('VALIDATION_FAILED', 'Conflict.', { version: 'Changed by someone else.' }) } })
    await user.click(screen.getByRole('button', { name: 'Edit Fake T-shirt' }))
    const dialog = await screen.findByRole('dialog', { name: 'Edit Fake T-shirt' })
    await user.clear(within(dialog).getByLabelText('Price (coins)'))
    await user.type(within(dialog).getByLabelText('Price (coins)'), '160')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(sent(calls, 'PATCH', ITEM_PATH)).toHaveLength(1))
    expect(sent(calls, 'PATCH', ITEM_PATH)[0]?.body).toEqual({ price_coins: 160, version: 3 })
    expect(await within(dialog).findByText(/Another change to this item was saved first/)).toBeInTheDocument()
  })
})

describe('archive and restore', () => {
  it('require a reason, then send archived and the reason with the version', async () => {
    const { user, calls } = await openItems({ [`PATCH ${ITEM_PATH}`]: { json: { ok: true, item: item({ archived: true, version: 4 }) } } })
    await user.click(screen.getByRole('button', { name: 'Archive Fake T-shirt' }))
    const dialog = await screen.findByRole('dialog', { name: 'Archive Fake T-shirt' })
    await user.click(within(dialog).getByRole('button', { name: 'Archive item' }))
    expect(await within(dialog).findByText('A reason is required.')).toBeInTheDocument()
    expect(sent(calls, 'PATCH', ITEM_PATH)).toHaveLength(0)
    await user.type(within(dialog).getByLabelText('Reason'), 'Discontinued')
    await user.click(within(dialog).getByRole('button', { name: 'Archive item' }))
    await waitFor(() => expect(sent(calls, 'PATCH', ITEM_PATH)).toHaveLength(1))
    expect(sent(calls, 'PATCH', ITEM_PATH)[0]?.body).toEqual({ archived: true, reason: 'Discontinued', version: 3 })
  })
})

describe('the adjustment dialog', () => {
  const ADJ = `POST ${ITEM_PATH}/adjustments`
  const done = { status: 201, json: { ok: true, movement: { ref: 'MV-ABCD2345' } } }

  it('carries the SD-93 helper on the reason, posts the exact body and a key', async () => {
    const { user, calls } = await openItems({ [ADJ]: done })
    await user.click(screen.getByRole('button', { name: 'Adjust stock of Fake T-shirt' }))
    const dialog = await screen.findByRole('dialog', { name: 'Adjust stock: Fake T-shirt' })
    expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(new RegExp(REASON_GUIDANCE.slice(0, 40)))
    await user.type(within(dialog).getByLabelText('Quantity'), '12')
    await user.type(within(dialog).getByLabelText('Reason'), 'Delivery')
    await user.click(within(dialog).getByRole('button', { name: 'Record adjustment' }))
    await waitFor(() => expect(sent(calls, 'POST', `${ITEM_PATH}/adjustments`)).toHaveLength(1))
    const call = sent(calls, 'POST', `${ITEM_PATH}/adjustments`)[0]
    expect(call?.body).toEqual({ kind: 'RESTOCK', quantity: 12, reason: 'Delivery' })
    expect(call?.headers.get('Idempotency-Key')).toMatch(/^[A-Za-z0-9_-]{8,64}$/)
    expect(call?.headers.get('X-CSRFToken')).toBe('tok')
  })

  it('reuses the key on a retry of the same body, and uses a new key after an edit', async () => {
    let n = 0
    const { user, calls } = await openItems({ [ADJ]: () => (++n <= 2 ? { networkError: true } : done) })
    await user.click(screen.getByRole('button', { name: 'Adjust stock of Fake T-shirt' }))
    const dialog = await screen.findByRole('dialog', { name: 'Adjust stock: Fake T-shirt' })
    await user.type(within(dialog).getByLabelText('Quantity'), '12')
    await user.type(within(dialog).getByLabelText('Reason'), 'Delivery')
    await user.click(within(dialog).getByRole('button', { name: 'Record adjustment' }))
    await within(dialog).findByRole('alert')
    await user.click(within(dialog).getByRole('button', { name: 'Record adjustment' }))
    await waitFor(() => expect(sent(calls, 'POST', `${ITEM_PATH}/adjustments`)).toHaveLength(2))
    await user.clear(within(dialog).getByLabelText('Quantity'))
    await user.type(within(dialog).getByLabelText('Quantity'), '13')
    await user.click(within(dialog).getByRole('button', { name: 'Record adjustment' }))
    await waitFor(() => expect(sent(calls, 'POST', `${ITEM_PATH}/adjustments`)).toHaveLength(3))
    const keys = sent(calls, 'POST', `${ITEM_PATH}/adjustments`).map((c) => c.headers.get('Idempotency-Key'))
    expect(keys[0]).toBe(keys[1])
    expect(keys[2]).not.toBe(keys[0])
  })

  it('says "N free units" when a write-off asks for more, and shows the server 409 inline', async () => {
    const { user } = await openItems({ [ADJ]: { status: 409, json: envelope('VALIDATION_FAILED', 'Conflict.', { quantity: 'More than the free stock.' }) } })
    await user.click(screen.getByRole('button', { name: 'Adjust stock of Fake T-shirt' }))
    const dialog = await screen.findByRole('dialog', { name: 'Adjust stock: Fake T-shirt' })
    await user.selectOptions(within(dialog).getByLabelText('Kind'), 'WRITE_OFF')
    await user.type(within(dialog).getByLabelText('Quantity'), '9')
    expect(within(dialog).getByText(/4 free units/)).toBeInTheDocument()
    await user.type(within(dialog).getByLabelText('Reason'), 'Damaged')
    await user.click(within(dialog).getByRole('button', { name: 'Record adjustment' }))
    expect(await within(dialog).findByText('More than the free stock.')).toBeInTheDocument()
  })

  it('a correction sends its direction, and a per-stall item sends the stall', async () => {
    const perStall = item({ stock_scope: 'PER_VENDOR', vendors: [{ ref: 'VN-ABCD2345', stall_name: 'Swag Corner', active: true, counters: { stock_total: 5, stock_remaining: 3, reserved: 0, dispensed: 2 } }] })
    const { user, calls } = await open({ [ADJ]: done }, 'COIN_MANAGER', [perStall])
    await user.click(screen.getByRole('button', { name: 'Items' }))
    await user.click(await screen.findByRole('button', { name: 'Adjust stock of Fake T-shirt' }))
    const dialog = await screen.findByRole('dialog', { name: 'Adjust stock: Fake T-shirt' })
    await user.selectOptions(within(dialog).getByLabelText('Kind'), 'CORRECTION')
    await user.selectOptions(within(dialog).getByLabelText('Direction'), 'DOWN')
    await user.selectOptions(within(dialog).getByLabelText('Stall'), 'VN-ABCD2345')
    await user.type(within(dialog).getByLabelText('Quantity'), '2')
    await user.type(within(dialog).getByLabelText('Reason'), 'Miscount')
    await user.click(within(dialog).getByRole('button', { name: 'Record adjustment' }))
    await waitFor(() => expect(sent(calls, 'POST', `${ITEM_PATH}/adjustments`)).toHaveLength(1))
    expect(sent(calls, 'POST', `${ITEM_PATH}/adjustments`)[0]?.body).toEqual({ kind: 'CORRECTION', quantity: 2, direction: 'DOWN', vendor: 'VN-ABCD2345', reason: 'Miscount' })
  })
})

describe('stall assignment (Admin only)', () => {
  it('a Coin Manager has no Stalls button', async () => {
    await openItems()
    expect(screen.queryByRole('button', { name: 'Stalls for Fake T-shirt' })).not.toBeInTheDocument()
  })

  it('an Admin saves the full set of stall refs', async () => {
    const { user, calls } = await openItems({ [`PUT ${ITEM_PATH}/vendors`]: { json: { ok: true, item: item() } } }, 'ADMIN')
    await user.click(screen.getByRole('button', { name: 'Stalls for Fake T-shirt' }))
    const dialog = await screen.findByRole('dialog', { name: 'Stalls for Fake T-shirt' })
    expect(within(dialog).getByLabelText('Swag Corner')).toBeChecked()
    await user.click(within(dialog).getByLabelText('Swag Corner'))
    await user.click(within(dialog).getByRole('button', { name: 'Save stalls' }))
    await waitFor(() => expect(sent(calls, 'PUT', `${ITEM_PATH}/vendors`)).toHaveLength(1))
    expect(sent(calls, 'PUT', `${ITEM_PATH}/vendors`)[0]?.body).toEqual({ vendors: [] })
  })

  it('shows a 409 on vendors inline', async () => {
    const { user } = await openItems({ [`PUT ${ITEM_PATH}/vendors`]: { status: 409, json: envelope('VALIDATION_FAILED', 'Conflict.', { vendors: 'This stall still holds stock.' }) } }, 'ADMIN')
    await user.click(screen.getByRole('button', { name: 'Stalls for Fake T-shirt' }))
    const dialog = await screen.findByRole('dialog', { name: 'Stalls for Fake T-shirt' })
    await user.click(within(dialog).getByRole('button', { name: 'Save stalls' }))
    expect(await within(dialog).findByText('This stall still holds stock.')).toBeInTheDocument()
  })
})

describe('movements', () => {
  it('lists the movements of the chosen item', async () => {
    const move = { ref: 'MV-ABCD2345', kind: 'RESTOCK', direction: null, quantity: 12, vendor: null, reason: 'Delivery', created_at: '2026-12-11T10:00:00+05:30' }
    const { user } = await openItems({ [`GET ${ITEM_PATH}/adjustments?page=1&page_size=25`]: { json: page([move]) } })
    await user.click(screen.getByRole('button', { name: 'Movements of Fake T-shirt' }))
    const table = await screen.findByRole('table', { name: 'Movements of Fake T-shirt' })
    expect(within(table).getByText('Delivery')).toBeInTheDocument()
    expect(within(table).getByText('Restock')).toBeInTheDocument()
  })
})
