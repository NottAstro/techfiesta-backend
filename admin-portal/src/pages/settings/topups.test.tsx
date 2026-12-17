import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { fakeAccount, fakeConfig } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// Slice 4.11a1b (plan 4.11a TU-4, TU-6, TU-15, section 14): the Settings "Top-ups" group. Fake values only.

const RATE = 'Coins per rupee'
const MIN = 'Minimum top-up (rupees)'
const MAX = 'Maximum total per participant (rupees)'
const STARTS = 'Top-up starts per participant'
const WINDOW = 'Top-up start window (minutes)'
const CLOSED = 'Top-ups are closed.'
const config = (version: number, over: Record<string, number | string | boolean | null> = {}): Handler => ({ json: { ok: true, config: fakeConfig(over), version } })

async function open(routes: Record<string, Handler> = {}, cfg: Handler = config(3)) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': { json: { ok: true, account: fakeAccount({ role: 'ADMIN' }) } }, 'GET /api/admin/config': cfg, ...routes })
  const user = userEvent.setup()
  renderApp('/settings')
  await screen.findByLabelText('Reason')
  return { ...fetch, user }
}
const patchOf = (calls: Array<{ method: string; body?: unknown }>) => calls.find((c) => c.method === 'PATCH')?.body
async function type(user: ReturnType<typeof userEvent.setup>, label: string, value: string) {
  const input = screen.getByLabelText(label)
  await user.clear(input)
  if (value) await user.type(input, value)
}
async function save(user: ReturnType<typeof userEvent.setup>, reason = 'fake reason') {
  await user.type(screen.getByLabelText('Reason'), reason)
  await user.click(screen.getByRole('button', { name: 'Save settings' }))
}

describe('the Top-ups group', () => {
  it('while the rate is unset it shows empty inputs, the help text and "Top-ups are closed."', async () => {
    await open()
    expect(screen.getByLabelText(RATE)).toHaveValue('')
    expect(screen.getByLabelText(MIN)).toHaveValue('')
    expect(screen.getByLabelText(MAX)).toHaveValue('')
    expect(screen.getByLabelText(STARTS)).toHaveValue('10')
    expect(screen.getByLabelText(WINDOW)).toHaveValue('60')
    expect(screen.getByText(CLOSED)).toBeInTheDocument()
    expect(screen.getByLabelText(RATE)).toHaveAccessibleDescription(/refused until this is set \(FR-TOP-3\)\. Changing it does not revalue coins already issued\./)
    expect(screen.getByLabelText(MAX)).toHaveAccessibleDescription(/limits fraud exposure and the coin float\./)
  })

  it('shows the stored paise as whole rupees and hides the warning once a rate is set', async () => {
    await open({}, config(3, { topup_coins_per_rupee: 10, topup_min_amount_paise: 10000, topup_max_total_paise: 500000 }))
    expect(screen.getByLabelText(RATE)).toHaveValue('10')
    expect(screen.getByLabelText(MIN)).toHaveValue('100')
    expect(screen.getByLabelText(MAX)).toHaveValue('5000')
    expect(screen.queryByText(CLOSED)).not.toBeInTheDocument()
  })

  it('sends the exact PATCH body: the rate, rupees as paise, and only what changed', async () => {
    const { user, calls } = await open({ 'PATCH /api/admin/config': config(4) })
    await type(user, RATE, '10')
    await type(user, MIN, '100')
    await type(user, MAX, '5000')
    await save(user)
    await waitFor(() => expect(patchOf(calls)).toEqual({ version: 3, reason: 'fake reason', topup_coins_per_rupee: 10, topup_min_amount_paise: 10000, topup_max_total_paise: 500000 }))
  })

  it('an emptied value on a set field sends null; the limiter pair is sent as numbers', async () => {
    const { user, calls } = await open({ 'PATCH /api/admin/config': config(4) }, config(3, { topup_coins_per_rupee: 10, topup_min_amount_paise: 10000, topup_max_total_paise: 500000 }))
    await type(user, RATE, '')
    await type(user, MAX, '')
    await type(user, STARTS, '5')
    await type(user, WINDOW, '30')
    await save(user)
    await waitFor(() => expect(patchOf(calls)).toEqual({ version: 3, reason: 'fake reason', topup_coins_per_rupee: null, topup_max_total_paise: null, topup_initiations_per_participant: 5, topup_initiation_window_minutes: 30 }))
  })

  it.each([
    [MIN, '10.50', /Enter whole rupees/],
    [MAX, '1e3', /Enter whole rupees/],
    [MIN, '0', /Enter whole rupees/],
    [RATE, '1.5', /Enter a whole number from 1 to 10,000/],
    [RATE, '0', /Enter a whole number from 1 to 10,000/],
    [RATE, '10001', /Enter a whole number from 1 to 10,000/],
  ])('refuses %s = "%s" client-side and sends nothing', async (label, value, message) => {
    const { user, calls } = await open()
    await type(user, label, value)
    await save(user)
    expect(await screen.findByText(message)).toBeInTheDocument()
    expect(screen.getByLabelText(label)).toHaveAttribute('aria-invalid', 'true')
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
  })

  it('maps server errors onto the top-up fields', async () => {
    const { user } = await open({
      'PATCH /api/admin/config': {
        status: 400,
        json: envelope('VALIDATION_FAILED', 'Invalid.', { topup_min_amount_paise: 'Must not be more than the maximum total per participant.', topup_coins_per_rupee: 'Must be from 1 to 10000, or null.' }),
      },
    })
    await type(user, RATE, '10')
    await type(user, MIN, '900')
    await type(user, MAX, '100')
    await save(user)
    await waitFor(() => expect(screen.getByLabelText(MIN)).toHaveAccessibleDescription(/Must not be more than the maximum total per participant\./))
    expect(screen.getByLabelText(RATE)).toHaveAccessibleDescription(/Must be from 1 to 10000, or null\./)
  })

  it('a 409 reload keeps the edited top-up fields, adopts the rest and names what changed', async () => {
    let gets = 0
    const { user } = await open({
      'GET /api/admin/config': () => {
        gets += 1
        return { json: { ok: true, config: fakeConfig({ topup_coins_per_rupee: gets === 1 ? null : 12, topup_max_total_paise: gets === 1 ? null : 200000 }), version: gets === 1 ? 3 : 5 } }
      },
      'PATCH /api/admin/config': { status: 409, json: envelope('VALIDATION_FAILED', 'The configuration has changed since you loaded it. Reload it and try again.', { version: 'The current version is 5.' }) },
    })
    await type(user, MAX, '700')
    await save(user)
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('your edits are kept')
    expect(alert).toHaveTextContent('Coins per rupee')
    await waitFor(() => expect(screen.getByText(/Version 5\./)).toBeInTheDocument())
    expect(screen.getByLabelText(MAX)).toHaveValue('700') // edited here: kept
    expect(screen.getByLabelText(RATE)).toHaveValue('12') // not edited here: adopts the new rate
    expect(screen.queryByText(CLOSED)).not.toBeInTheDocument()
  })
})

// Slice 4.11b2 (FR-TOP-6c): the manual close keeps the rate.
describe('closing top-ups by hand', () => {
  const CLOSE = 'Close top-ups'
  const priced = { topup_coins_per_rupee: 10 }

  it('sends only the switch and the reason, and warns that top-ups are closed', async () => {
    const { user, calls } = await open({ 'PATCH /api/admin/config': config(4) }, config(3, priced))
    expect(screen.getByLabelText(CLOSE)).not.toBeChecked()
    expect(screen.getByLabelText(CLOSE)).toHaveAccessibleDescription(/the rate is kept \(FR-TOP-6c\)/)
    await user.click(screen.getByLabelText(CLOSE))
    expect(screen.getByText(CLOSED)).toBeInTheDocument()
    expect(screen.getByLabelText(RATE)).toHaveValue('10')
    await save(user)
    await waitFor(() => expect(patchOf(calls)).toEqual({ version: 3, reason: 'fake reason', topup_closed: true }))
  })

  it('shows a stored close and reopens with false', async () => {
    const stored = { json: { ok: true, config: fakeConfig({ ...priced, topup_closed: true }), version: 3 } }
    const { user, calls } = await open({ 'PATCH /api/admin/config': config(4) }, stored)
    expect(screen.getByLabelText(CLOSE)).toBeChecked()
    expect(screen.getByText(CLOSED)).toBeInTheDocument()
    await user.click(screen.getByLabelText(CLOSE))
    expect(screen.queryByText(CLOSED)).not.toBeInTheDocument()
    await save(user)
    await waitFor(() => expect(patchOf(calls)).toEqual({ version: 3, reason: 'fake reason', topup_closed: false }))
  })

  it('needs a reason before anything is sent', async () => {
    const { user, calls } = await open({}, config(3, priced))
    await user.click(screen.getByLabelText(CLOSE))
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    expect(await screen.findByText('A reason is required.')).toBeInTheDocument()
    expect(patchOf(calls)).toBeUndefined()
  })
})

// Slice 4.11b2 (FR-TOP-6b): the stock guard. Blank is off; no value is suggested. Fake values only.
describe('the stock guard', () => {
  const MARGIN = 'Stock guard margin (coins)'
  const OFF = 'The stock guard is off.'
  const STATUS = 'GET /api/admin/topups/availability'
  const status = (closed_reason: string | null): Handler => ({ json: { ok: true, topups: { open: closed_reason === null, closed_reason, stock_guard: { margin_coins: 400, spendable_coins: 1000, stock_value_coins: 600 } } } })
  const on = (version: number) => config(version, { topup_coins_per_rupee: 10, topup_stock_guard_margin_coins: 400 })

  it('is blank and clearly off by default, and asks for no figures', async () => {
    const { calls } = await open()
    expect(screen.getByLabelText(MARGIN)).toHaveValue('')
    expect(screen.getByLabelText(MARGIN)).not.toHaveAttribute('placeholder')
    expect(screen.getByText(OFF)).toBeInTheDocument()
    expect(calls.some((c) => c.path === '/api/admin/topups/availability')).toBe(false)
  })

  it('sends a typed margin as a number, 0 included', async () => {
    const { user, calls } = await open({ 'PATCH /api/admin/config': config(4) })
    await type(user, MARGIN, '0')
    await save(user)
    await waitFor(() => expect(patchOf(calls)).toEqual({ version: 3, reason: 'fake reason', topup_stock_guard_margin_coins: 0 }))
  })

  it('an emptied margin sends null, switching the guard off', async () => {
    const { user, calls } = await open({ 'PATCH /api/admin/config': config(4), [STATUS]: status(null) }, on(3))
    expect(screen.queryByText(OFF)).not.toBeInTheDocument()
    await type(user, MARGIN, '')
    await save(user)
    await waitFor(() => expect(patchOf(calls)).toEqual({ version: 3, reason: 'fake reason', topup_stock_guard_margin_coins: null }))
    expect(await screen.findByText(OFF)).toBeInTheDocument()
  })

  it('refuses a margin that is not a whole number of coins before sending', async () => {
    const { user, calls } = await open()
    await type(user, MARGIN, '1.5')
    await save(user)
    expect(await screen.findByText('Enter a whole number of coins from 0 to 1,000,000,000, or leave it empty.')).toBeInTheDocument()
    expect(patchOf(calls)).toBeUndefined()
  })

  it('tells the Admin that the guard has closed top-ups, with the figures', async () => {
    await open({ [STATUS]: status('STOCK_GUARD') }, on(3))
    expect(await screen.findByText(/The stock guard has closed top-ups\./)).toHaveTextContent('1000 spendable coins against 600 coins of stock')
  })

  it('says when the guard is on and has not closed top-ups', async () => {
    await open({ [STATUS]: status(null) }, on(3))
    expect(await screen.findByText(/The stock guard is on and has not closed top-ups\./)).toBeInTheDocument()
  })
})

