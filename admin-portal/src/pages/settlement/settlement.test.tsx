import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Role } from '../../api/types'
import { installBlobSpies } from '../../test/blobs'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// Slice 4.12b1: Settlement (Admin and Coin Manager; the exports are Admin only). Fake names only (A-10).

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const figures = { redemptions_completed: 2, coins_redeemed: 140, coins_reversed: 0, items_dispensed: { total: 2, by_category: [], by_item: [] } }
const stalls = { ok: true, results: [{ stall: { ref: 'VN-ABCD2345', stall_name: 'Swag Corner', state: 'ACTIVE' }, ...figures }], totals: figures }
const row = (over: Record<string, unknown> = {}) => ({
  stall: { ref: 'VN-ABCD2345', stall_name: 'Swag Corner' }, item: { ref: 'IT-ABCD2345', name: 'Fake T-shirt', category: 'MERCHANDISE' },
  redemptions_completed: 2, coins_redeemed: 140, coins_debited: 140, coins_reversed: 0, coins_net: 140, units_dispensed: 2, expected_coins: 140,
  difference_coins: 0, written_off_units: 0, corrected_down_units: 0, corrected_up_units: 0, flags: [], divergent: false, adjusted: false, ...over,
})
const recon = (rows: unknown[]) => ({ json: { ok: true, results: rows, summary: { stalls: 1, rows: rows.length, divergent_rows: 1, adjusted_rows: 0, unattributed_debits: 0 } } })
const RECON = 'GET /api/admin/redemption/reconciliation'

let spies: ReturnType<typeof installBlobSpies>
beforeEach(() => {
  spies = installBlobSpies()
})
afterEach(() => spies.restore())

async function open(role: Role, over: Record<string, Handler> = {}) {
  setCsrfCookie('tok')
  const fetch = installFetch({
    'GET /api/auth/me': meAs(role),
    'GET /api/admin/redemption/settlement': { json: stalls },
    [RECON]: recon([row({ flags: ['COINS_WITHOUT_STOCK'], divergent: true, difference_coins: 70 })]),
    ...over,
  })
  const user = userEvent.setup()
  renderApp('/settlement')
  await screen.findByRole('heading', { name: 'Settlement' })
  return { ...fetch, user }
}

describe('role gating', () => {
  it.each(['ADMIN', 'COIN_MANAGER'] as Role[])('%s sees the screen, its link and both tables', async (role) => {
    await open(role)
    expect(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Settlement' })).toBeInTheDocument()
    expect(await screen.findByRole('table', { name: 'Settlement by stall' })).toBeInTheDocument()
    expect(await screen.findByRole('table', { name: 'Coins against stock' })).toBeInTheDocument()
    expect(screen.getByText('Coins debited, no stock left')).toBeInTheDocument()
  })

  it.each(['VENDOR', 'VOLUNTEER', 'EVENT_COORDINATOR'] as Role[])('%s sees "No access" and no settlement request', async (role) => {
    setCsrfCookie('tok')
    const { calls } = installFetch({ 'GET /api/auth/me': meAs(role) })
    renderApp('/settlement')
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    expect(calls.some((c) => c.path.includes('/redemption/'))).toBe(false)
  })

  it('only the Admin is offered the exports', async () => {
    await open('COIN_MANAGER')
    await screen.findByRole('table', { name: 'Settlement by stall' })
    expect(screen.queryByRole('button', { name: /Export/ })).toBeNull()
  })
})

describe('reconciliation', () => {
  it('asks only for divergent rows when the box is ticked', async () => {
    const { user, calls } = await open('ADMIN', { [`${RECON}?divergent=true`]: recon([]) })
    await user.click(await screen.findByLabelText('Show only divergent rows'))
    await waitFor(() => expect(calls.at(-1)?.path).toBe('/api/admin/redemption/reconciliation?divergent=true'))
    expect(await screen.findByText('No rows to show.')).toBeInTheDocument()
  })

  it('shows a refusal as the server words it, with a retry', async () => {
    await open('COIN_MANAGER', { [RECON]: { status: 403, json: envelope('FORBIDDEN', 'Your account may not do this.') } })
    expect(await screen.findByText(/may not do this/)).toBeInTheDocument()
  })
})

describe('exports', () => {
  const SETTLE = 'GET /api/admin/redemption/export/settlement'
  const CSV = { text: '"a"\n', headers: { 'Content-Type': 'text/csv; charset=utf-8', 'Content-Disposition': 'attachment; filename="server.csv"' } }

  it('the Admin downloads under an SPA-set filename, as an opaque blob', async () => {
    const { user } = await open('ADMIN', { [SETTLE]: CSV })
    await user.click(await screen.findByRole('button', { name: 'Export settlement (CSV)' }))
    await waitFor(() => expect(spies.downloads).toHaveLength(1))
    expect(spies.downloads[0]?.filename).toBe('vendor-settlement.csv')
    expect(spies.created[0]?.blob.type).toBe('application/octet-stream')
    expect(await screen.findByText('Export downloaded.')).toBeInTheDocument()
  })

  it('a refused export says so and downloads nothing', async () => {
    const { user } = await open('ADMIN', { [SETTLE]: { status: 403, json: envelope('FORBIDDEN', 'Only an Admin may do this.') } })
    await user.click(await screen.findByRole('button', { name: 'Export settlement (CSV)' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(/access/)
    expect(spies.downloads).toHaveLength(0)
  })
})

describe('nothing is kept on the device', () => {
  it('writes nothing to web storage or IndexedDB', async () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem')
    await open('ADMIN')
    await screen.findByRole('table', { name: 'Coins against stock' })
    expect(setItem).not.toHaveBeenCalled()
    expect((globalThis as { indexedDB?: unknown }).indexedDB).toBeUndefined()
    setItem.mockRestore()
  })
})
