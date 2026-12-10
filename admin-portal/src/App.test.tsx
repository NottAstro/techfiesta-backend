import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
vi.mock('./pages/dashboard/Cards', async () => (await import('./pages/dashboard/cardsStub')).stubCards)
import { api } from './api/client'
import { App } from './App'
import { AuthProvider } from './auth/AuthProvider'
import { envelope, installFetch, setCsrfCookie } from './test/fetchMock'
import type { Handler, Reply } from './test/fetchMock'
import { FAKE_PASSWORD, fakeAccount, fakeConfig } from './test/fixtures'
import type { Account } from './api/types'

function LocationProbe() {
  const location = useLocation()
  return <output data-testid="location">{location.pathname + location.search}</output>
}

function renderApp(initial: string) {
  return render(
    <MemoryRouter initialEntries={[initial]}>
      <AuthProvider>
        <App />
        <LocationProbe />
      </AuthProvider>
    </MemoryRouter>,
  )
}

const anonymousMe: Handler = { status: 401, json: envelope('AUTHENTICATION_REQUIRED', 'Authentication required.') }
const me = (account: Account): Reply => ({ json: { ok: true, account } })

describe('boot', () => {
  it('leaves the app anonymous when /me returns 401', async () => {
    installFetch({ 'GET /api/auth/me': anonymousMe })
    renderApp('/')
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
    expect(screen.getByTestId('location')).toHaveTextContent('/login?next=%2F')
  })

  it('shows name and role for a signed-in staff member', async () => {
    installFetch({ 'GET /api/auth/me': me(fakeAccount({ role: 'EVENT_COORDINATOR' })) })
    renderApp('/')
    expect(await screen.findByText('Signed in as Test Admin (Event Coordinator)')).toBeInTheDocument()
  })

  it('stores nothing in web storage', async () => {
    installFetch({ 'GET /api/auth/me': me(fakeAccount()) })
    renderApp('/')
    await screen.findByText('Signed in as Test Admin (Admin)')
    expect(window.localStorage.length).toBe(0)
    expect(window.sessionStorage.length).toBe(0)
  })

  it.each([
    ['MUST_CHANGE_PASSWORD', '/change-password'],
    ['FORCE_PASSWORD_RESET', '/forced-reset'],
  ] as const)('sends a %s session to %s', async (security_state, path) => {
    installFetch({ 'GET /api/auth/me': me(fakeAccount({ security_state })) })
    renderApp('/')
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent(path))
  })

  it('sends a participant to /not-staff with a sign-out button', async () => {
    installFetch({ 'GET /api/auth/me': me(fakeAccount({ role: 'PARTICIPANT' })) })
    renderApp('/')
    expect(await screen.findByRole('heading', { name: 'No staff access' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Sign out' })).toBeInTheDocument()
  })
})

describe('login', () => {
  async function fillAndSubmit(user: ReturnType<typeof userEvent.setup>) {
    await user.type(await screen.findByLabelText('ID'), 'fake-id')
    await user.type(screen.getByLabelText('Password'), FAKE_PASSWORD)
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
  }

  it('posts {id, password} with the CSRF header and follows a safe next', async () => {
    setCsrfCookie('tok-login')
    const { calls } = installFetch({
      'GET /api/auth/me': anonymousMe,
      'POST /api/auth/login': me(fakeAccount()),
      'GET /api/admin/config': { json: { ok: true, config: fakeConfig(), version: 1 } },
    })
    const user = userEvent.setup()
    renderApp('/login?next=%2Fsettings')
    await fillAndSubmit(user)
    const post = calls.find((c) => c.method === 'POST')
    expect(post?.headers.get('X-CSRFToken')).toBe('tok-login')
    expect(post?.body).toEqual({ id: 'fake-id', password: FAKE_PASSWORD })
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/settings'))
  })

  it.each([
    '//evil.example',
    'https://evil.example',
    '/%2F/evil.example',
    '/login',
    '/./login',
    '/x/../login',
    '/%2e/login',
    '/.//evil',
    '/..//evil',
    '/%2e%2e//evil',
    '/x/../reset-password?token=X',
  ])(
    'ignores an unsafe next %s',
    async (next) => {
      setCsrfCookie('tok')
      installFetch({ 'GET /api/auth/me': anonymousMe, 'POST /api/auth/login': me(fakeAccount()) })
      const user = userEvent.setup()
      renderApp(`/login?next=${encodeURIComponent(next)}`)
      await fillAndSubmit(user)
      expect(await screen.findByRole('heading', { name: 'Home' })).toBeInTheDocument()
      expect(screen.getByTestId('location')).toHaveTextContent(/^\/$/)
    },
  )

  it('shows INVALID_CREDENTIALS against the password field and clears the password', async () => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': anonymousMe,
      'POST /api/auth/login': {
        status: 401,
        json: envelope('INVALID_CREDENTIALS', 'Invalid.', { password: 'The ID or password is incorrect.' }),
      },
    })
    const user = userEvent.setup()
    renderApp('/login')
    await fillAndSubmit(user)
    const password = await screen.findByLabelText('Password')
    expect(password).toHaveAttribute('aria-invalid', 'true')
    expect(password).toHaveAccessibleDescription('The ID or password is incorrect.')
    expect(password).toHaveValue('')
    expect(password).toHaveFocus()
  })

  it('maps VALIDATION_FAILED errors to their inputs', async () => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': anonymousMe,
      'POST /api/auth/login': { status: 400, json: envelope('VALIDATION_FAILED', 'Bad.', { id: 'This field is required.' }) },
    })
    const user = userEvent.setup()
    renderApp('/login')
    await fillAndSubmit(user)
    const idInput = await screen.findByLabelText('ID')
    expect(idInput).toHaveAttribute('aria-invalid', 'true')
    expect(idInput).toHaveAccessibleDescription('This field is required.')
  })

  it.each([
    ['PASSWORD_SETUP_PENDING', 'Use the setup link emailed to you.'],
    ['TEMPORARY_PASSWORD_EXPIRED', 'Ask an Admin for a new credential.'],
  ])('shows the %s message', async (code, message) => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': anonymousMe,
      'POST /api/auth/login': { status: 401, json: envelope(code) },
    })
    const user = userEvent.setup()
    renderApp('/login')
    await fillAndSubmit(user)
    expect(await screen.findByRole('alert')).toHaveTextContent(message)
  })

  it('disables submit for the Retry-After period on a 429', async () => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': anonymousMe,
      'POST /api/auth/login': { status: 429, json: envelope('RATE_LIMITED'), headers: { 'Retry-After': '2' } },
    })
    const user = userEvent.setup()
    renderApp('/login')
    await fillAndSubmit(user)
    const button = screen.getByRole('button', { name: 'Sign in' })
    await waitFor(() => expect(button).toBeDisabled())
    expect(screen.getByText(/try again in 2 seconds/)).toBeInTheDocument()
    await waitFor(() => expect(button).toBeEnabled(), { timeout: 3500 })
  })

  it('shows a network error for a non-JSON 502', async () => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': anonymousMe,
      'POST /api/auth/login': { status: 502, text: '<html>Bad gateway</html>' },
    })
    const user = userEvent.setup()
    renderApp('/login')
    await fillAndSubmit(user)
    expect(await screen.findByRole('alert')).toHaveTextContent(/Could not reach the server/)
  })
})

describe('logout', () => {
  it('posts /api/auth/logout with the CSRF header and returns to anonymous', async () => {
    setCsrfCookie('tok-logout')
    const { calls } = installFetch({
      'GET /api/auth/me': me(fakeAccount()),
      'POST /api/auth/logout': {},
    })
    const user = userEvent.setup()
    renderApp('/')
    await user.click(await screen.findByRole('button', { name: 'Sign out' }))
    await screen.findByRole('heading', { name: 'Sign in' })
    const post = calls.find((c) => c.method === 'POST')
    expect(post?.path).toBe('/api/auth/logout')
    expect(post?.headers.get('X-CSRFToken')).toBe('tok-logout')
  })

  it('shows "Signed in as" with sign out on the login page while signed in (OD-37)', async () => {
    installFetch({ 'GET /api/auth/me': me(fakeAccount()) })
    renderApp('/login')
    expect(await screen.findByText('Signed in as Test Admin.')).toBeInTheDocument()
    expect(screen.queryByLabelText('Password')).not.toBeInTheDocument()
  })
})

describe('session ending mid-use', () => {
  it('goes anonymous when an API call returns 401 AUTHENTICATION_REQUIRED', async () => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': me(fakeAccount()),
      'POST /api/auth/logout': { status: 401, json: envelope('AUTHENTICATION_REQUIRED') },
    })
    const user = userEvent.setup()
    renderApp('/')
    await user.click(await screen.findByRole('button', { name: 'Sign out' }))
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
  })

  it('keeps the user signed in and shows an alert when logout fails with a server error', async () => {
    setCsrfCookie('tok')
    const { calls } = installFetch({
      'GET /api/auth/me': me(fakeAccount()),
      'POST /api/auth/logout': { status: 500, json: envelope('SERVER_ERROR') },
    })
    const user = userEvent.setup()
    renderApp('/')
    await user.click(await screen.findByRole('button', { name: 'Sign out' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not sign out. Try again.')
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1)
    expect(screen.getByRole('heading', { name: 'Home' })).toBeInTheDocument()
  })
})

function Probe({ path }: { path: string }) {
  return (
    <button type="button" onClick={() => void api.get(path).catch(() => undefined)}>
      probe
    </button>
  )
}

function renderWithProbe(initial: string) {
  return render(
    <MemoryRouter initialEntries={[initial]}>
      <AuthProvider>
        <App />
        <Probe path="/audit/mine" />
        <LocationProbe />
      </AuthProvider>
    </MemoryRouter>,
  )
}

describe('error observer on a non-auth route', () => {
  it('401 AUTHENTICATION_REQUIRED redirects to /login with the session-ended message', async () => {
    installFetch({
      'GET /api/auth/me': me(fakeAccount()),
      'GET /api/audit/mine': { status: 401, json: envelope('AUTHENTICATION_REQUIRED') },
    })
    const user = userEvent.setup()
    renderWithProbe('/')
    await user.click(await screen.findByRole('button', { name: 'probe' }))
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
    expect(await screen.findByText('Your session ended. Sign in again.')).toBeInTheDocument()
    expect(screen.getByTestId('location')).toHaveTextContent('/login')
  })

  it('ACCOUNT_NOT_ACTIVE clears the account without a session-ended message', async () => {
    installFetch({
      'GET /api/auth/me': me(fakeAccount()),
      'GET /api/audit/mine': { status: 403, json: envelope('ACCOUNT_NOT_ACTIVE') },
    })
    const user = userEvent.setup()
    renderWithProbe('/')
    await user.click(await screen.findByRole('button', { name: 'probe' }))
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
    expect(screen.queryByText(/session ended/i)).not.toBeInTheDocument()
  })

  it('PASSWORD_CHANGE_REQUIRED re-fetches /me and routes to /change-password', async () => {
    let meCalls = 0
    const { calls } = installFetch({
      'GET /api/auth/me': () => {
        meCalls += 1
        return me(fakeAccount(meCalls === 1 ? {} : { security_state: 'MUST_CHANGE_PASSWORD' }))
      },
      'GET /api/audit/mine': { status: 403, json: envelope('PASSWORD_CHANGE_REQUIRED') },
    })
    const user = userEvent.setup()
    renderWithProbe('/')
    await user.click(await screen.findByRole('button', { name: 'probe' }))
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/change-password'))
    expect(calls.filter((c) => c.path === '/api/auth/me')).toHaveLength(2)
  })
})

describe('boot failures', () => {
  it.each([
    ['network failure', { networkError: true }],
    ['non-JSON 502', { status: 502, text: 'bad gateway' }],
    ['500', { status: 500, json: envelope('SERVER_ERROR') }],
  ] as const)('shows an error state with Retry on a %s, not /login', async (_name, reply) => {
    let calls = 0
    installFetch({
      'GET /api/auth/me': () => {
        calls += 1
        return calls === 1 ? reply : me(fakeAccount())
      },
    })
    const user = userEvent.setup()
    renderApp('/')
    expect(await screen.findByRole('alert')).toHaveTextContent(/could not check your session/i)
    expect(screen.queryByRole('heading', { name: 'Sign in' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByRole('heading', { name: 'Home' })).toBeInTheDocument()
  })
})

describe('login page extras', () => {
  it('offers Continue to a signed-in user', async () => {
    installFetch({ 'GET /api/auth/me': me(fakeAccount({ security_state: 'MUST_CHANGE_PASSWORD' })) })
    renderApp('/login')
    expect(await screen.findByRole('link', { name: 'Continue' })).toHaveAttribute('href', '/change-password')
  })

  it('shows a form-level message for VALIDATION_FAILED keys that are not inputs', async () => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': anonymousMe,
      'POST /api/auth/login': { status: 400, json: envelope('VALIDATION_FAILED', 'Bad.', { other: 'Unexpected field.' }) },
    })
    const user = userEvent.setup()
    renderApp('/login')
    await user.type(await screen.findByLabelText('ID'), 'fake-id')
    await user.type(screen.getByLabelText('Password'), FAKE_PASSWORD)
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Unexpected field.')
  })

  it('announces the 429 wait once and "You can try again now." at the end, with no alert', async () => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': anonymousMe,
      'POST /api/auth/login': { status: 429, json: envelope('RATE_LIMITED'), headers: { 'Retry-After': '1' } },
    })
    const user = userEvent.setup()
    renderApp('/login')
    await user.type(await screen.findByLabelText('ID'), 'fake-id')
    await user.type(screen.getByLabelText('Password'), FAKE_PASSWORD)
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByText(/Too many attempts. You can try again in 1 seconds/)).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(await screen.findByText('You can try again now.', {}, { timeout: 2500 })).toBeInTheDocument()
    expect(screen.queryByText(/Too many attempts/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Sign in' })).toBeEnabled()
  })
})
