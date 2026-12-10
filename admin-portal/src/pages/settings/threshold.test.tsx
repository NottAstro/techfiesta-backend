import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { fakeAccount, fakeConfig } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// Slice 4.4b (plan 3.4, 12): the Coin Manager approval threshold in the Settings "Coins" group.

const THRESHOLD = 'Approval threshold (coins)'
const config = (version: number, over: Record<string, number | string | null> = {}): Handler => ({ json: { ok: true, config: fakeConfig(over), version } })

async function open(routes: Record<string, Handler> = {}, cfg: Handler = config(3)) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': { json: { ok: true, account: fakeAccount({ role: 'ADMIN' }) } }, 'GET /api/admin/config': cfg, ...routes })
  const user = userEvent.setup()
  renderApp('/settings')
  await screen.findByLabelText('Reason')
  return { ...fetch, user }
}
const patchOf = (calls: Array<{ method: string; body?: unknown }>) => calls.find((c) => c.method === 'PATCH')?.body

describe('the approval threshold', () => {
  it('while unset it says every Coin Manager adjustment waits for Admin approval', async () => {
    await open()
    expect(screen.getByLabelText(THRESHOLD)).toBeDisabled()
    expect(screen.getByLabelText('No threshold')).toBeChecked()
    expect(screen.getByText('No approval threshold is set: every Coin Manager adjustment waits for Admin approval.')).toBeInTheDocument()
  })

  it('sets a threshold: PATCH carries only that key as a number', async () => {
    const { user, calls } = await open({ 'PATCH /api/admin/config': config(4, { manual_adjustment_approval_threshold: 100 }) })
    await user.click(screen.getByLabelText('No threshold'))
    await user.type(screen.getByLabelText(THRESHOLD), '100')
    await user.type(screen.getByLabelText('Reason'), 'fake reason')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    await waitFor(() => expect(patchOf(calls)).toEqual({ version: 3, reason: 'fake reason', manual_adjustment_approval_threshold: 100 }))
  })

  it('accepts 0, and "No threshold" on a set value sends null', async () => {
    const { user, calls } = await open({ 'PATCH /api/admin/config': config(4) }, config(3, { manual_adjustment_approval_threshold: 0 }))
    expect(screen.getByLabelText(THRESHOLD)).toHaveValue('0')
    await user.click(screen.getByLabelText('No threshold'))
    await user.type(screen.getByLabelText('Reason'), 'fake reason')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    await waitFor(() => expect(patchOf(calls)).toEqual({ version: 3, reason: 'fake reason', manual_adjustment_approval_threshold: null }))
  })

  it('refuses a negative or too large number locally', async () => {
    const { user, calls } = await open({}, config(3, { manual_adjustment_approval_threshold: 5 }))
    await user.clear(screen.getByLabelText(THRESHOLD))
    await user.type(screen.getByLabelText(THRESHOLD), '1000000001')
    await user.type(screen.getByLabelText('Reason'), 'fake reason')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    expect(await screen.findByText(/Enter a whole number from 0 to 1,000,000,000/)).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
  })
})
