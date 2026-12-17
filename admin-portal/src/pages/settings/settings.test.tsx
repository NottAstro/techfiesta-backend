import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Role } from '../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { fakeAccount, fakeConfig } from '../../test/fixtures'
import { renderApp } from '../../test/render'

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const config = (version = 3, over: Record<string, number> = {}): Handler => ({ json: { ok: true, config: fakeConfig(over), version } })

async function open(routes: Record<string, Handler> = {}, cfg: Handler = config()) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': meAs('ADMIN'), 'GET /api/admin/config': cfg, ...routes })
  const user = userEvent.setup()
  renderApp('/settings')
  await screen.findByRole('heading', { name: 'Settings' })
  await screen.findByLabelText('Reason')
  return { ...fetch, user }
}

const OTP = 'One-time code validity (minutes)'
const STAFF = 'Staff inactivity timeout (minutes)'
const PARTICIPANT = 'Participant inactivity timeout (minutes)'

async function setValue(user: ReturnType<typeof userEvent.setup>, label: string, value: string) {
  const input = screen.getByLabelText(label)
  await user.clear(input)
  if (value) await user.type(input, value)
}

describe('access', () => {
  it.each(['EVENT_COORDINATOR', 'SIDEQUEST_MANAGER', 'VOLUNTEER'] as Role[])('%s sees "No access" and no request is made', async (role) => {
    installFetch({ 'GET /api/auth/me': meAs(role) })
    renderApp('/settings')
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
  })

  it('shows the server 403 without a retry', async () => {
    setCsrfCookie('tok')
    installFetch({ 'GET /api/auth/me': meAs('ADMIN'), 'GET /api/admin/config': { status: 403, json: envelope('FORBIDDEN', 'Only an Admin may do this.') } })
    renderApp('/settings')
    expect(await screen.findByRole('alert')).toHaveTextContent('Only an Admin may do this.')
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
  })
})

describe('loading', () => {
  it('shows all 24 integer settings as labelled inputs with the loaded values and the version', async () => {
    await open()
    // Slice 4.4a: redemption_hold_expiry_minutes joins the integers, 22 -> 23 (plan 4.4 LG-13). The coin expiry is a
    // date-time input and a checkbox, neither of which is a textbox, so the count is 23 settings + the reason.
    // Slice 4.4b (plan section 12): the approval threshold is one more (disabled while unset) textbox, 24 -> 25.
    // Slice 4.12a: the four redemption limits are four more textboxes, 25 -> 29.
    // Slice 4.5 (plan section 13): + the payment pending timeout, 29 -> 30.
    // Slice 4.13a: the two accommodation limits, 31 -> 33.
    // Slice 4.7b1: + the announcement email rate, 33 -> 34.
    // Slice 4.11a1b: + the Top-ups group (rate, minimum, maximum and the limiter pair), 34 -> 39.
    // Slice 4.6c1: the two team lookup limits, 39 -> 41.
    // Slice 4.9b: the three challenge settings, 41 -> 44.
    // Slice 4.15b: + the personal-data retention field, 44 -> 45.
    // Slice 4.11b2: + the stock guard margin, 45 -> 46.
    expect(screen.getAllByRole('textbox').length).toBe(46)
    expect(screen.getByLabelText(OTP)).toHaveValue('10')
    expect(screen.getByLabelText('ID document size limit (bytes)')).toHaveValue('5242880')
    expect(screen.getByText(/Version 3\./)).toBeInTheDocument()
    expect(screen.getByLabelText(OTP)).toHaveAttribute('inputmode', 'numeric')
  })
})

describe('Public site limits (slice 4.2a, review M-4)', () => {
  const LIMITS = ['Public data reads per address', 'Public image reads per address', 'Public read window (minutes)']

  it('shows the three public-read settings in their own group, with the loaded values', async () => {
    await open()
    const group = screen.getByRole('group', { name: 'Public site limits' })
    expect(within(group).getAllByRole('textbox')).toHaveLength(3)
    expect(within(group).getByLabelText(LIMITS[0] as string)).toHaveValue('6000')
    expect(within(group).getByLabelText(LIMITS[1] as string)).toHaveValue('20000')
    expect(within(group).getByLabelText(LIMITS[2] as string)).toHaveValue('1')
  })

  it('sends only the changed public keys, by their API names', async () => {
    const { user, calls } = await open({ 'PATCH /api/admin/config': config(4, { public_image_reads_per_ip: 30000, public_read_window_minutes: 2 }) })
    await setValue(user, LIMITS[1] as string, '30000')
    await setValue(user, LIMITS[2] as string, '2')
    await user.type(screen.getByLabelText('Reason'), 'fake reason')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ version: 3, reason: 'fake reason', public_image_reads_per_ip: 30000, public_read_window_minutes: 2 })
  })

  it('maps a server error on a public key onto its input', async () => {
    const { user } = await open({ 'PATCH /api/admin/config': { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { public_reads_per_ip: 'Must be between 1 and 100000.' }) } })
    await setValue(user, LIMITS[0] as string, '0')
    await user.type(screen.getByLabelText('Reason'), 'r')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    await waitFor(() => expect(screen.getByLabelText(LIMITS[0] as string)).toHaveAccessibleDescription('Must be between 1 and 100000.'))
  })
})

describe('PATCH', () => {
  it('sends only the changed keys with the loaded version and the reason, with the CSRF header', async () => {
    const { user, calls } = await open({ 'PATCH /api/admin/config': config(4, { otp_validity_minutes: 12, signups_per_ip: 8 }) })
    await setValue(user, OTP, '12')
    await setValue(user, 'Sign-ups per address', '8')
    await user.type(screen.getByLabelText('Reason'), 'fake reason')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    const patch = calls.find((c) => c.method === 'PATCH')
    expect(patch?.path).toBe('/api/admin/config')
    expect(patch?.body).toEqual({ version: 3, reason: 'fake reason', otp_validity_minutes: 12, signups_per_ip: 8 })
    expect(Object.keys(patch?.body as object).sort()).toEqual(['otp_validity_minutes', 'reason', 'signups_per_ip', 'version'])
    expect(patch?.headers.get('X-CSRFToken')).toBe('tok')
  })

  it('slice 4.6a1: the Registration group holds the unpaid hold, with its hint, and sends it as an integer', async () => {
    const { user, calls } = await open({ 'PATCH /api/admin/config': config(4, { registration_hold_minutes: 30 }) })
    const group = screen.getByRole('group', { name: 'Registration' })
    expect(within(group).getByText(/How long places stay reserved while a participant pays/)).toBeInTheDocument()
    expect(within(group).getByLabelText('Unpaid registration hold (minutes)')).toHaveValue('20')
    await setValue(user, 'Unpaid registration hold (minutes)', '30')
    await user.type(screen.getByLabelText('Reason'), 'slower payments')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    const body = calls.find((c) => c.method === 'PATCH')?.body as Record<string, unknown>
    expect(body).toEqual({ version: 3, reason: 'slower payments', registration_hold_minutes: 30 })
    expect(typeof body.registration_hold_minutes).toBe('number')
  })

  it('a value typed and then restored is not sent', async () => {
    const { user, calls } = await open({ 'PATCH /api/admin/config': config(4, { signups_per_ip: 8 }) })
    await setValue(user, OTP, '12')
    await setValue(user, OTP, '10') // back to the loaded value
    await setValue(user, 'Sign-ups per address', '8')
    await user.type(screen.getByLabelText('Reason'), 'r')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ version: 3, reason: 'r', signups_per_ip: 8 })
  })

  it('after saving, the form shows the new values and the next save uses the new version', async () => {
    let n = 0
    const { user, calls } = await open({
      'PATCH /api/admin/config': () => {
        n += 1
        return { json: { ok: true, config: fakeConfig({ otp_validity_minutes: n === 1 ? 12 : 15 }), version: 3 + n } }
      },
    })
    await setValue(user, OTP, '12')
    await user.type(screen.getByLabelText('Reason'), 'one')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    expect(await screen.findByText('Settings saved. Now at version 4.')).toBeInTheDocument()
    expect(screen.getByLabelText('Reason')).toHaveValue('')
    expect(screen.getByLabelText(OTP)).toHaveValue('12')
    await setValue(user, OTP, '15')
    await user.type(screen.getByLabelText('Reason'), 'two')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    await waitFor(() => expect(calls.filter((c) => c.method === 'PATCH')).toHaveLength(2))
    expect(calls.filter((c) => c.method === 'PATCH')[1]?.body).toEqual({ version: 4, reason: 'two', otp_validity_minutes: 15 })
  })

  it('needs a reason and at least one change before any request', async () => {
    const { user, calls } = await open()
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    expect(screen.getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
    await user.type(screen.getByLabelText('Reason'), 'r')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Change at least one setting.')
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
  })

  it.each(['', 'abc', '1.5', '1e3', '12 3'])('refuses %j as not a whole number, without a request', async (bad) => {
    const { user, calls } = await open()
    await setValue(user, OTP, bad)
    await user.type(screen.getByLabelText('Reason'), 'r')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    expect(screen.getByLabelText(OTP)).toHaveAccessibleDescription('Enter a whole number.')
    expect(screen.getByLabelText(OTP)).toHaveFocus()
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
  })

  it('shows server field errors against the matching setting', async () => {
    const { user } = await open({
      'PATCH /api/admin/config': { status: 400, json: envelope('VALIDATION_FAILED', 'The settings change is invalid.', { session_inactivity_staff_minutes: 'Must be shorter than the participant inactivity timeout.' }) },
    })
    await setValue(user, STAFF, '500')
    await user.type(screen.getByLabelText('Reason'), 'r')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    await waitFor(() => expect(screen.getByLabelText(STAFF)).toHaveAccessibleDescription('Must be shorter than the participant inactivity timeout.'))
    expect(screen.getByLabelText(PARTICIPANT)).not.toHaveAttribute('aria-invalid')
  })

  it('shows the server message when it refuses a change of nothing', async () => {
    const { user } = await open({
      'PATCH /api/admin/config': { status: 400, json: envelope('VALIDATION_FAILED', 'The request changes no setting.') },
    })
    await setValue(user, OTP, '12')
    await user.type(screen.getByLabelText('Reason'), 'r')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('The request changes no setting.')
  })

  it('409 (stale version) reloads the current values, keeps the edited fields and says what changed', async () => {
    // Slice 4.4a (plan 4.4 section 13): a 409 reload keeps the user's edits. Before, the screen discarded them.
    let gets = 0
    const { user } = await open({
      'GET /api/admin/config': () => {
        gets += 1
        return { json: { ok: true, config: fakeConfig({ otp_validity_minutes: gets === 1 ? 10 : 99, signups_per_ip: gets === 1 ? 5 : 7 }), version: gets === 1 ? 3 : 5 } }
      },
      'PATCH /api/admin/config': { status: 409, json: envelope('VALIDATION_FAILED', 'The configuration has changed since you loaded it. Reload it and try again.', { version: 'The current version is 5.' }) },
    })
    await setValue(user, OTP, '12')
    await user.type(screen.getByLabelText('Reason'), 'r')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Changed by someone else')
    expect(alert).toHaveTextContent('your edits are kept')
    expect(alert).toHaveTextContent('Sign-ups per address') // changed elsewhere
    expect(alert).not.toHaveTextContent('The current version is 5.') // one message, not two
    await waitFor(() => expect(screen.getByText(/Version 5\./)).toBeInTheDocument())
    expect(screen.getByLabelText(OTP)).toHaveValue('12') // edited here: kept
    expect(screen.getByLabelText('Sign-ups per address')).toHaveValue('7') // not edited: adopts the current value
    expect(screen.queryByRole('button', { name: 'Reload' })).not.toBeInTheDocument()
  })

  it('shows the 429 countdown and disables saving', async () => {
    const { user } = await open({
      'PATCH /api/admin/config': { status: 429, json: envelope('RATE_LIMITED', 'Slow down.'), headers: { 'Retry-After': '20' } },
    })
    await setValue(user, OTP, '12')
    await user.type(screen.getByLabelText('Reason'), 'r')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    expect(await screen.findByText(/You can try again in 20 seconds/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save settings' })).toBeDisabled()
  })
})

describe('personal data retention floor', () => {
  it('refuses fewer than 180 days without sending, and names the field', async () => {
    const { user, calls } = await open()
    await setValue(user, 'Keep personal data for (days after the close-out)', '179')
    await user.type(screen.getByLabelText('Reason'), 'r')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    expect(screen.getByLabelText('Keep personal data for (days after the close-out)')).toHaveAccessibleDescription(/from 180 to 3,650/)
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
  })
})
