import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { AccountSummary } from '../../api/accounts'
import { actionsFor, mechanismsFor } from '../../auth/accountActions'
import { REASON_GUIDANCE } from '../../components/ReasonField'
import { installFetch, setCsrfCookie } from '../../test/fetchMock'
import { fakeAccount, fakeConfig } from '../../test/fixtures'
import { renderApp } from '../../test/render'

const row = (over: Partial<AccountSummary> = {}): AccountSummary => ({
  id: 5, name: 'Row Person', email: 'r@example.invalid', phone: null, role: 'VOLUNTEER', participant_type: 'STAFF',
  state: 'ACTIVE', security_state: 'NONE', unique_user_id: null, created_at: '2026-12-01T00:00:00+00:00', is_self: false, ...over,
})
const LIST = 'GET /api/admin/accounts?page=1&page_size=25'
const list = (rows: AccountSummary[]) => ({ json: { ok: true, count: rows.length, next: null, previous: null, results: rows } })

describe('self-row actions (SD-97, SD-104)', () => {
  it('actionsFor hides suspend and role on the own row, keeps force reset and the setup link; other rows unchanged', () => {
    expect(actionsFor('ADMIN', row({ is_self: true, role: 'ADMIN' }))).toEqual(['credential', 'force-reset'])
    expect(actionsFor('ADMIN', row({ is_self: false, role: 'ADMIN' }))).toEqual(['suspend', 'role', 'credential', 'force-reset'])
    expect(actionsFor('ADMIN', row({ is_self: true, security_state: 'PENDING_PASSWORD_SETUP' }))).toEqual(['reissue-link'])
  })

  it('offers no temporary password on the own row', () => {
    expect(mechanismsFor('ADMIN', true)).toEqual(['SETUP_LINK'])
    expect(mechanismsFor('ADMIN', false)).toEqual(['SETUP_LINK', 'TEMPORARY_PASSWORD'])
  })

  it('the Accounts table shows no Suspend or Change role on the own row but does on the others', async () => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': { json: { ok: true, account: fakeAccount({ role: 'ADMIN' }) } },
      [LIST]: list([row({ id: 1, name: 'Me Myself', role: 'ADMIN', is_self: true }), row({ id: 2, name: 'Other Person' })]),
    })
    const user = userEvent.setup()
    renderApp('/accounts')
    await screen.findByText('Me Myself')
    const names = (who: string) => screen.queryAllByRole('button').map((b) => b.getAttribute('aria-label') ?? '').filter((l) => l.endsWith(`: ${who}`)).map((l) => l.split(':')[0])
    expect(names('Me Myself')).not.toContain('Suspend')
    expect(names('Me Myself')).not.toContain('Change role')
    expect(names('Me Myself')).toEqual(expect.arrayContaining(['Credential setup', 'Force password reset']))
    expect(names('Other Person')).toEqual(expect.arrayContaining(['Suspend', 'Change role']))
    // The own-row credential dialog offers the setup link only.
    await user.click(screen.getByRole('button', { name: 'Credential setup: Me Myself' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).queryByRole('radio')).not.toBeInTheDocument()
  })
})

describe('SD-93 reason guidance', () => {
  async function openDialog(button: string, route: string, rows: AccountSummary[]) {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': { json: { ok: true, account: fakeAccount({ role: 'ADMIN' }) } },
      [LIST]: list(rows),
      'GET /api/admin/config': { json: { ok: true, config: fakeConfig(), version: 1 } },
    })
    const user = userEvent.setup()
    renderApp(route)
    await user.click(await screen.findByRole('button', { name: button }))
    return screen.findByRole('dialog')
  }

  it.each([
    ['Suspend: Row Person', row()],
    ['Reinstate: Row Person', row({ state: 'SUSPENDED' })],
    ['Force password reset: Row Person', row()],
    ['Change role: Row Person', row()],
  ])('%s: the reason field is described by the guidance', async (button, account) => {
    const dialog = await openDialog(button, '/accounts', [account])
    expectGuidance(within(dialog).getByLabelText('Reason'))
  })

  it('external decision: the reason field is described by the guidance', async () => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': { json: { ok: true, account: fakeAccount({ role: 'ADMIN' }) } },
      'GET /api/admin/accounts/external?page=1&page_size=25': {
        json: {
          ok: true, count: 1, next: null, previous: null,
          results: [{ id: 5, name: 'Ext Applicant', email: 'ext@example.invalid', phone: null, institution: 'Fake Institute', city: 'Faketown', year: '2', program: null, state: 'PENDING_APPROVAL', submitted_at: '2026-12-01T10:00:00+00:00', id_document: null }],
        },
      },
    })
    const user = userEvent.setup()
    renderApp('/approvals')
    await user.click(await screen.findByRole('button', { name: 'Approve: Ext Applicant' }))
    expectGuidance(within(await screen.findByRole('dialog')).getByLabelText('Reason'))
  })

  it('permission revoke: the reason field is described by the guidance', async () => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': { json: { ok: true, account: fakeAccount({ role: 'ADMIN' }) } },
      [LIST]: list([row()]),
      'GET /api/admin/accounts/5/grants?page=1&page_size=10': {
        json: {
          ok: true, count: 1, next: null, previous: null,
          results: [{ id: 90, account_id: 5, permission: 'PROCTOR', scope: null, granted_by: 1, granted_at: '2026-12-02T10:00:00+05:30', expires_at: null, revoked_by: null, revoked_at: null, status: 'ACTIVE' }],
        },
      },
    })
    const user = userEvent.setup()
    renderApp('/accounts')
    await user.click(await screen.findByRole('button', { name: 'Permissions: Row Person' }))
    await user.click(await screen.findByRole('button', { name: 'Revoke Proctor: Row Person' }))
    expectGuidance(within(await screen.findByRole('dialog')).getByLabelText(/^Reason/))
  })

  it('settings change: the reason field is described by the guidance', async () => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': { json: { ok: true, account: fakeAccount({ role: 'ADMIN' }) } },
      'GET /api/admin/config': { json: { ok: true, config: fakeConfig(), version: 1 } },
    })
    renderApp('/settings')
    expectGuidance(await screen.findByLabelText('Reason'))
  })

  it('the shared guidance constant is what the reason fields render', () => {
    expect(REASON_GUIDANCE).toMatch(/^Describe the action and its grounds/)
    expect(REASON_GUIDANCE).toMatch(/Never include passwords, codes or other credentials/)
  })
})

function expectGuidance(field: HTMLElement) {
  const ids = (field.getAttribute('aria-describedby') ?? '').split(' ')
  const text = ids.map((id) => document.getElementById(id)?.textContent ?? '').join(' ')
  expect(text).toContain(REASON_GUIDANCE)
}
