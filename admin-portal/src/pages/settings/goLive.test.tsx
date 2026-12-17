import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { fakeAccount, fakeConfig } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// ED-C32: the challenge go-live marker in the "Challenges" group of the Settings screen.

const FIELD = 'Challenges live since'
const NOT_SET = 'Not set (challenges not live)'
const WARNING = 'Challenges are not live: no challenge is issued to anyone.'
const SET = '2099-02-18T09:00:00+05:30'

const config = (version = 3, live: string | null = null): Handler => ({ json: { ok: true, config: fakeConfig({ challenges_live_since: live }), version } })

async function open(routes: Record<string, Handler> = {}, cfg: Handler = config()) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': { json: { ok: true, account: fakeAccount({ role: 'ADMIN' }) } }, 'GET /api/admin/config': cfg, ...routes })
  const user = userEvent.setup()
  renderApp('/settings')
  await screen.findByRole('heading', { name: 'Settings' })
  await screen.findByLabelText('Reason')
  return { ...fetch, user }
}

const setMoment = (value: string) => fireEvent.change(screen.getByLabelText(FIELD), { target: { value } })
const patches = (calls: Array<{ method: string; body?: unknown }>) => calls.filter((c) => c.method === 'PATCH')

async function save(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText('Reason'), 'fake reason')
  await user.click(screen.getByRole('button', { name: 'Save settings' }))
}

describe('the challenge go-live marker', () => {
  it('unset: says what that means, with the field disabled', async () => {
    await open()
    const group = screen.getByRole('group', { name: 'Challenges' })
    expect(within(group).getByLabelText(NOT_SET)).toBeChecked()
    expect(within(group).getByLabelText(FIELD)).toBeDisabled()
    expect(within(group).getByText(WARNING).closest('[role="status"]')).not.toBeNull()
    expect(within(group).getByLabelText(FIELD)).toHaveAccessibleDescription(/While not set, no challenge is issued\./)
    expect(within(group).getByLabelText(FIELD)).toHaveAccessibleDescription(/cannot be set more than 5 minutes in the past/)
  })

  it('shows a saved instant in IST whatever offset it arrives with', async () => {
    await open({}, config(3, '2099-02-18T03:30:00+00:00'))
    expect(screen.getByLabelText(FIELD)).toHaveValue('2099-02-18T09:00')
    expect(screen.getByLabelText(FIELD)).toHaveAccessibleDescription(/India Standard Time \(UTC\+05:30\).*Saved: .*9:00:00.* IST/)
    expect(screen.queryByText(WARNING)).not.toBeInTheDocument()
  })

  it('asks before setting it, sends nothing on Cancel, then sends it with the +05:30 offset', async () => {
    const { user, calls } = await open({ 'PATCH /api/admin/config': config(4, SET) })
    await user.click(screen.getByLabelText(NOT_SET))
    setMoment('2099-02-18T09:00')
    await save(user)
    let dialog = await screen.findByRole('dialog', { name: 'Set the challenge go-live time?' })
    expect(dialog).toHaveTextContent('IST')
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(patches(calls)).toHaveLength(0)
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    dialog = await screen.findByRole('dialog', { name: 'Set the challenge go-live time?' })
    await user.click(within(dialog).getByRole('button', { name: 'Save and set go-live' }))
    await waitFor(() => expect(patches(calls)).toHaveLength(1))
    expect(patches(calls)[0]?.body).toEqual({ version: 3, reason: 'fake reason', challenges_live_since: SET })
    expect(await screen.findByText('Settings saved. Now at version 4.')).toBeInTheDocument()
  })

  it('asks before clearing it, then sends null', async () => {
    const { user, calls } = await open({ 'PATCH /api/admin/config': config(4, null) }, config(3, SET))
    await user.click(screen.getByLabelText(NOT_SET))
    await save(user)
    const dialog = await screen.findByRole('dialog', { name: 'Clear the challenge go-live time?' })
    expect(patches(calls)).toHaveLength(0)
    await user.click(within(dialog).getByRole('button', { name: 'Save and clear go-live' }))
    await waitFor(() => expect(patches(calls)).toHaveLength(1))
    expect(patches(calls)[0]?.body).toEqual({ version: 3, reason: 'fake reason', challenges_live_since: null })
    expect(await screen.findByText(WARNING)).toBeInTheDocument()
  })

  it('shows the server refusal of a past time on the field', async () => {
    const message = 'Must not be in the past: earlier approvals get no challenge.'
    const { user } = await open({ 'PATCH /api/admin/config': { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { challenges_live_since: message }) } })
    await user.click(screen.getByLabelText(NOT_SET))
    setMoment('2020-01-01T09:00')
    await save(user)
    await user.click(await screen.findByRole('button', { name: 'Save and set go-live' }))
    await waitFor(() => expect(screen.getByLabelText(FIELD)).toHaveAccessibleDescription(new RegExp(message)))
    expect(screen.getByLabelText(FIELD)).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByLabelText(FIELD)).toHaveValue('2020-01-01T09:00')
  })

  it('is not sent, and nothing is asked, when only another setting changes', async () => {
    const { user, calls } = await open({ 'PATCH /api/admin/config': config(4, SET) }, config(3, SET))
    const input = screen.getByLabelText('Challenge reminder before the deadline (minutes)')
    await user.clear(input)
    await user.type(input, '45')
    await save(user)
    await waitFor(() => expect(patches(calls)).toHaveLength(1))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(patches(calls)[0]?.body).toEqual({ version: 3, reason: 'fake reason', challenge_reminder_minutes: 45 })
  })

  it('refuses an empty date-time without Not set, with no request', async () => {
    const { user, calls } = await open()
    await user.click(screen.getByLabelText(NOT_SET))
    await save(user)
    expect(screen.getByLabelText(FIELD)).toHaveAccessibleDescription(/Enter a date and time, or choose Not set\./)
    expect(patches(calls)).toHaveLength(0)
  })
})
