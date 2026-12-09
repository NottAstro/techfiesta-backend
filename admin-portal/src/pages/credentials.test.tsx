import { render, screen, waitFor } from '@testing-library/react'
import { StrictMode, useLayoutEffect } from 'react'
import userEvent from '@testing-library/user-event'
import { BrowserRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import { App } from '../App'
import { AuthProvider } from '../auth/AuthProvider'
import { envelope, installFetch, setCsrfCookie } from '../test/fetchMock'
import type { Handler } from '../test/fetchMock'
import { fakeAccount, FAKE_PASSWORD } from '../test/fixtures'
import { renderApp } from '../test/render'

const anonymousMe: Handler = { status: 401, json: envelope('AUTHENTICATION_REQUIRED') }
const NEW_PASSWORD = 'fake-new-password-1'
const posts = (calls: Array<{ method: string; path: string }>) =>
  calls.filter((c) => c.method === 'POST').map((c) => c.path)

async function fill(user: ReturnType<typeof userEvent.setup>, label: string | RegExp, value: string) {
  await user.type(await screen.findByLabelText(label), value)
}

/** Records the address bar and the fetch count in its own layout effect. It is a sibling after <App/>, so its
 *  layout effect runs after App's. If App's scrub were moved out of a layout effect, the recorded URL would
 *  still carry the token. */
function makeSpy(fetchCount: () => number) {
  const seen: Array<{ href: string; fetches: number }> = []
  function Spy() {
    useLayoutEffect(() => {
      seen.push({ href: window.location.href, fetches: fetchCount() })
    })
    return null
  }
  return { seen, Spy }
}

describe('setup token scrub is mutation-proof', () => {
  it.each([
    ['/setup-password?token=fake-mut-token', false],
    ['/setup-password/?token=fake-mut-token', false],
    ['/Setup-Password?token=fake-mut-token', false],
    ['/SETUP-PASSWORD/?token=fake-mut-token#x', false],
    ['/setup-password?token=fake-mut-token', true],
  ])('%s (StrictMode: %s)', async (url, strict) => {
    const { fetchStub } = installFetch({ 'GET /api/auth/me': anonymousMe })
    window.history.pushState({}, '', url)
    const { seen, Spy } = makeSpy(() => fetchStub.mock.calls.length)
    const tree = (
      <BrowserRouter>
        <AuthProvider>
          <App />
          <Spy />
        </AuthProvider>
      </BrowserRouter>
    )
    render(strict ? <StrictMode>{tree}</StrictMode> : tree)
    // At every layout-effect commit the URL was already clean, and /me had not run yet at the first one.
    expect(seen.length).toBeGreaterThan(0)
    expect(seen.every((entry) => !entry.href.includes('fake-mut-token'))).toBe(true)
    expect(seen[0]?.fetches).toBe(0)
    expect(window.location.href).not.toContain('fake-mut-token')
    await screen.findByRole('heading', { name: 'Set your password' })
    // The token still reached the page: the form (not the invalid-link message) is shown.
    expect(screen.getByLabelText('New password')).toBeInTheDocument()
    window.history.pushState({}, '', '/')
  })
})

describe('setup password', () => {
  const route = 'POST /api/auth/password/setup'

  it('scrubs the token from the URL before anything else renders, and posts it from state', async () => {
    setCsrfCookie('tok')
    const { calls } = installFetch({ 'GET /api/auth/me': anonymousMe, [route]: {} })
    const user = userEvent.setup()
    renderApp('/setup-password?token=fake-setup-token')
    // Synchronously after the first render commit: the URL no longer carries the token.
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent(/^\/setup-password$/))
    await fill(user, 'New password', NEW_PASSWORD)
    await fill(user, 'Confirm new password', NEW_PASSWORD)
    await user.click(screen.getByRole('button', { name: 'Set password' }))
    expect(await screen.findByRole('heading', { name: 'Password set' })).toBeInTheDocument()
    const post = calls.find((c) => c.path === '/api/auth/password/setup')
    expect(post?.body).toEqual({
      setup_token: 'fake-setup-token',
      new_password: NEW_PASSWORD,
      new_password_confirm: NEW_PASSWORD,
    })
    expect(screen.getByRole('link', { name: 'Go to sign in' })).toHaveAttribute('href', '/login')
    // No automatic sign-in (I-11): no login request, no second /me.
    expect(calls.map((c) => c.path)).not.toContain('/api/auth/login')
    expect(calls.filter((c) => c.path === '/api/auth/me')).toHaveLength(1)
  })

  it('scrubs the token from the real browser URL too', async () => {
    installFetch({ 'GET /api/auth/me': anonymousMe })
    window.history.pushState({}, '', '/setup-password?token=fake-browser-token#frag')
    render(
      <BrowserRouter>
        <AuthProvider>
          <App />
        </AuthProvider>
      </BrowserRouter>,
    )
    expect(window.location.search).toBe('')
    expect(window.location.hash).toBe('')
    expect(window.location.href).not.toContain('fake-browser-token')
    await screen.findByRole('heading', { name: 'Set your password' })
    expect(window.location.href).not.toContain('fake-browser-token')
    window.history.pushState({}, '', '/')
  })

  it('shows an invalid-link message when there is no token', async () => {
    installFetch({ 'GET /api/auth/me': anonymousMe })
    renderApp('/setup-password')
    expect(await screen.findByRole('alert')).toHaveTextContent('This setup link is not valid')
  })

  it.each([
    ['SETUP_TOKEN_INVALID', 400, 'This setup link is not valid'],
    ['SETUP_TOKEN_EXPIRED', 400, 'This setup link has expired'],
  ])('%s ends the form with a message', async (code, status, text) => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': anonymousMe,
      [route]: { status, json: envelope(code, 'x', { setup_token: 'x' }) },
    })
    const user = userEvent.setup()
    renderApp('/setup-password?token=fake-setup-token')
    await fill(user, 'New password', NEW_PASSWORD)
    await fill(user, 'Confirm new password', NEW_PASSWORD)
    await user.click(screen.getByRole('button', { name: 'Set password' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(text)
    expect(screen.queryByLabelText('New password')).not.toBeInTheDocument()
  })

  it('PASSWORD_MISMATCH goes to the confirm field', async () => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': anonymousMe,
      [route]: { status: 400, json: envelope('PASSWORD_MISMATCH', 'Mismatch.', { new_password_confirm: 'The passwords do not match.' }) },
    })
    const user = userEvent.setup()
    renderApp('/setup-password?token=fake-setup-token')
    await fill(user, 'New password', NEW_PASSWORD)
    await fill(user, 'Confirm new password', 'other')
    await user.click(screen.getByRole('button', { name: 'Set password' }))
    const confirm = await screen.findByLabelText('Confirm new password')
    await waitFor(() => expect(confirm).toHaveAttribute('aria-invalid', 'true'))
    expect(confirm).toHaveAccessibleDescription('The passwords do not match.')
    expect(confirm).toHaveFocus()
    expect(confirm).toHaveAttribute('autocomplete', 'new-password')
  })

  it('VALIDATION_FAILED goes to the new password field', async () => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': anonymousMe,
      [route]: { status: 400, json: envelope('VALIDATION_FAILED', 'Bad.', { new_password: 'Use at least 8 characters.' }) },
    })
    const user = userEvent.setup()
    renderApp('/setup-password?token=fake-setup-token')
    await fill(user, 'New password', 'x')
    await fill(user, 'Confirm new password', 'x')
    await user.click(screen.getByRole('button', { name: 'Set password' }))
    await waitFor(() => expect(screen.getByLabelText('New password')).toHaveAccessibleDescription('Use at least 8 characters.'))
  })

  it('tells a signed-in user to sign out first and never signs them out', async () => {
    const { calls } = installFetch({ 'GET /api/auth/me': { json: { ok: true, account: fakeAccount() } } })
    renderApp('/setup-password?token=fake-setup-token')
    expect(await screen.findByText(/Signed in as Test Admin: sign out first/)).toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent(/^\/setup-password$/))
    expect(posts(calls)).toEqual([])
  })
})

describe('reset password flow', () => {
  const base = {
    'GET /api/auth/me': anonymousMe,
    'POST /api/auth/password/reset/request': { json: { ok: true, message: 'If an account matches, a code has been sent to its registered email address.' } },
    'POST /api/auth/password/reset/verify': { json: { ok: true, reset_token: 'fake-reset-token', expires_at: '2026-12-09T10:00:00+00:00' } },
    'POST /api/auth/password/reset/complete': {},
  } satisfies Record<string, Handler>

  it('runs request, verify and complete end to end and keeps the reset token out of the URL', async () => {
    setCsrfCookie('tok')
    const { calls } = installFetch(base)
    const user = userEvent.setup()
    renderApp('/reset-password')
    await fill(user, 'ID or email', 'fake-user@example.invalid')
    await user.click(screen.getByRole('button', { name: 'Send code' }))
    expect(await screen.findByText(/If an account matches, a code has been sent/)).toBeInTheDocument()
    const otp = screen.getByLabelText('Code')
    expect(otp).toHaveAttribute('autocomplete', 'one-time-code')
    await user.type(otp, '000000')
    await user.click(screen.getByRole('button', { name: 'Verify code' }))
    await fill(user, 'New password', NEW_PASSWORD)
    await fill(user, 'Confirm new password', NEW_PASSWORD)
    expect(screen.getByTestId('location')).toHaveTextContent(/^\/reset-password$/)
    await user.click(screen.getByRole('button', { name: 'Set new password' }))
    expect(await screen.findByRole('heading', { name: 'Password changed' })).toBeInTheDocument()
    const bodies = calls.filter((c) => c.method === 'POST').map((c) => [c.path, c.body])
    expect(bodies).toEqual([
      ['/api/auth/password/reset/request', { id: 'fake-user@example.invalid' }],
      ['/api/auth/password/reset/verify', { id: 'fake-user@example.invalid', otp: '000000' }],
      [
        '/api/auth/password/reset/complete',
        { reset_token: 'fake-reset-token', new_password: NEW_PASSWORD, new_password_confirm: NEW_PASSWORD },
      ],
    ])
    expect(calls.every((c) => !c.path.includes('fake-reset-token'))).toBe(true)
    expect(calls.map((c) => c.path)).not.toContain('/api/auth/login')
  })

  async function toVerify(user: ReturnType<typeof userEvent.setup>) {
    await fill(user, 'ID or email', 'fake-user')
    await user.click(screen.getByRole('button', { name: 'Send code' }))
    await screen.findByLabelText('Code')
  }

  it.each([
    ['OTP_INVALID', 'The code is incorrect.'],
    ['OTP_EXPIRED', 'This code has expired. Request a new one.'],
  ])('%s shows against the code field', async (code, message) => {
    setCsrfCookie('tok')
    installFetch({
      ...base,
      'POST /api/auth/password/reset/verify': { status: 400, json: envelope(code, message, { otp: message }) },
    })
    const user = userEvent.setup()
    renderApp('/reset-password')
    await toVerify(user)
    await user.type(screen.getByLabelText('Code'), '111111')
    await user.click(screen.getByRole('button', { name: 'Verify code' }))
    await waitFor(() => expect(screen.getByLabelText('Code')).toHaveAccessibleDescription(message))
    expect(screen.getByLabelText('Code')).toHaveFocus()
  })

  it.each([
    ['RESET_TOKEN_INVALID', 'This reset link is not valid. Start again.'],
    ['RESET_TOKEN_EXPIRED', 'This reset link has expired. Start again.'],
  ])('%s drops the token and returns to the first step', async (code, message) => {
    setCsrfCookie('tok')
    installFetch({
      ...base,
      'POST /api/auth/password/reset/complete': { status: 400, json: envelope(code, 'This reset link is not valid.', { reset_token: 'x' }) },
    })
    const user = userEvent.setup()
    renderApp('/reset-password')
    await toVerify(user)
    await user.type(screen.getByLabelText('Code'), '111111')
    await user.click(screen.getByRole('button', { name: 'Verify code' }))
    await fill(user, 'New password', NEW_PASSWORD)
    await fill(user, 'Confirm new password', NEW_PASSWORD)
    await user.click(screen.getByRole('button', { name: 'Set new password' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(message)
    expect(await screen.findByRole('button', { name: 'Send code' })).toBeInTheDocument()
  })

  it('PASSWORD_MISMATCH and VALIDATION_FAILED go to their fields on the last step', async () => {
    setCsrfCookie('tok')
    installFetch({
      ...base,
      'POST /api/auth/password/reset/complete': { status: 400, json: envelope('PASSWORD_MISMATCH', 'm', { new_password_confirm: 'The passwords do not match.' }) },
    })
    const user = userEvent.setup()
    renderApp('/reset-password')
    await toVerify(user)
    await user.type(screen.getByLabelText('Code'), '111111')
    await user.click(screen.getByRole('button', { name: 'Verify code' }))
    await fill(user, 'New password', NEW_PASSWORD)
    await fill(user, 'Confirm new password', 'nope')
    await user.click(screen.getByRole('button', { name: 'Set new password' }))
    await waitFor(() =>
      expect(screen.getByLabelText('Confirm new password')).toHaveAccessibleDescription('The passwords do not match.'),
    )
  })

  it('handles 429 on the request step with a countdown and a disabled submit', async () => {
    setCsrfCookie('tok')
    installFetch({
      ...base,
      'POST /api/auth/password/reset/request': { status: 429, json: envelope('RATE_LIMITED'), headers: { 'Retry-After': '1' } },
    })
    const user = userEvent.setup()
    renderApp('/reset-password')
    await fill(user, 'ID or email', 'fake-user')
    await user.click(screen.getByRole('button', { name: 'Send code' }))
    expect(await screen.findByText(/Too many attempts. You can try again in 1 seconds/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Send code' })).toBeDisabled()
    expect(await screen.findByText('You can try again now.', {}, { timeout: 2500 })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Send code' })).toBeEnabled()
  })

  it.each([
    ['a matching account', { json: { ok: true, message: 'If an account matches, a code has been sent to its registered email address.' } }],
    ['a different server message', { json: { ok: true, message: 'Something else entirely.' } }],
    ['an empty success body', { json: { ok: true } }],
  ])('shows the same answer for %s (no hint that the account exists)', async (_name, reply) => {
    setCsrfCookie('tok')
    installFetch({ ...base, 'POST /api/auth/password/reset/request': reply })
    const user = userEvent.setup()
    renderApp('/reset-password')
    await toVerify(user)
    expect(screen.getByText('If an account matches, a code has been sent to its registered email address.')).toBeInTheDocument()
    expect(screen.queryByText('Something else entirely.')).not.toBeInTheDocument()
  })

  it('moves focus to the first field of each step and announces the answer in a status region', async () => {
    setCsrfCookie('tok')
    installFetch(base)
    const user = userEvent.setup()
    renderApp('/reset-password')
    await fill(user, 'ID or email', 'fake-user')
    await user.click(screen.getByRole('button', { name: 'Send code' }))
    const otp = await screen.findByLabelText('Code')
    await waitFor(() => expect(otp).toHaveFocus())
    expect(screen.getByText(/If an account matches/).closest('[role="status"]')).not.toBeNull()
    await user.type(otp, '111111')
    await user.click(screen.getByRole('button', { name: 'Verify code' }))
    await waitFor(() => expect(screen.getByLabelText('New password')).toHaveFocus())
  })

  it('tells a signed-in user to sign out first', async () => {
    installFetch({ 'GET /api/auth/me': { json: { ok: true, account: fakeAccount() } } })
    renderApp('/reset-password')
    expect(await screen.findByText(/sign out first/)).toBeInTheDocument()
    expect(screen.queryByLabelText('ID or email')).not.toBeInTheDocument()
  })
})

describe('change password (MUST_CHANGE_PASSWORD)', () => {
  const me: Handler = { json: { ok: true, account: fakeAccount({ security_state: 'MUST_CHANGE_PASSWORD' }) } }

  it('posts {current, next}, then ends the session and lands on /login with a message', async () => {
    setCsrfCookie('tok')
    const { calls } = installFetch({ 'GET /api/auth/me': me, 'POST /api/auth/password/change': { json: { ok: true, message: 'x' } } })
    const user = userEvent.setup()
    renderApp('/')
    await fill(user, 'Current password', FAKE_PASSWORD)
    await fill(user, 'New password', NEW_PASSWORD)
    await fill(user, 'Confirm new password', NEW_PASSWORD)
    await user.click(screen.getByRole('button', { name: 'Change password' }))
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
    expect(await screen.findByText('Password changed. Sign in with your new password.')).toBeInTheDocument()
    expect(screen.getByTestId('location')).toHaveTextContent(/^\/login$/)
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ current: FAKE_PASSWORD, next: NEW_PASSWORD })
  })

  it('does not send a request when the confirmation differs', async () => {
    const { calls } = installFetch({ 'GET /api/auth/me': me })
    const user = userEvent.setup()
    renderApp('/')
    await fill(user, 'Current password', FAKE_PASSWORD)
    await fill(user, 'New password', NEW_PASSWORD)
    await fill(user, 'Confirm new password', 'different')
    await user.click(screen.getByRole('button', { name: 'Change password' }))
    expect(await screen.findByText('The two new passwords do not match.')).toBeInTheDocument()
    expect(screen.getByLabelText('Confirm new password')).toHaveFocus()
    expect(posts(calls)).toEqual([])
  })

  it.each([
    ['INVALID_CREDENTIALS', 401, 'current', 'Current password', 'The current password is incorrect.'],
    ['VALIDATION_FAILED', 400, 'next', 'New password', 'Use at least 8 characters.'],
  ])('%s goes to the %s field', async (code, status, key, label, message) => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': me,
      'POST /api/auth/password/change': { status, json: envelope(code, message, { [key]: message }) },
    })
    const user = userEvent.setup()
    renderApp('/')
    await fill(user, 'Current password', FAKE_PASSWORD)
    await fill(user, 'New password', NEW_PASSWORD)
    await fill(user, 'Confirm new password', NEW_PASSWORD)
    await user.click(screen.getByRole('button', { name: 'Change password' }))
    await waitFor(() => expect(screen.getByLabelText(label)).toHaveAccessibleDescription(message))
    expect(screen.getByTestId('location')).toHaveTextContent(/^\/change-password$/)
  })

  it('offers only sign out besides the form', async () => {
    installFetch({ 'GET /api/auth/me': me })
    renderApp('/my-activity')
    expect(await screen.findByRole('heading', { name: 'Change your password' })).toBeInTheDocument()
    expect(screen.getByTestId('location')).toHaveTextContent(/^\/change-password$/)
    expect(screen.queryByRole('navigation', { name: 'Main' })).not.toBeInTheDocument()
  })
})

describe('forced reset (FORCE_PASSWORD_RESET)', () => {
  it('uses the emailed-code reset with the email prefilled, never password/change, then signs in again', async () => {
    setCsrfCookie('tok')
    const { calls } = installFetch({
      'GET /api/auth/me': { json: { ok: true, account: fakeAccount({ security_state: 'FORCE_PASSWORD_RESET', email: 'forced@example.invalid' }) } },
      'POST /api/auth/password/reset/request': {},
      'POST /api/auth/password/reset/verify': { json: { ok: true, reset_token: 'fake-reset-token', expires_at: 'x' } },
      'POST /api/auth/password/reset/complete': {},
      'POST /api/auth/logout': { status: 401, json: envelope('AUTHENTICATION_REQUIRED') },
    })
    const user = userEvent.setup()
    renderApp('/')
    expect(await screen.findByRole('heading', { name: 'Password reset required' })).toBeInTheDocument()
    expect(screen.getByLabelText('ID or email')).toHaveValue('forced@example.invalid')
    expect(screen.getByLabelText('ID or email')).toHaveAttribute('readonly')
    await user.click(screen.getByRole('button', { name: 'Send code' }))
    await user.type(await screen.findByLabelText('Code'), '123456')
    await user.click(screen.getByRole('button', { name: 'Verify code' }))
    await fill(user, 'New password', NEW_PASSWORD)
    await fill(user, 'Confirm new password', NEW_PASSWORD)
    await user.click(screen.getByRole('button', { name: 'Set new password' }))
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
    expect(await screen.findByText('Password reset. Sign in with your new password.')).toBeInTheDocument()
    expect(posts(calls)).toEqual([
      '/api/auth/password/reset/request',
      '/api/auth/password/reset/verify',
      '/api/auth/password/reset/complete',
      '/api/auth/logout',
    ])
    expect(calls.some((c) => c.path === '/api/auth/password/change')).toBe(false)
  })
})
