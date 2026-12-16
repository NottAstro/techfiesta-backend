import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { MemoryRouter, useNavigate } from 'react-router'
import { AuthProvider } from './auth/AuthProvider'
import { App } from './App'
import { describe, expect, it, vi } from 'vitest'
vi.mock('./pages/dashboard/Cards', async () => (await import('./pages/dashboard/cardsStub')).stubCards)
import { fetchOwnHistory, ownHistoryQuery } from './api/audit'
import { Dialog } from './components/Dialog'
import { Field } from './components/Field'
import { Toast } from './components/Toast'
import type { Role } from './api/types'
import { envelope, installFetch } from './test/fetchMock'
import type { Handler } from './test/fetchMock'
import { fakeAccount, fakeConfig } from './test/fixtures'
import { renderApp } from './test/render'

const me = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })

// Slice 4.4b (deliberate change, plan 4.4b section 11.3): 'Coins' and 'Coin requests' follow 'External approvals'.
// Slice 4.13a (deliberate change): PR #4's 'Hostel requests' item is the one 'Accommodation' section item.
// Slice 4.10 (deliberate change, plan 4.10 section 12): 'Predictions' follows 'Coin requests', Admin only (AT-PRD-13).
// Slice 4.14b1 (deliberate change, plan B.8): Admin gains 'Reconciliation', 'Close-out' and 'Exports' after 'Settlement'.
// Slice 4.15b (deliberate change): Admin gains 'Data retention' after 'Exports'.
// Slice 4.8a (deliberate change, plan A.8): 'SideQuest' follows 'Check-in' for Admin, SideQuest Manager, Coordinator and Volunteer.
// Slice 4.6e (deliberate change, plan section 11): 'Check-in', 'SideQuest' follows 'Events' for Admin, Coordinator and Volunteer.
// Slice 4.11b2 (deliberate change, FR-TOP-20): 'Coin expiry' follows 'Coin requests', Admin only.
const ADMIN_LINKS = ['Home', 'My activity', 'Events', 'Check-in', 'SideQuest', 'Content', 'Announcements', 'Staff accounts', 'External approvals', 'Accommodation', 'Coins', 'Coin requests', 'Coin expiry', 'Predictions', 'Inventory', 'Vendors', 'Settlement', 'Reconciliation', 'Close-out', 'Exports', 'Data retention', 'Permissions', 'Reports', 'Audit log', 'Settings']
const BASIC = ['Home', 'My activity']
const cases: Array<[Role, string[]]> = [
  ['ADMIN', ADMIN_LINKS],
  // Deliberate change, ED-C16 (SD-122): no Staff accounts link for a Coordinator (MANAGE_VOLUNTEERS is Admin only).
  // Deliberate change, ED-C17 (SD-123): the Permissions link (GRANT_PROCTOR) is Admin only now.
  ['EVENT_COORDINATOR', [...BASIC, 'Events', 'Check-in', 'SideQuest']],
  ['SIDEQUEST_MANAGER', [...BASIC, 'SideQuest']],
  ['COIN_MANAGER', [...BASIC, 'SideQuest', 'Coins', 'Coin requests', 'Inventory', 'Vendors', 'Settlement']], // slice 4.4b + 4.8e
  ['VOLUNTEER', [...BASIC, 'Check-in', 'SideQuest', 'Stall']],
  ['VENDOR', [...BASIC, 'Stall']], // slice 4.12a
]

describe('navigation per role', () => {
  it.each(cases)('%s sees exactly its links', async (role, labels) => {
    installFetch({ 'GET /api/auth/me': me(role) })
    renderApp('/')
    const nav = await screen.findByRole('navigation', { name: 'Main' })
    expect(within(nav).getAllByRole('link').map((a) => a.textContent)).toEqual(labels)
  })

  it('sends a participant to /not-staff with no navigation', async () => {
    installFetch({ 'GET /api/auth/me': me('PARTICIPANT') })
    renderApp('/')
    expect(await screen.findByRole('heading', { name: 'No staff access' })).toBeInTheDocument()
    expect(screen.queryByRole('navigation', { name: 'Main' })).not.toBeInTheDocument()
  })

  it('shows "no access" for a typed URL the role lacks (the backend enforces it regardless)', async () => {
    installFetch({ 'GET /api/auth/me': me('VOLUNTEER') })
    renderApp('/settings')
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
  })

  // Deliberate change, ED-C17 (SD-123): was "a SideQuest Manager on /permissions sees the staff search (N-8)".
  it('a SideQuest Manager on /permissions sees "No access"', async () => {
    installFetch({ 'GET /api/auth/me': me('SIDEQUEST_MANAGER') })
    renderApp('/permissions')
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    expect(screen.queryByLabelText('Search staff by name or email')).not.toBeInTheDocument()
  })

  it('a restricted session never reaches the shell', async () => {
    installFetch({ 'GET /api/auth/me': { json: { ok: true, account: fakeAccount({ security_state: 'FORCE_PASSWORD_RESET' }) } } })
    renderApp('/my-activity')
    expect(await screen.findByRole('heading', { name: 'Password reset required' })).toBeInTheDocument()
    expect(screen.queryByRole('navigation', { name: 'Main' })).not.toBeInTheDocument()
  })
})

describe('focus management and skip link', () => {
  it('has a skip link to the main region and focuses the h1 on route change', async () => {
    installFetch({ 'GET /api/auth/me': me('ADMIN'), 'GET /api/admin/config': { json: { ok: true, config: fakeConfig(), version: 1 } } })
    const user = userEvent.setup()
    renderApp('/')
    expect(await screen.findByRole('link', { name: 'Skip to main content' })).toHaveAttribute('href', '#main')
    // The heading takes focus in an effect after the first render: wait for it, as for the route change below
    // (an immediate check raced the effect on a loaded CI runner, PR #3 run 48732559761).
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Home' })).toHaveFocus())
    await user.click(screen.getByRole('link', { name: 'Settings' }))
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Settings' })).toHaveFocus())
  })

  it('moves focus to the h1 between two routes that share one component', async () => {
    installFetch({
      'GET /api/auth/me': me('ADMIN'),
      'GET /api/admin/audit?page=1&page_size=25': { json: { ok: true, count: 0, next: null, previous: null, results: [] } },
      'GET /api/admin/accounts/external?page=1&page_size=25': { json: { ok: true, count: 0, next: null, previous: null, results: [] } },
    })
    const user = userEvent.setup()
    renderApp('/audit')
    await screen.findByRole('heading', { name: 'Audit log' })
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Audit log' })).toHaveFocus())
    await user.click(screen.getByRole('link', { name: 'External approvals' }))
    await waitFor(() => expect(screen.getByRole('heading', { name: 'External approvals' })).toHaveFocus())
  })

  it('moves focus to the h1 on a programmatic change between two paths that render the same component', async () => {
    installFetch({ 'GET /api/auth/me': me('ADMIN') })
    const user = userEvent.setup()
    function Go() {
      const navigate = useNavigate()
      return (
        <>
          <button type="button" onClick={() => navigate('/nowhere-a')}>
            go a
          </button>
          <button type="button" onClick={() => navigate('/nowhere-b')}>
            go b
          </button>
        </>
      )
    }
    render(
      <MemoryRouter initialEntries={['/']}>
        <AuthProvider>
          <App />
          <Go />
        </AuthProvider>
      </MemoryRouter>,
    )
    await screen.findByRole('heading', { name: 'Home' })
    await user.click(screen.getByRole('button', { name: 'go a' }))
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Page not found' })).toHaveFocus())
    // Both paths render NotFound. Focus sits on the button the user pressed; only a remount (the Outlet key in
    // AppShell) puts it back on the h1.
    await user.click(screen.getByRole('button', { name: 'go b' }))
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Page not found' })).toHaveFocus())
  })

  it('opens and closes the menu button with aria-expanded', async () => {
    installFetch({ 'GET /api/auth/me': me('ADMIN') })
    const user = userEvent.setup()
    renderApp('/')
    const menu = await screen.findByRole('button', { name: 'Menu' })
    expect(menu).toHaveAttribute('aria-expanded', 'false')
    await user.click(menu)
    expect(menu).toHaveAttribute('aria-expanded', 'true')
  })
})

describe('my activity', () => {
  const row = {
    audit_id: '00000000-0000-0000-0000-000000000001',
    created_at: '2026-12-08T10:00:00+05:30',
    actor: { role: 'ADMIN', permission: null },
    participant: null,
    event_ref: null,
    target: null,
    terminal_ref: null,
    action: 'auth.login',
    module: 'auth',
    reason: '',
    previous_status: '',
    new_status: '',
    correlation_id: '00000000-0000-0000-0000-000000000002',
  }
  const page = (results: unknown[], count = results.length) => ({ json: { ok: true, count, next: null, previous: null, results } })

  it('loads the first page with only page and page_size, and renders the rows as text', async () => {
    const { calls } = installFetch({
      'GET /api/auth/me': me('VOLUNTEER'),
      'GET /api/audit/mine?page=1&page_size=25': page([{ ...row, reason: '<b>not html</b>' }]),
    })
    renderApp('/my-activity')
    expect(await screen.findByRole('table')).toBeInTheDocument()
    expect(screen.getByText('auth.login')).toBeInTheDocument()
    expect(screen.getByText('<b>not html</b>')).toBeInTheDocument()
    expect(calls.map((c) => c.path)).toContain('/api/audit/mine?page=1&page_size=25')
  })

  it('sends date-only from and to, once each', async () => {
    const { calls } = installFetch({
      'GET /api/auth/me': me('VOLUNTEER'),
      'GET /api/audit/mine?page=1&page_size=25': page([]),
      'GET /api/audit/mine?from=2026-12-01&to=2026-12-02&page=1&page_size=25': page([row]),
    })
    const user = userEvent.setup()
    renderApp('/my-activity')
    expect(await screen.findByText('No activity in this period.')).toBeInTheDocument()
    await user.type(screen.getByLabelText('From date'), '2026-12-01')
    await user.type(screen.getByLabelText('To date'), '2026-12-02')
    await user.click(screen.getByRole('button', { name: 'Apply' }))
    expect(await screen.findByRole('table')).toBeInTheDocument()
    expect(calls.at(-1)?.path).toBe('/api/audit/mine?from=2026-12-01&to=2026-12-02&page=1&page_size=25')
  })

  it('shows a server date error against the field', async () => {
    installFetch({
      'GET /api/auth/me': me('VOLUNTEER'),
      'GET /api/audit/mine?page=1&page_size=25': page([]),
      'GET /api/audit/mine?from=2026-12-03&to=2026-12-02&page=1&page_size=25': {
        status: 400,
        json: envelope('VALIDATION_FAILED', 'Bad.', { from: '`from` must not be later than `to`.' }),
      },
    })
    const user = userEvent.setup()
    renderApp('/my-activity')
    await screen.findByText('No activity in this period.')
    await user.type(screen.getByLabelText('From date'), '2026-12-03')
    await user.type(screen.getByLabelText('To date'), '2026-12-02')
    await user.click(screen.getByRole('button', { name: 'Apply' }))
    await waitFor(() =>
      expect(screen.getByLabelText('From date')).toHaveAccessibleDescription('`from` must not be later than `to`.'),
    )
    expect(screen.queryByText('No activity in this period.')).not.toBeInTheDocument()
  })

  it('shows an error state with Retry on a server error', async () => {
    let calls = 0
    installFetch({
      'GET /api/auth/me': me('VOLUNTEER'),
      'GET /api/audit/mine?page=1&page_size=25': () => {
        calls += 1
        return calls === 1 ? { status: 500, json: envelope('SERVER_ERROR') } : page([row])
      },
    })
    const user = userEvent.setup()
    renderApp('/my-activity')
    expect(await screen.findByRole('alert')).toHaveTextContent(/server had a problem/i)
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByRole('table')).toBeInTheDocument()
  })

  it('pages with Next', async () => {
    installFetch({
      'GET /api/auth/me': me('VOLUNTEER'),
      'GET /api/audit/mine?page=1&page_size=25': page([row], 40),
      'GET /api/audit/mine?page=2&page_size=25': page([{ ...row, audit_id: 'x2', action: 'auth.logout' }], 40),
    })
    const user = userEvent.setup()
    renderApp('/my-activity')
    await screen.findByText('Page 1 of 2')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText('auth.logout')).toBeInTheDocument()
  })
})

describe('ownHistoryQuery encoding', () => {
  it('sends a + in an offset as %2B', () => {
    expect(ownHistoryQuery({ from: '2026-12-01T00:00:00+05:30' })).toBe('?from=2026-12-01T00%3A00%3A00%2B05%3A30')
    expect(ownHistoryQuery({ from: '2026-12-01T00:00:00+05:30' })).not.toContain('+')
  })

  it('omits empty values and never repeats or invents a parameter', () => {
    const query = ownHistoryQuery({ from: '', to: '2026-12-02', page: 2, page_size: 25 })
    expect(query).toBe('?to=2026-12-02&page=2&page_size=25')
    const names = query.slice(1).split('&').map((p) => p.split('=')[0])
    expect(new Set(names).size).toBe(names.length)
    expect(ownHistoryQuery({})).toBe('')
  })

  it('puts the encoded query on the request path', async () => {
    const { calls } = installFetch({
      'GET /api/audit/mine?from=2026-12-01T00%3A00%3A00%2B05%3A30&page=1': { json: { ok: true, count: 0, next: null, previous: null, results: [] } },
    })
    await fetchOwnHistory({ from: '2026-12-01T00:00:00+05:30', page: 1 })
    expect(calls[0]?.path).toContain('%2B05%3A30')
  })
})

describe('shared components', () => {
  it('Field links its error with aria-describedby and aria-invalid', () => {
    render(<Field id="f" label="Name" value="" onChange={() => undefined} error="Required." />)
    const input = screen.getByLabelText('Name')
    expect(input).toHaveAttribute('aria-invalid', 'true')
    expect(input).toHaveAccessibleDescription('Required.')
  })

  it('Toast is a polite live region', () => {
    render(<Toast message="Saved." />)
    expect(screen.getByRole('status')).toHaveAttribute('aria-live', 'polite')
  })

  it('Dialog opens modally and returns focus to its opener on close', async () => {
    function Host({ onClose }: { onClose: () => void }) {
      const [open, setOpen] = useState(false)
      return (
        <>
          <button type="button" onClick={() => setOpen(true)}>
            open
          </button>
          <Dialog
            open={open}
            title="Confirm"
            onClose={() => {
              setOpen(false)
              onClose()
            }}
          >
            <button type="button" onClick={() => setOpen(false)}>
              close
            </button>
          </Dialog>
        </>
      )
    }
    const onClose = vi.fn()
    const user = userEvent.setup()
    render(<Host onClose={onClose} />)
    const opener = screen.getByRole('button', { name: 'open' })
    await user.click(opener)
    const dialog = await screen.findByRole('dialog', { name: 'Confirm' })
    expect(dialog).toHaveAttribute('open')
    await user.click(within(dialog).getByRole('button', { name: 'close' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(opener).toHaveFocus()
  })

  it('Dialog closes on a backdrop click outside its box but not inside it', async () => {
    const onClose = vi.fn()
    render(
      <Dialog open title="Confirm" onClose={onClose}>
        <p>body</p>
      </Dialog>,
    )
    const dialog = await screen.findByRole('dialog', { name: 'Confirm' })
    dialog.getBoundingClientRect = () => ({ left: 100, right: 300, top: 100, bottom: 300, width: 200, height: 200, x: 100, y: 100, toJSON: () => ({}) })
    fireEvent.click(dialog, { clientX: 150, clientY: 150 })
    expect(onClose).not.toHaveBeenCalled()
    fireEvent.click(screen.getByText('body'), { clientX: 5, clientY: 5 })
    expect(onClose).not.toHaveBeenCalled()
    fireEvent.click(dialog, { clientX: 5, clientY: 5 })
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('Dialog labels itself with its title through a generated id', async () => {
    render(
      <>
        <Dialog open title="One" onClose={() => undefined}>
          x
        </Dialog>
        <Dialog open title="Two" onClose={() => undefined}>
          y
        </Dialog>
      </>,
    )
    expect(await screen.findByRole('dialog', { name: 'One' })).toBeInTheDocument()
    expect(screen.getByRole('dialog', { name: 'Two' })).toBeInTheDocument()
  })
})
