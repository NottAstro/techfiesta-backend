import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Role } from '../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { fakeAccount, fakeConfig } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// Slice 4.4a (plan 4.4 section 13): the "Coins" group of the Settings screen.

const WARNING = 'No coin expiry is set: coins stay spendable indefinitely. Set one to stop spending at a chosen moment (FR-TOP-19b).'
const EXPIRY = 'Coin expiry'
const HOLD = 'Redemption hold expiry (minutes)'
const PAST = '2020-06-01T09:00:00+05:30'
const FUTURE = '2099-03-01T22:00:00+05:30'

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const config = (version = 3, over: Record<string, number | string | null> = {}): Handler => ({ json: { ok: true, config: fakeConfig(over), version } })

async function open(routes: Record<string, Handler> = {}, cfg: Handler = config()) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': meAs('ADMIN'), 'GET /api/admin/config': cfg, ...routes })
  const user = userEvent.setup()
  renderApp('/settings')
  await screen.findByRole('heading', { name: 'Settings' })
  await screen.findByLabelText('Reason')
  return { ...fetch, user }
}

// jsdom does not model the date-time picker, so its value is set directly (a wall-clock time in IST).
const setExpiry = (value: string) => fireEvent.change(screen.getByLabelText(EXPIRY), { target: { value } })
const patchOf = (calls: Array<{ method: string; body?: unknown }>) => calls.find((c) => c.method === 'PATCH')?.body

async function save(user: ReturnType<typeof userEvent.setup>, reason = 'fake reason') {
  await user.type(screen.getByLabelText('Reason'), reason)
  await user.click(screen.getByRole('button', { name: 'Save settings' }))
}

describe('the Coins group', () => {
  it('holds the expiry date-time, its No expiry choice and the hold minutes, in IST with the offset', async () => {
    await open({}, config(3, { coin_expiry_at: '2099-02-21T22:00:00+05:30', redemption_hold_expiry_minutes: 10 }))
    const group = screen.getByRole('group', { name: 'Coins' })
    expect(within(group).getByLabelText(EXPIRY)).toHaveValue('2099-02-21T22:00')
    expect(within(group).getByLabelText(EXPIRY)).toHaveAttribute('type', 'datetime-local')
    expect(within(group).getByLabelText(EXPIRY)).toHaveAccessibleDescription(/India Standard Time \(UTC\+05:30\)/)
    expect(within(group).getByLabelText(EXPIRY)).toHaveAccessibleDescription(/\(2099-02-21T22:00:00\+05:30\)/)
    expect(within(group).getByLabelText('No expiry')).not.toBeChecked()
    expect(within(group).getByLabelText(HOLD)).toHaveValue('10')
    expect(within(group).getByLabelText(HOLD)).toHaveAttribute('inputmode', 'numeric')
  })

  it('shows a stored instant in IST whatever offset it arrives with', async () => {
    await open({}, config(3, { coin_expiry_at: '2099-02-21T16:30:00+00:00' }))
    expect(screen.getByLabelText(EXPIRY)).toHaveValue('2099-02-21T22:00')
  })

  it('adds no navigation item', async () => {
    await open()
    expect(within(screen.getByRole('navigation', { name: 'Settings sections' })).queryByText(/coin/i)).not.toBeInTheDocument()
  })
})

describe('the no-expiry warning', () => {
  it('at-top-11b: shows only while the expiry is null', async () => {
    const { user } = await open() // null
    const group = screen.getByRole('group', { name: 'Coins' })
    expect(within(group).getByText(WARNING)).toBeInTheDocument()
    expect(within(group).getByLabelText('No expiry')).toBeChecked()
    expect(within(group).getByLabelText(EXPIRY)).toBeDisabled()
    // Choosing a moment removes it ...
    await user.click(within(group).getByLabelText('No expiry'))
    expect(screen.queryByText(WARNING)).not.toBeInTheDocument()
    // ... and choosing No expiry again brings it back.
    await user.click(within(group).getByLabelText('No expiry'))
    expect(screen.getByText(WARNING)).toBeInTheDocument()
  })

  it('at-top-11b: is absent when an expiry is set', async () => {
    await open({}, config(3, { coin_expiry_at: FUTURE }))
    expect(screen.queryByText(WARNING)).not.toBeInTheDocument()
  })

  it('is announced through a live status region', async () => {
    await open()
    expect(screen.getByText(WARNING).closest('[role="status"]')).not.toBeNull()
  })
})

describe('the closed notice', () => {
  it('says "Coin spending is closed" while the saved expiry is in the past', async () => {
    await open({}, config(3, { coin_expiry_at: PAST }))
    expect(screen.getByText('Coin spending is closed')).toBeInTheDocument()
    expect(screen.queryByText(WARNING)).not.toBeInTheDocument()
  })

  it('is absent for a future expiry and for none', async () => {
    await open({}, config(3, { coin_expiry_at: FUTURE }))
    expect(screen.queryByText('Coin spending is closed')).not.toBeInTheDocument()
  })

  it('is absent when there is no expiry', async () => {
    await open()
    expect(screen.queryByText('Coin spending is closed')).not.toBeInTheDocument()
  })
})

describe('saving a past instant', () => {
  it('asks "Spending closes immediately" first and sends nothing until it is confirmed', async () => {
    const { user, calls } = await open({ 'PATCH /api/admin/config': config(4, { coin_expiry_at: PAST }) })
    await user.click(screen.getByLabelText('No expiry'))
    setExpiry('2020-06-01T09:00')
    await save(user)
    const dialog = await screen.findByRole('dialog', { name: 'Spending closes immediately' })
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
    await user.click(within(dialog).getByRole('button', { name: 'Save and close spending' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(patchOf(calls)).toEqual({ version: 3, reason: 'fake reason', coin_expiry_at: PAST })
    expect(await screen.findByText('Settings saved. Now at version 4.')).toBeInTheDocument()
    expect(screen.getByText('Coin spending is closed')).toBeInTheDocument()
  })

  it('sends nothing when the confirmation is cancelled, and keeps the edit', async () => {
    const { user, calls } = await open()
    await user.click(screen.getByLabelText('No expiry'))
    setExpiry('2020-06-01T09:00')
    await save(user)
    const dialog = await screen.findByRole('dialog', { name: 'Spending closes immediately' })
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
    expect(screen.getByLabelText(EXPIRY)).toHaveValue('2020-06-01T09:00')
  })

  it('does not ask for a future instant, and sends it with the +05:30 offset', async () => {
    const { user, calls } = await open({ 'PATCH /api/admin/config': config(4, { coin_expiry_at: FUTURE }) })
    await user.click(screen.getByLabelText('No expiry'))
    setExpiry('2099-03-01T22:00')
    await save(user)
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(patchOf(calls)).toEqual({ version: 3, reason: 'fake reason', coin_expiry_at: FUTURE })
  })

  it('does not ask when clearing an expiry that is already past', async () => {
    const { user, calls } = await open({ 'PATCH /api/admin/config': config(4, { coin_expiry_at: null }) }, config(3, { coin_expiry_at: PAST }))
    await user.click(screen.getByLabelText('No expiry'))
    await save(user)
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })
})

describe('PATCH bodies', () => {
  it('"No expiry" on a set expiry sends coin_expiry_at: null and nothing else changed', async () => {
    const { user, calls } = await open({ 'PATCH /api/admin/config': config(4, { coin_expiry_at: null }) }, config(3, { coin_expiry_at: FUTURE }))
    await user.click(screen.getByLabelText('No expiry'))
    await save(user)
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    const body = patchOf(calls)
    expect(body).toEqual({ version: 3, reason: 'fake reason', coin_expiry_at: null })
    expect(Object.keys(body as object).sort()).toEqual(['coin_expiry_at', 'reason', 'version'])
  })

  it('the hold minutes go as a JSON integer, alone', async () => {
    const { user, calls } = await open({ 'PATCH /api/admin/config': config(4, { redemption_hold_expiry_minutes: 15 }) })
    const input = screen.getByLabelText(HOLD)
    await user.clear(input)
    await user.type(input, '15')
    await save(user)
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(patchOf(calls)).toEqual({ version: 3, reason: 'fake reason', redemption_hold_expiry_minutes: 15 })
    expect(typeof (patchOf(calls) as Record<string, unknown>).redemption_hold_expiry_minutes).toBe('number')
  })

  it('an unchanged expiry is not sent', async () => {
    const { user, calls } = await open({ 'PATCH /api/admin/config': config(4, { redemption_hold_expiry_minutes: 12 }) }, config(3, { coin_expiry_at: FUTURE }))
    const input = screen.getByLabelText(HOLD)
    await user.clear(input)
    await user.type(input, '12')
    await save(user)
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(patchOf(calls)).toEqual({ version: 3, reason: 'fake reason', redemption_hold_expiry_minutes: 12 })
  })

  it('refuses an empty date-time without No expiry, with no request', async () => {
    const { user, calls } = await open()
    await user.click(screen.getByLabelText('No expiry'))
    await save(user)
    expect(screen.getByLabelText(EXPIRY)).toHaveAccessibleDescription(/Enter a date and time, or choose No expiry\./)
    expect(screen.getByLabelText(EXPIRY)).toHaveFocus()
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
  })
})

describe('server answers', () => {
  it('maps field errors onto the coin inputs', async () => {
    const { user } = await open({
      'PATCH /api/admin/config': {
        status: 400,
        json: envelope('VALIDATION_FAILED', 'Invalid.', { coin_expiry_at: 'Must be between 2000-01-01 and 2100-01-01.', redemption_hold_expiry_minutes: 'Must be between 1 and 525600.' }),
      },
    })
    await user.click(screen.getByLabelText('No expiry'))
    setExpiry('2099-03-01T22:00')
    const hold = screen.getByLabelText(HOLD)
    await user.clear(hold)
    await user.type(hold, '0')
    await save(user)
    await waitFor(() => expect(screen.getByLabelText(HOLD)).toHaveAccessibleDescription('Must be between 1 and 525600.'))
    expect(screen.getByLabelText(EXPIRY)).toHaveAccessibleDescription(/Must be between 2000-01-01 and 2100-01-01\./)
    expect(screen.getByLabelText('Reason')).not.toHaveAttribute('aria-invalid')
  })

  it('a 409 reload keeps the edited coin fields and adopts the rest', async () => {
    let gets = 0
    const { user } = await open({
      'GET /api/admin/config': () => {
        gets += 1
        return { json: { ok: true, config: fakeConfig({ coin_expiry_at: gets === 1 ? null : FUTURE, redemption_hold_expiry_minutes: gets === 1 ? 10 : 30 }), version: gets === 1 ? 3 : 5 } }
      },
      'PATCH /api/admin/config': { status: 409, json: envelope('VALIDATION_FAILED', 'The configuration has changed since you loaded it. Reload it and try again.', { version: 'The current version is 5.' }) },
    })
    const hold = screen.getByLabelText(HOLD)
    await user.clear(hold)
    await user.type(hold, '20')
    await save(user)
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('your edits are kept')
    expect(alert).toHaveTextContent('Coin expiry') // someone else set it
    expect(alert).toHaveTextContent('Redemption hold expiry (minutes)') // and someone else changed this one too
    await waitFor(() => expect(screen.getByText(/Version 5\./)).toBeInTheDocument())
    expect(screen.getByLabelText(HOLD)).toHaveValue('20') // edited here: kept
    expect(screen.getByLabelText('No expiry')).not.toBeChecked() // not edited here: adopts the new expiry
    expect(screen.getByLabelText(EXPIRY)).toHaveValue('2099-03-01T22:00')
  })
})
