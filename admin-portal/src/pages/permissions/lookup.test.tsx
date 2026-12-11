import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Role } from '../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler, Reply } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const found = (n: number, truncated = false): Handler => ({
  json: {
    ok: true,
    truncated,
    results: Array.from({ length: n }, (_, i) => ({ id: 20 + i, name: `Vera ${i}`, role: 'VOLUNTEER', email: `v${i}@example.invalid` })),
  },
})
const grantsReply: Handler = { json: { ok: true, count: 0, next: null, previous: null, results: [] } }

async function open(role: Role, routes: Record<string, Handler> = {}) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': meAs(role), ...routes })
  const user = userEvent.setup()
  renderApp('/permissions')
  await screen.findByRole('heading', { name: 'Permissions' })
  return { ...fetch, user, box: screen.getByLabelText('Search staff by name or email') }
}
const lookups = (calls: { path: string }[]) => calls.filter((c) => c.path.startsWith('/api/admin/accounts/lookup'))

describe('staff lookup (N-8)', () => {
  it('the page is available to ADMIN', async () => {
    const { box } = await open('ADMIN')
    expect(box).toBeInTheDocument()
  })

  // Deliberate change, ED-C17 (SD-123): was "available to SIDEQUEST_MANAGER and EVENT_COORDINATOR".
  it.each(['SIDEQUEST_MANAGER', 'EVENT_COORDINATOR'] as Role[])('the page is "No access" for %s', async (role) => {
    installFetch({ 'GET /api/auth/me': meAs(role) })
    renderApp('/permissions')
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
  })

  it('sends no request below 2 characters, and says so on submit', async () => {
    const { user, box, calls } = await open('ADMIN')
    await user.type(box, 'a')
    await new Promise((r) => setTimeout(r, 450))
    expect(lookups(calls)).toHaveLength(0)
    await user.click(screen.getByRole('button', { name: 'Search' }))
    expect(screen.getByText('Enter at least 2 characters.')).toBeInTheDocument()
    expect(box).toHaveAttribute('aria-invalid', 'true')
    expect(lookups(calls)).toHaveLength(0)
  })

  it('debounces: one request with the settled, encoded query', async () => {
    const { user, box, calls } = await open('ADMIN', { 'GET /api/admin/accounts/lookup?q=ve%20ra': found(1) })
    await user.type(box, 've ra')
    expect(lookups(calls)).toHaveLength(0) // still within the debounce window
    expect(await screen.findByText(/Vera 0/)).toBeInTheDocument()
    expect(lookups(calls).map((c) => c.path)).toEqual(['/api/admin/accounts/lookup?q=ve%20ra'])
  })

  it('shows the truncated notice', async () => {
    const { user, box } = await open('ADMIN', { 'GET /api/admin/accounts/lookup?q=ver': found(20, true) })
    await user.type(box, 'ver')
    expect(await screen.findByText('More than 20 matches — refine your search.')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: /^Manage permissions:/ })).toHaveLength(20)
  })

  it('shows an empty result', async () => {
    const { user, box } = await open('ADMIN', { 'GET /api/admin/accounts/lookup?q=zz': found(0) })
    await user.type(box, 'zz')
    expect(await screen.findByText('No accounts found')).toBeInTheDocument()
  })

  it('selecting a result loads that account grants; PROCTOR is offered to an Admin', async () => {
    const { user, box, calls } = await open('ADMIN', {
      'GET /api/admin/accounts/lookup?q=ver': found(2),
      'GET /api/admin/accounts/21/grants?page=1&page_size=10': grantsReply,
    })
    await user.type(box, 'ver')
    await user.click(await screen.findByRole('button', { name: 'Manage permissions: Vera 1' }))
    expect(await screen.findByText('No permissions have been granted to this account.')).toBeInTheDocument()
    expect(calls.some((c) => c.path === '/api/admin/accounts/21/grants?page=1&page_size=10')).toBe(true)
    const select = screen.getByLabelText('Permission') as HTMLSelectElement
    expect(within(select).getByRole('option', { name: 'Proctor' })).toBeInTheDocument()
    // ED-C17 (SD-123): only an Admin gets here now; the scope choice defaults to the whole platform and no
    // event list is requested until one is chosen.
    expect(calls.some((c) => c.path.startsWith('/api/admin/events'))).toBe(false)
    // Close returns to the search.
    await user.click(screen.getByRole('button', { name: 'Close' }))
    expect(await screen.findByLabelText('Search staff by name or email')).toBeInTheDocument()
  })

  it('moves focus to the account heading on pick and back to the search box on close', async () => {
    const { user, box } = await open('ADMIN', {
      'GET /api/admin/accounts/lookup?q=ver': found(2),
      'GET /api/admin/accounts/21/grants?page=1&page_size=10': grantsReply,
    })
    await user.type(box, 'ver')
    await user.click(await screen.findByRole('button', { name: 'Manage permissions: Vera 1' }))
    const heading = await screen.findByRole('heading', { level: 2, name: /Vera 1/ })
    await waitFor(() => expect(heading).toHaveFocus())
    await screen.findByText('No permissions have been granted to this account.')
    await user.click(screen.getByRole('button', { name: 'Close' }))
    await waitFor(() => expect(screen.getByLabelText('Search staff by name or email')).toHaveFocus())
  })

  it('announces the result count once, in one polite live region that holds no alert or status', async () => {
    const { user, box } = await open('ADMIN', { 'GET /api/admin/accounts/lookup?q=ver': found(3) })
    await user.type(box, 'ver')
    await screen.findByRole('list', { name: 'Search results' })
    const live = document.querySelectorAll('[aria-live]')
    expect(live).toHaveLength(1)
    expect(live[0]).toHaveTextContent(/^3 accounts found$/)
    expect(live[0]?.querySelector('[role="alert"], [role="status"]')).toBeNull()
    expect(screen.getAllByText(/accounts found/)).toHaveLength(1)
  })

  it('shows loading, not the previous results, while a changed query is pending', async () => {
    const { user, box } = await open('ADMIN', {
      'GET /api/admin/accounts/lookup?q=ver': found(2),
      'GET /api/admin/accounts/lookup?q=vera': { json: { ok: true, truncated: false, results: [] }, delay: new Promise<void>((r) => setTimeout(r, 300)) },
    })
    await user.type(box, 'ver')
    await screen.findByRole('list', { name: 'Search results' })
    await user.type(box, 'a')
    expect(screen.queryByRole('list', { name: 'Search results' })).not.toBeInTheDocument()
    expect(screen.getByText('Searching…')).toBeInTheDocument()
  })

  it('Search with the same query after an error, and Retry, re-request', async () => {
    let n = 0
    const { user, box, calls } = await open('ADMIN', {
      'GET /api/admin/accounts/lookup?q=ver': () => {
        n += 1
        return n < 3 ? { status: 500, json: envelope('SERVER_ERROR', 'Boom.') } : (found(1) as Reply)
      },
    })
    await user.type(box, 'ver')
    await screen.findByRole('alert')
    expect(lookups(calls)).toHaveLength(1)
    await user.click(screen.getByRole('button', { name: 'Search' }))
    await waitFor(() => expect(lookups(calls)).toHaveLength(2))
    await user.click(await screen.findByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(lookups(calls)).toHaveLength(3))
    expect(await screen.findByText(/Vera 0/)).toBeInTheDocument()
  })

  it('ignores an older response that arrives after a newer one', async () => {
    const { user, box } = await open('ADMIN', {
      'GET /api/admin/accounts/lookup?q=ver': { ...(found(1) as Reply), delay: new Promise<void>((r) => setTimeout(r, 600)) },
      'GET /api/admin/accounts/lookup?q=vera': found(0),
    })
    await user.type(box, 'ver')
    await new Promise((r) => setTimeout(r, 350)) // the first request is now in flight
    await user.type(box, 'a')
    expect(await screen.findByText('No accounts found')).toBeInTheDocument()
    await new Promise((r) => setTimeout(r, 400)) // the older response has arrived by now
    expect(screen.getByText('No accounts found')).toBeInTheDocument()
    expect(screen.queryByText(/Vera 0/)).not.toBeInTheDocument()
  })

  it('shows the server message for 403 and the field message for 400', async () => {
    const { user, box } = await open('ADMIN', {
      'GET /api/admin/accounts/lookup?q=aaa': { status: 403, json: envelope('FORBIDDEN', 'You may not search accounts.') },
      'GET /api/admin/accounts/lookup?q=bbb': { status: 400, json: { ok: false, code: 'VALIDATION_FAILED', message: 'Invalid.', errors: { q: 'Enter 2 to 100 characters.' } } },
    })
    await user.type(box, 'aaa')
    expect(await screen.findByRole('alert')).toHaveTextContent('You may not search accounts.')
    await user.clear(box)
    await user.type(box, 'bbb')
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Enter 2 to 100 characters.'))
  })
})
