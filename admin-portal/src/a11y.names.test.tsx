import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { envelope, installFetch, setCsrfCookie } from './test/fetchMock'
import type { Handler } from './test/fetchMock'
import { fakeAccount, fakeConfig } from './test/fixtures'
import { renderApp } from './test/render'

// Every input, select and textarea on every page (and in every dialog form) has an accessible name. jest-dom's
// toHaveAccessibleName() with no argument fails for an empty name.
const CONTROLS = 'input:not([type="hidden"]), select, textarea'

function expectAllNamed(where: ParentNode = document) {
  const controls = [...where.querySelectorAll<HTMLElement>(CONTROLS)]
  expect(controls.length, 'the page should have form controls').toBeGreaterThan(0)
  for (const control of controls) {
    expect(control, `unnamed control: <${control.tagName.toLowerCase()} id="${control.id}" name="${control.getAttribute('name')}">`).toHaveAccessibleName()
  }
}

describe('expectAllNamed itself', () => {
  it('fails for an unnamed input, select and textarea, and passes for labelled ones', () => {
    const { container, unmount } = render(<input />)
    expect(() => expectAllNamed(container)).toThrow()
    unmount()
    const selectCase = render(<select><option>a</option></select>)
    expect(() => expectAllNamed(selectCase.container)).toThrow()
    selectCase.unmount()
    const areaCase = render(<textarea />)
    expect(() => expectAllNamed(areaCase.container)).toThrow()
    areaCase.unmount()
    const ok = render(<><label htmlFor="x">Name</label><input id="x" /></>)
    expect(() => expectAllNamed(ok.container)).not.toThrow()
  })
})

const anonymousMe: Handler = { status: 401, json: envelope('AUTHENTICATION_REQUIRED', 'Authentication required.') }
const meAs = (over = {}): Handler => ({ json: { ok: true, account: fakeAccount(over) } })
const page = (results: unknown[]): Handler => ({ json: { ok: true, count: results.length, next: null, previous: null, results } })

const staff = {
  id: 11, name: 'Vera Volunteer', email: 'vera@example.invalid', phone: null, role: 'VOLUNTEER', participant_type: 'STAFF',
  state: 'ACTIVE', security_state: 'NONE', unique_user_id: null, created_at: '2026-12-01T00:00:00+00:00',
}
const applicant = {
  id: 5, name: 'Ext Applicant', email: 'e@example.invalid', phone: null, institution: null, city: null, year: null, program: null,
  state: 'PENDING_APPROVAL', submitted_at: '2026-12-01T10:00:00+00:00', id_document: null,
}

describe('public and restricted pages', () => {
  it.each(['/login', '/reset-password', '/setup-password?token=fake-token'])('%s', async (path) => {
    installFetch({ 'GET /api/auth/me': anonymousMe })
    renderApp(path)
    await screen.findByRole('heading')
    await waitFor(() => expect(document.querySelectorAll(CONTROLS).length).toBeGreaterThan(0))
    expectAllNamed()
  })

  it.each([
    ['/change-password', 'MUST_CHANGE_PASSWORD'],
    ['/forced-reset', 'FORCE_PASSWORD_RESET'],
  ])('%s', async (path, security_state) => {
    installFetch({ 'GET /api/auth/me': meAs({ security_state }) })
    renderApp(path)
    await waitFor(() => expect(document.querySelectorAll(CONTROLS).length).toBeGreaterThan(0))
    expectAllNamed()
  })
})

describe('the reset flow, every step', () => {
  it('request, verify and complete', async () => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': anonymousMe,
      'POST /api/auth/password/reset/request': { json: { ok: true, message: 'sent' } },
      'POST /api/auth/password/reset/verify': { json: { ok: true, reset_token: 'fake-reset-token', expires_at: '2030-01-01T00:00:00+00:00' } },
    })
    const user = userEvent.setup()
    renderApp('/reset-password')
    await user.type(await screen.findByLabelText('ID or email'), 'someone@example.invalid')
    expectAllNamed()
    await user.click(screen.getByRole('button', { name: /send|request|continue/i }))
    await user.type(await screen.findByLabelText('Code'), '123456')
    expectAllNamed()
    await user.click(screen.getByRole('button', { name: /verify|continue/i }))
    await screen.findByLabelText('New password')
    expectAllNamed()
    expect(screen.getByLabelText('Confirm new password')).toBeInTheDocument()
  })
})

describe('signed-in pages', () => {
  it('my activity', async () => {
    installFetch({ 'GET /api/auth/me': meAs(), 'GET /api/audit/mine?page=1&page_size=25': page([]) })
    renderApp('/my-activity')
    await screen.findByRole('heading', { name: 'My activity' })
    expectAllNamed()
  })

  it('accounts, with the create, reason, role, credential and permissions dialogs open', async () => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': meAs(),
      'GET /api/admin/accounts?page=1&page_size=25': page([staff]),
      'GET /api/admin/accounts/11/grants?page=1&page_size=10': page([]),
    })
    const user = userEvent.setup()
    renderApp('/accounts')
    await screen.findByText('Vera Volunteer')
    expectAllNamed()
    for (const [button, title] of [
      ['Create account', 'Create staff account'],
      ['Suspend: Vera Volunteer', 'Suspend Vera Volunteer'],
      ['Change role: Vera Volunteer', 'Change role: Vera Volunteer'],
      ['Credential setup: Vera Volunteer', 'Credential setup: Vera Volunteer'],
      ['Force password reset: Vera Volunteer', 'Force password reset: Vera Volunteer'],
      ['Permissions: Vera Volunteer', 'Permissions: Vera Volunteer'],
    ] as const) {
      await user.click(screen.getByRole('button', { name: button }))
      const dialog = await screen.findByRole('dialog', { name: title })
      await waitFor(() => expect(within(dialog).queryByText('Loading…')).not.toBeInTheDocument())
      expectAllNamed(dialog)
      await user.click(within(dialog).getAllByRole('button', { name: /Cancel|Close/ })[0] as HTMLElement)
    }
  })

  it('external approvals, with the decision dialog open', async () => {
    installFetch({ 'GET /api/auth/me': meAs(), 'GET /api/admin/accounts/external?page=1&page_size=25': page([applicant]) })
    const user = userEvent.setup()
    renderApp('/approvals')
    await screen.findByText('Ext Applicant')
    await user.click(screen.getByRole('button', { name: 'Approve: Ext Applicant' }))
    expectAllNamed(await screen.findByRole('dialog'))
  })

  it('the Reject dialog and the revoke confirmation', async () => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': meAs(),
      'GET /api/admin/accounts/external?page=1&page_size=25': page([applicant]),
    })
    const user = userEvent.setup()
    renderApp('/approvals')
    await screen.findByText('Ext Applicant')
    await user.click(screen.getByRole('button', { name: 'Reject: Ext Applicant' }))
    expectAllNamed(await screen.findByRole('dialog', { name: 'Reject Ext Applicant' }))
  })

  it('the revoke confirmation form', async () => {
    installFetch({
      'GET /api/auth/me': meAs(),
      'GET /api/admin/accounts?page=1&page_size=25': page([staff]),
      'GET /api/admin/accounts/11/grants?page=1&page_size=10': page([
        { id: 90, account_id: 11, permission: 'PROCTOR', scope: null, granted_by: 1, granted_at: null, expires_at: null, revoked_by: null, revoked_at: null, status: 'ACTIVE' },
      ]),
    })
    const user = userEvent.setup()
    renderApp('/accounts')
    await screen.findByText('Vera Volunteer')
    await user.click(screen.getByRole('button', { name: 'Permissions: Vera Volunteer' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(await within(dialog).findByRole('button', { name: 'Revoke Proctor: Vera Volunteer' }))
    expect(within(dialog).getByRole('heading', { name: /Revoke Proctor/ })).toBeInTheDocument()
    expectAllNamed(dialog)
  })

  it('audit log', async () => {
    installFetch({ 'GET /api/auth/me': meAs(), 'GET /api/admin/audit?page=1&page_size=25': page([]) })
    renderApp('/audit')
    await screen.findByText('No audit records match.')
    expectAllNamed()
  })

  it('settings', async () => {
    installFetch({ 'GET /api/auth/me': meAs(), 'GET /api/admin/config': { json: { ok: true, config: fakeConfig(), version: 1 } } })
    renderApp('/settings')
    await screen.findByLabelText('Reason')
    expectAllNamed()
    // 23 integer settings + the coin expiry date-time + its "No expiry" checkbox + the reason (slice 4.4a: was 22 + 1)
    // Slice 4.4b (plan section 12): + the approval threshold input and its "No threshold" checkbox, 26 -> 28.
    // Slice 4.12a: + the four redemption limits, 28 -> 32.
    // Slice 4.5: + the payment pending timeout, 32 -> 33.
    // Slice 4.6a1: + the unpaid registration hold, 33 -> 34.
    // Slice 4.13a: the two accommodation limits join the settings controls, 34 -> 36.
    // Slice 4.7b1: + the announcement email rate, 36 -> 37.
    // Slice 4.11a1b: + the Top-ups group (rate, minimum, maximum and the limiter pair), 37 -> 42.
    // Slice 4.6c1: + the two team lookup limits, 42 -> 44.
    // Slice 4.11b2: + the "Close top-ups" checkbox (FR-TOP-6c), 44 -> 45.
    // Slice 4.9b: + the three challenge settings, 45 -> 48.
    // Slice 4.15b: + the personal-data retention field, 48 -> 49.
    // Slice 4.11b2: + the stock guard margin (FR-TOP-6b), 49 -> 50.
    // ED-C32: + the go-live date-time and its "Not set" checkbox, 50 -> 52.
    expect(document.querySelectorAll(CONTROLS).length).toBe(52)
  })

  it('the scan-or-enter demo', async () => {
    installFetch({ 'GET /api/auth/me': meAs() })
    renderApp('/dev/scan')
    await screen.findByRole('heading', { name: 'Scan or enter (demo)' })
    expectAllNamed()
  })
})
