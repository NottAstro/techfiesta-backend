import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { accountsQuery, suspendAccount } from '../../api/accounts'
import type { AccountSummary } from '../../api/accounts'
import { pathId } from '../../api/query'
import type { Role } from '../../api/types'
import { actionsFor } from '../../auth/accountActions'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler, Reply } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'

const LIST = 'GET /api/admin/accounts?page=1&page_size=25'
const FAKE_TEMP = 'fake-temp-pw-7Qx'
const LAST_ADMIN = 'This is the last active Admin.' // LAST_ADMIN_MESSAGE in backend/apps/accounts/admin_set.py

function staff(over: Partial<AccountSummary> = {}): AccountSummary {
  return {
    id: 11,
    name: 'Vera Volunteer',
    email: 'vera@example.invalid',
    phone: null,
    role: 'VOLUNTEER',
    participant_type: 'STAFF',
    state: 'ACTIVE',
    security_state: 'NONE',
    unique_user_id: null,
    created_at: '2026-12-01T00:00:00+00:00',
    is_self: false,
    ...over,
  }
}

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const page = (rows: AccountSummary[], count = rows.length): Reply => ({
  json: { ok: true, count, next: null, previous: null, results: rows },
})
const account = (a: AccountSummary): Reply => ({ json: { ok: true, account: a } })

/** A small stateful "server": the list route reads `rows`, and action routes mutate it. */
function server(rows: AccountSummary[]) {
  const db = { rows: rows.map((r) => ({ ...r })) }
  const update = (id: number, patch: Partial<AccountSummary>) => {
    db.rows = db.rows.map((r) => (r.id === id ? { ...r, ...patch } : r))
    return db.rows.find((r) => r.id === id) as AccountSummary
  }
  return { db, update, list: (): Reply => page(db.rows) }
}

async function open(
  role: Role,
  rows: AccountSummary[],
  routes: (s: ReturnType<typeof server>) => Record<string, Handler> = () => ({}),
) {
  setCsrfCookie('tok')
  const s = server(rows)
  const fetch = installFetch({ 'GET /api/auth/me': meAs(role), [LIST]: s.list, ...routes(s) })
  const user = userEvent.setup()
  renderApp('/accounts')
  await screen.findByRole('heading', { name: 'Accounts' })
  await waitFor(() => expect(screen.queryByText('Loading…')).not.toBeInTheDocument())
  return { ...fetch, user, ...s }
}

const buttonNames = (name: string) =>
  screen
    .queryAllByRole('button')
    .map((b) => b.getAttribute('aria-label') ?? '')
    .filter((l) => l.endsWith(`: ${name}`))
    .map((l) => l.split(':')[0])

const rowOf = (name: string) => screen.getByText(name, { selector: 'td' }).closest('tr') as HTMLElement

describe('role-based actions', () => {
  it('Admin: full actions per state; one clear action for pending setup; none the backend refuses', async () => {
    await open('ADMIN', [
      staff({ id: 1, name: 'Active Staff' }),
      staff({ id: 2, name: 'Suspended Staff', state: 'SUSPENDED' }),
      staff({ id: 3, name: 'Pending Staff', security_state: 'PENDING_PASSWORD_SETUP' }),
      staff({ id: 6, name: 'Suspended Pending', state: 'SUSPENDED', security_state: 'PENDING_PASSWORD_SETUP' }),
      staff({ id: 4, name: 'Some Participant', role: 'PARTICIPANT', participant_type: 'NMIMS' }),
    ])
    expect(await screen.findByText('Active Staff')).toBeInTheDocument()
    expect(buttonNames('Active Staff')).toEqual(['Suspend', 'Change role', 'Credential setup', 'Force password reset', 'Permissions'])
    expect(buttonNames('Suspended Staff')).toEqual(['Reinstate', 'Change role', 'Force password reset', 'Permissions'])
    expect(buttonNames('Pending Staff')).toEqual(['Suspend', 'Change role', 'Reissue setup link instead', 'Permissions'])
    // credential-setup needs an ACTIVE account and force-reset is refused for pending setup: nothing offered.
    expect(buttonNames('Suspended Pending')).toEqual(['Reinstate', 'Change role', 'Permissions'])
    expect(buttonNames('Some Participant')).toEqual(['Suspend'])
    expect(screen.getByRole('button', { name: 'Create account' })).toBeInTheDocument()
  })

  it('actionsFor: Event Coordinator only on Volunteers, never role or force reset', () => {
    expect(actionsFor('EVENT_COORDINATOR', staff())).toEqual(['suspend', 'credential'])
    expect(actionsFor('EVENT_COORDINATOR', staff({ role: 'VENDOR' }))).toEqual([])
    expect(actionsFor('EVENT_COORDINATOR', staff({ security_state: 'PENDING_PASSWORD_SETUP' }))).toEqual([
      'suspend',
      'reissue-link',
    ])
    expect(actionsFor('VOLUNTEER', staff())).toEqual([])
  })

  it('Event Coordinator: only Volunteer rows get actions, setup links only, Volunteer-only create', async () => {
    const { user } = await open('EVENT_COORDINATOR', [
      staff({ id: 1, name: 'Vol One' }),
      staff({ id: 2, name: 'Other Admin', role: 'ADMIN' }),
    ])
    expect(buttonNames('Vol One')).toEqual(['Suspend', 'Credential setup', 'Permissions'])
    expect(buttonNames('Other Admin')).toEqual([])
    expect(screen.queryByLabelText('Role')).not.toBeInTheDocument() // no role filter for a Coordinator
    await user.click(screen.getByRole('button', { name: 'Credential setup: Vol One' }))
    const dialog = await screen.findByRole('dialog', { name: 'Credential setup: Vol One' })
    expect(within(dialog).queryByLabelText(/temporary password/i)).not.toBeInTheDocument()
    expect(within(dialog).getByText(/setup links only/)).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await user.click(screen.getByRole('button', { name: 'Create account' }))
    const create = await screen.findByRole('dialog', { name: 'Create staff account' })
    expect(within(create).getAllByRole('option').map((o) => o.textContent)).toEqual(['Volunteer'])
  })

  it('a role without MANAGE_VOLUNTEERS sees "No access" on /accounts and no request is made', async () => {
    setCsrfCookie('tok')
    // No list route is registered: an unmatched request would fail the test in afterEach.
    installFetch({ 'GET /api/auth/me': meAs('VOLUNTEER') })
    renderApp('/accounts')
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Create account' })).not.toBeInTheDocument()
  })
})

describe('requests', () => {
  it('create: needs a chosen role, posts name/email/role only, then reloads the list quietly', async () => {
    let listCalls = 0
    let release: () => void = () => undefined
    const gate = new Promise<void>((resolve) => {
      release = resolve
    })
    const created = staff({
      id: 50,
      name: 'New Person',
      email: 'new@example.invalid',
      role: 'COIN_MANAGER',
      security_state: 'PENDING_PASSWORD_SETUP',
    })
    const { calls, user, db } = await open('ADMIN', [staff()], (s) => ({
      [LIST]: () => {
        listCalls += 1
        // The reload after the create is held back, so the test can see the table stays on screen meanwhile.
        return listCalls === 2 ? { ...s.list(), delay: gate } : s.list()
      },
      'POST /api/admin/accounts': () => {
        s.db.rows.push(created)
        return { status: 201, json: { ok: true, account: created } }
      },
    }))
    expect(db.rows).toHaveLength(1)
    await user.click(screen.getByRole('button', { name: 'Create account' }))
    const dialog = await screen.findByRole('dialog', { name: 'Create staff account' })
    expect(within(dialog).getByLabelText('Role')).toHaveValue('') // never defaults to a privileged role
    expect(within(dialog).getAllByRole('option')[0]).toHaveTextContent('Choose a role')
    await user.type(within(dialog).getByLabelText('Name'), 'New Person')
    await user.type(within(dialog).getByLabelText('Email'), 'new@example.invalid')
    await user.click(within(dialog).getByRole('button', { name: 'Create account' }))
    expect(within(dialog).getByLabelText('Role')).toHaveAccessibleDescription('Choose a role.')
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    await user.selectOptions(within(dialog).getByLabelText('Role'), 'COIN_MANAGER')
    await user.click(within(dialog).getByRole('button', { name: 'Create account' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    const post = calls.find((c) => c.method === 'POST')
    expect(post?.path).toBe('/api/admin/accounts')
    expect(post?.body).toEqual({ name: 'New Person', email: 'new@example.invalid', role: 'COIN_MANAGER' })
    expect(post?.headers.get('X-CSRFToken')).toBe('tok')
    // Reload in flight: the old table is still there (no "Loading…"), the new row is not yet.
    await waitFor(() => expect(listCalls).toBe(2))
    expect(screen.queryByText('Loading…')).not.toBeInTheDocument()
    expect(screen.getByText('Vera Volunteer')).toBeInTheDocument()
    expect(screen.queryByText('New Person')).not.toBeInTheDocument()
    release()
    expect(await screen.findByText('New Person')).toBeInTheDocument()
    expect(await screen.findByText('Account created. A setup link has been emailed.')).toBeInTheDocument()
  })

  it('create includes phone when given', async () => {
    const { calls, user } = await open('ADMIN', [], () => ({
      'POST /api/admin/accounts': { status: 201, json: { ok: true, account: staff() } },
    }))
    await user.click(await screen.findByRole('button', { name: 'Create account' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Name'), 'A B')
    await user.type(within(dialog).getByLabelText('Email'), 'a@example.invalid')
    await user.selectOptions(within(dialog).getByLabelText('Role'), 'VENDOR')
    await user.type(within(dialog).getByLabelText('Phone (optional)'), '9000000000')
    await user.click(within(dialog).getByRole('button', { name: 'Create account' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true))
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({
      name: 'A B',
      email: 'a@example.invalid',
      role: 'VENDOR',
      phone: '9000000000',
    })
  })

  it('suspend and reinstate post the reason and update only that row', async () => {
    const { calls, user } = await open(
      'ADMIN',
      [staff({ id: 7, name: 'Row Seven' }), staff({ id: 8, name: 'Row Eight' })],
      (s) => ({
        'POST /api/admin/accounts/7/suspend': () => account(s.update(7, { state: 'SUSPENDED' })),
        'POST /api/admin/accounts/7/reinstate': () => account(s.update(7, { state: 'ACTIVE' })),
      }),
    )
    await user.click(screen.getByRole('button', { name: 'Suspend: Row Seven' }))
    const dialog = await screen.findByRole('dialog', { name: 'Suspend Row Seven' })
    await user.type(within(dialog).getByLabelText('Reason'), 'fake reason one')
    await user.click(within(dialog).getByRole('button', { name: 'Suspend' }))
    expect(await screen.findByRole('button', { name: 'Reinstate: Row Seven' })).toBeInTheDocument()
    expect(within(rowOf('Row Seven')).getByText('Suspended')).toBeInTheDocument()
    // The second row is untouched.
    expect(within(rowOf('Row Eight')).getByText('Active')).toBeInTheDocument()
    expect(buttonNames('Row Eight')).toEqual(['Suspend', 'Change role', 'Credential setup', 'Force password reset', 'Permissions'])
    await user.click(screen.getByRole('button', { name: 'Reinstate: Row Seven' }))
    await user.type(await screen.findByLabelText('Reason'), 'fake reason two')
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Reinstate' }))
    expect(await screen.findByRole('button', { name: 'Suspend: Row Seven' })).toBeInTheDocument()
    expect(calls.filter((c) => c.method === 'POST').map((c) => [c.path, c.body])).toEqual([
      ['/api/admin/accounts/7/suspend', { reason: 'fake reason one' }],
      ['/api/admin/accounts/7/reinstate', { reason: 'fake reason two' }],
    ])
  })

  it('role change: warns, needs a chosen role, posts {role, reason}, updates only that row', async () => {
    const { calls, user } = await open(
      'ADMIN',
      [staff({ id: 8, name: 'Row Eight' }), staff({ id: 9, name: 'Row Nine' })],
      (s) => ({ 'POST /api/admin/accounts/8/role': () => account(s.update(8, { role: 'VENDOR' })) }),
    )
    await user.click(screen.getByRole('button', { name: 'Change role: Row Eight' }))
    const dialog = await screen.findByRole('dialog', { name: 'Change role: Row Eight' })
    expect(within(dialog).getByText(/signs the user out everywhere/)).toBeInTheDocument()
    expect(within(dialog).getByText(/revokes any permission grants the new role cannot hold/)).toBeInTheDocument()
    expect(within(dialog).queryByRole('option', { name: 'Volunteer' })).not.toBeInTheDocument() // the current role
    expect(within(dialog).getByLabelText('New role')).toHaveValue('')
    await user.type(within(dialog).getByLabelText('Reason'), 'fake reason')
    await user.click(within(dialog).getByRole('button', { name: 'Change role' }))
    expect(within(dialog).getByLabelText('New role')).toHaveAccessibleDescription('Choose a role.')
    await user.selectOptions(within(dialog).getByLabelText('New role'), 'VENDOR')
    await user.click(within(dialog).getByRole('button', { name: 'Change role' }))
    await waitFor(() => expect(within(rowOf('Row Eight')).getByText('Vendor')).toBeInTheDocument())
    expect(within(rowOf('Row Nine')).getByText('Volunteer')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ role: 'VENDOR', reason: 'fake reason' })
  })

  it('force reset posts the reason and merges the partial response into only that row', async () => {
    const { calls, user } = await open(
      'ADMIN',
      [staff({ id: 9, name: 'Row Nine' }), staff({ id: 10, name: 'Row Ten' })],
      (s) => ({
        'POST /api/admin/accounts/9/force-password-reset': () => {
          s.update(9, { security_state: 'FORCE_PASSWORD_RESET' })
          return { json: { ok: true, account: { id: 9, security_state: 'FORCE_PASSWORD_RESET' } } }
        },
      }),
    )
    await user.click(screen.getByRole('button', { name: 'Force password reset: Row Nine' }))
    await user.type(await screen.findByLabelText('Reason'), 'fake reason')
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Force reset' }))
    expect(await screen.findByText('Password reset required', { selector: 'td' })).toBeInTheDocument()
    expect(within(rowOf('Row Nine')).getByText('vera@example.invalid')).toBeInTheDocument() // rest of row kept
    expect(within(rowOf('Row Ten')).getByText('Normal')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ reason: 'fake reason' })
  })

  it('a pending-setup account offers one action, "reissue setup link instead", which posts SETUP_LINK', async () => {
    const { calls, user } = await open(
      'ADMIN',
      [staff({ id: 5, name: 'Pend', security_state: 'PENDING_PASSWORD_SETUP' })],
      () => ({
        'POST /api/admin/accounts/5/credential-setup': {
          json: { ok: true, mechanism: 'SETUP_LINK', expires_at: null, validity_hours: 72 },
        },
      }),
    )
    expect(buttonNames('Pend')).not.toContain('Credential setup')
    await user.click(screen.getByRole('button', { name: 'Reissue setup link instead: Pend' }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Issue' }))
    expect(await screen.findByText(/valid for 72 hours from sending/)).toBeInTheDocument()
    expect(screen.queryByText(/Expires at/)).not.toBeInTheDocument() // expires_at is null
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ mechanism: 'SETUP_LINK' })
  })
})

describe('one-time temporary password', () => {
  async function issue() {
    const ctx = await open(
      'ADMIN',
      [staff({ id: 3, name: 'Temp Target', security_state: 'PENDING_PASSWORD_SETUP' }), staff({ id: 4, name: 'Other Row' })],
      (s) => ({
        'POST /api/admin/accounts/3/credential-setup': () => {
          s.update(3, { security_state: 'MUST_CHANGE_PASSWORD' })
          return {
            json: {
              ok: true,
              mechanism: 'TEMPORARY_PASSWORD',
              expires_at: '2026-12-10T10:00:00+00:00',
              temporary_password: FAKE_TEMP,
            },
          }
        },
      }),
    )
    await ctx.user.click(screen.getByRole('button', { name: 'Reissue setup link instead: Temp Target' }))
    const dialog = await screen.findByRole('dialog', { name: 'Credential setup: Temp Target' })
    await ctx.user.click(within(dialog).getByLabelText('Issue a temporary password'))
    expect(within(dialog).getByText(/supersedes the pending setup link \(OD-35/)).toBeInTheDocument()
    await ctx.user.click(within(dialog).getByRole('button', { name: 'Issue' }))
    return { ...ctx, dialog }
  }

  it('shows it once as plain text, never in a toast or the URL, and removes it on close and re-open', async () => {
    const { user, dialog, calls } = await issue()
    expect(await within(dialog).findByText(FAKE_TEMP)).toBeInTheDocument()
    expect(within(dialog).getByText(/Temporary password for Temp Target/)).toHaveFocus()
    expect(within(dialog).getByText(/Expires at .*IST/)).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ mechanism: 'TEMPORARY_PASSWORD' })
    // The list reloaded for the new security state; the other row is untouched.
    expect(await screen.findByText('Must change password', { selector: 'td' })).toBeInTheDocument()
    expect(within(rowOf('Other Row')).getByText('Normal')).toBeInTheDocument()
    // The URL and every live region stay free of the secret.
    expect(screen.getByTestId('location').textContent).not.toContain(FAKE_TEMP)
    for (const region of document.querySelectorAll('.toast')) expect(region.textContent).not.toContain(FAKE_TEMP)
    await user.click(within(dialog).getByRole('button', { name: 'Close' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(document.body.textContent).not.toContain(FAKE_TEMP)
    // Re-open: a fresh form, no password anywhere.
    await user.click(screen.getByRole('button', { name: 'Credential setup: Temp Target' }))
    const again = await screen.findByRole('dialog', { name: 'Credential setup: Temp Target' })
    expect(within(again).getByRole('button', { name: 'Issue' })).toBeInTheDocument()
    expect(document.body.textContent).not.toContain(FAKE_TEMP)
  })

  it('ignores a backdrop click and Esc while the password is shown (AUD-22); Close discards it', async () => {
    const { dialog } = await issue()
    await within(dialog).findByText(FAKE_TEMP)
    dialog.getBoundingClientRect = () => ({
      left: 100,
      right: 300,
      top: 100,
      bottom: 300,
      width: 200,
      height: 200,
      x: 100,
      y: 100,
      toJSON: () => ({}),
    })
    fireEvent.click(dialog, { clientX: 5, clientY: 5 }) // outside the box: a backdrop click
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(within(dialog).getByText(FAKE_TEMP)).toBeInTheDocument()
    fireEvent(dialog, new Event('cancel', { cancelable: true })) // Esc: swallowed, and said so
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(within(dialog).getByText(FAKE_TEMP)).toBeInTheDocument()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Close' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(document.body.textContent).not.toContain(FAKE_TEMP)
  })

  it('does not copy automatically; only the explicit button writes to the clipboard', async () => {
    const { dialog, user } = await issue()
    await within(dialog).findByText(FAKE_TEMP)
    // Installed after userEvent.setup(), which replaces navigator.clipboard with its own stub.
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    expect(writeText).not.toHaveBeenCalled()
    await user.click(within(dialog).getByRole('button', { name: 'Copy password' }))
    expect(writeText).toHaveBeenCalledWith(FAKE_TEMP)
    expect(await within(dialog).findByText('Copied.')).toBeInTheDocument()
  })
})

describe('error mapping', () => {
  async function suspendWith(reply: Reply) {
    const ctx = await open('ADMIN', [staff({ id: 7, name: 'Row Seven' })], () => ({
      'POST /api/admin/accounts/7/suspend': reply,
    }))
    await ctx.user.click(screen.getByRole('button', { name: 'Suspend: Row Seven' }))
    const dialog = await screen.findByRole('dialog')
    await ctx.user.type(within(dialog).getByLabelText('Reason'), 'fake reason')
    await ctx.user.click(within(dialog).getByRole('button', { name: 'Suspend' }))
    return { ...ctx, dialog }
  }

  it('403 FORBIDDEN shows the server text in the dialog', async () => {
    await suspendWith({ status: 403, json: envelope('FORBIDDEN', 'You may manage Volunteer accounts only.') })
    expect(await screen.findByRole('alert')).toHaveTextContent('You may manage Volunteer accounts only.')
  })

  it('400 field error goes to the reason field', async () => {
    await suspendWith({
      status: 400,
      json: envelope('VALIDATION_FAILED', 'Bad.', { reason: 'This field may not be blank.' }),
    })
    await waitFor(() =>
      expect(screen.getByLabelText('Reason')).toHaveAccessibleDescription(/This field may not be blank\./),
    )
  })

  it('400 VALIDATION_FAILED with no field errors shows the server message', async () => {
    await suspendWith({ status: 400, json: envelope('VALIDATION_FAILED', 'The request is invalid.') })
    expect(await screen.findByRole('alert')).toHaveTextContent('The request is invalid.')
    expect(screen.queryByText(/highlighted/)).not.toBeInTheDocument()
  })

  it('409 last-Admin guard shows the real backend message form-level', async () => {
    await suspendWith({
      status: 409,
      json: envelope('VALIDATION_FAILED', 'This change would leave no active Admin.', { account: LAST_ADMIN }),
    })
    expect(await screen.findByRole('alert')).toHaveTextContent(LAST_ADMIN)
  })

  it('404 shows the server message', async () => {
    await suspendWith({ status: 404, json: envelope('NOT_FOUND', 'There is no such account.') })
    expect(await screen.findByRole('alert')).toHaveTextContent('There is no such account.')
  })

  it('400 errors.account on force reset of a pending account is shown form-level', async () => {
    const { user } = await open('ADMIN', [staff({ id: 4, name: 'Row Four' })], () => ({
      'POST /api/admin/accounts/4/force-password-reset': {
        status: 400,
        json: envelope('VALIDATION_FAILED', 'x', {
          account: 'This account has not set up its password yet. Reissue its setup link instead.',
        }),
      },
    }))
    await user.click(screen.getByRole('button', { name: 'Force password reset: Row Four' }))
    await user.type(await screen.findByLabelText('Reason'), 'fake reason')
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Force reset' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Reissue its setup link instead.')
  })

  it('create: errors.email goes to the email field', async () => {
    const { user } = await open('ADMIN', [], () => ({
      'POST /api/admin/accounts': {
        status: 400,
        json: envelope('VALIDATION_FAILED', 'x', { email: 'An account with this email already exists.' }),
      },
    }))
    await user.click(await screen.findByRole('button', { name: 'Create account' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Name'), 'A B')
    await user.type(within(dialog).getByLabelText('Email'), 'a@example.invalid')
    await user.selectOptions(within(dialog).getByLabelText('Role'), 'VENDOR')
    await user.click(within(dialog).getByRole('button', { name: 'Create account' }))
    await waitFor(() =>
      expect(within(dialog).getByLabelText('Email')).toHaveAccessibleDescription(
        'An account with this email already exists.',
      ),
    )
  })

  it('a 403 on the list is shown in-page without a Retry button', async () => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': meAs('ADMIN'),
      [LIST]: { status: 403, json: envelope('FORBIDDEN', 'You do not have permission.') },
    })
    renderApp('/accounts')
    expect(await screen.findByRole('alert')).toHaveTextContent('You do not have permission.')
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
  })

  it('429 in a dialog shows the countdown', async () => {
    await suspendWith({ status: 429, json: envelope('RATE_LIMITED'), headers: { 'Retry-After': '30' } })
    expect(await screen.findByText(/You can try again in 30 seconds/)).toBeInTheDocument()
  })
})

describe('filters and paging', () => {
  it('accountsQuery sends each known parameter once, encoded', () => {
    expect(accountsQuery({ role: 'VOLUNTEER', state: 'ACTIVE', q: ' a+b c ', page: 2, page_size: 25 })).toBe(
      '?role=VOLUNTEER&state=ACTIVE&q=a%2Bb%20c&page=2&page_size=25',
    )
    expect(accountsQuery({ q: '  ', page: 1 })).toBe('?page=1')
    const names = accountsQuery({ role: 'ADMIN', page: 1, page_size: 25 })
      .slice(1)
      .split('&')
      .map((p) => p.split('=')[0])
    expect(new Set(names).size).toBe(names.length)
  })

  it('applies filters from page 1 and pages with Next', async () => {
    const filtered = 'GET /api/admin/accounts?role=VOLUNTEER&state=ACTIVE&q=a%2Bb&page=1&page_size=25'
    const second = 'GET /api/admin/accounts?role=VOLUNTEER&state=ACTIVE&q=a%2Bb&page=2&page_size=25'
    const { calls, user } = await open('ADMIN', [staff()], () => ({
      [filtered]: page([staff({ name: 'Filtered One' })], 40),
      [second]: page([staff({ id: 99, name: 'Second Page' })], 40),
    }))
    await user.selectOptions(screen.getByLabelText('Role'), 'VOLUNTEER')
    await user.selectOptions(screen.getByLabelText('State'), 'ACTIVE')
    await user.type(screen.getByLabelText('Search name, email, SAP or ID'), 'a+b')
    await user.click(screen.getByRole('button', { name: 'Apply' }))
    await screen.findByText('Filtered One')
    await screen.findByText('Page 1 of 2')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText('Second Page')).toBeInTheDocument()
    expect(calls.at(-1)?.path).toBe('/api/admin/accounts?role=VOLUNTEER&state=ACTIVE&q=a%2Bb&page=2&page_size=25')
  })

  it('an out-of-range page (404) goes back to page 1', async () => {
    const p2 = 'GET /api/admin/accounts?page=2&page_size=25'
    const { calls, user } = await open('ADMIN', [staff()], () => ({
      [LIST]: page([staff({ name: 'First Page Row' })], 40),
      [p2]: { status: 404, json: envelope('NOT_FOUND', 'Invalid page.') },
    }))
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await waitFor(() => expect(calls.map((c) => c.path)).toContain('/api/admin/accounts?page=2&page_size=25'))
    await waitFor(() => expect(calls.at(-1)?.path).toBe('/api/admin/accounts?page=1&page_size=25'))
    expect(await screen.findByText('Page 1 of 2')).toBeInTheDocument()
    expect(screen.getByText('First Page Row')).toBeInTheDocument()
  })

  it('cells carry data-label for the small-screen card layout and human state labels', async () => {
    await open('ADMIN', [staff({ name: 'Card Person', security_state: 'MUST_CHANGE_PASSWORD' })])
    const cell = (await screen.findByText('Card Person')).closest('td')
    expect(cell).toHaveAttribute('data-label', 'Name')
    expect(within(rowOf('Card Person')).getByText('Must change password')).toBeInTheDocument()
  })

  it('the page is titled Accounts with a subtitle that says participants appear too', async () => {
    await open('ADMIN', [staff()])
    expect(screen.getByText(/Participants appear here too/)).toBeInTheDocument()
  })
})

describe('ids in URLs', () => {
  it.each([0, -1, 1.5, Number.NaN, Number.POSITIVE_INFINITY, 2 ** 60])('pathId refuses %s', (id) => {
    expect(() => pathId(id)).toThrow()
  })
  it('pathId passes a positive safe integer through', () => {
    expect(pathId(42)).toBe(42)
  })
  it('an unsafe id never reaches fetch', () => {
    const { fetchStub } = installFetch({})
    expect(() => suspendAccount(0, 'x')).toThrow()
    expect(fetchStub).not.toHaveBeenCalled()
  })
})

describe('dialog accessibility', () => {
  it('is labelled by its title and returns focus to the opening button on cancel', async () => {
    const { user } = await open('ADMIN', [staff({ id: 7, name: 'Row Seven' })])
    const opener = screen.getByRole('button', { name: 'Suspend: Row Seven' })
    await user.click(opener)
    const dialog = await screen.findByRole('dialog', { name: 'Suspend Row Seven' })
    expect(within(dialog).getByLabelText('Reason')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(opener).toHaveFocus()
  })
})
