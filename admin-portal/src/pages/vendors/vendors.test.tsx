import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Role } from '../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// Slice 4.12a (plan 4.12 sections 8, 9 and 14): Vendors. Fake names only (A-10).

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const VN = '/api/admin/vendors/VN-ABCD2345'
const vendor = (over: Record<string, unknown> = {}) => ({
  ref: 'VN-ABCD2345', stall_name: 'Swag Corner', location: 'Hall A', operating_hours: '10:00 to 18:00', state: 'ACTIVE',
  account: { id: 7, full_name: 'Fake Vendor', state: 'ACTIVE' }, item_count: 2, qr_rotated_at: '2026-12-10T10:00:00+05:30', version: 4, ...over,
})
const page = (results: unknown[]) => ({ ok: true, count: results.length, next: null, previous: null, results })
const summary = (id: number, name: string) => ({ id, name, email: `${name.split(' ')[0]?.toLowerCase()}@example.invalid`, phone: null, role: 'VENDOR', participant_type: null, state: 'ACTIVE', security_state: 'NONE', unique_user_id: null, created_at: '2026-12-01T00:00:00Z', is_self: false })

async function open(over: Record<string, Handler> = {}, role: Role = 'ADMIN') {
  setCsrfCookie('tok')
  const fetch = installFetch({
    'GET /api/auth/me': meAs(role),
    'GET /api/admin/vendors?page=1&page_size=25': { json: page([vendor()]) },
    ...over,
  })
  const user = userEvent.setup()
  renderApp('/vendors')
  await screen.findByRole('heading', { name: 'Vendors' })
  await screen.findByRole('table', { name: 'Stalls' })
  return { ...fetch, user }
}
const sent = (calls: Array<{ method: string; path: string }>, method: string, path: string) => calls.filter((c) => c.method === method && c.path === path) as Array<{ method: string; path: string; body?: unknown; headers: Headers }>

describe('navigation per role', () => {
  it('an Admin sees the list with every action', async () => {
    await open()
    expect(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Vendors' })).toBeInTheDocument()
    for (const name of ['Edit Swag Corner', 'Suspend Swag Corner', 'Rotate the QR of Swag Corner']) expect(screen.getByRole('button', { name })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Create a stall' })).toBeInTheDocument()
  })

  it('a Coin Manager sees the list read only', async () => {
    await open({}, 'COIN_MANAGER')
    expect(screen.getByText('Swag Corner')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Create a stall' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Edit / })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Rotate the QR/ })).not.toBeInTheDocument()
  })

  it.each(['VENDOR', 'VOLUNTEER'] as Role[])('%s sees "No access" and no vendor request', async (role) => {
    setCsrfCookie('tok')
    const { calls } = installFetch({ 'GET /api/auth/me': meAs(role) })
    renderApp('/vendors')
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    expect(calls.some((c) => c.path.includes('/admin/vendors'))).toBe(false)
  })
})

describe('create', () => {
  it('offers VENDOR accounts and posts the exact body', async () => {
    const { user, calls } = await open({
      'GET /api/admin/accounts?role=VENDOR&page_size=100': { json: page([summary(7, 'Fake Vendor'), summary(9, 'Other Vendor')]) },
      'POST /api/admin/vendors': { status: 201, json: { ok: true, vendor: vendor({ ref: 'VN-EFGH2345', stall_name: 'Food Stall' }) } },
    })
    await user.click(screen.getByRole('button', { name: 'Create a stall' }))
    const dialog = await screen.findByRole('dialog', { name: 'Create a stall' })
    const select = within(dialog).getByLabelText('Vendor account')
    expect(within(select).queryByText(/Fake Vendor/)).not.toBeInTheDocument() // already has a stall in the list
    await user.selectOptions(select, '9')
    await user.type(within(dialog).getByLabelText('Stall name'), 'Food Stall')
    await user.click(within(dialog).getByRole('button', { name: 'Create stall' }))
    await waitFor(() => expect(sent(calls, 'POST', '/api/admin/vendors')).toHaveLength(1))
    const call = sent(calls, 'POST', '/api/admin/vendors')[0]
    expect(call?.body).toEqual({ account_id: 9, stall_name: 'Food Stall', location: '', operating_hours: '' })
    expect(call?.headers.get('X-CSRFToken')).toBe('tok')
  })

  it('shows a server error on the account inline', async () => {
    const { user } = await open({
      'GET /api/admin/accounts?role=VENDOR&page_size=100': { json: page([summary(9, 'Other Vendor')]) },
      'POST /api/admin/vendors': { status: 409, json: envelope('VALIDATION_FAILED', 'Conflict.', { account_id: 'This account already has a stall.' }) },
    })
    await user.click(screen.getByRole('button', { name: 'Create a stall' }))
    const dialog = await screen.findByRole('dialog', { name: 'Create a stall' })
    await user.selectOptions(within(dialog).getByLabelText('Vendor account'), '9')
    await user.type(within(dialog).getByLabelText('Stall name'), 'Food Stall')
    await user.click(within(dialog).getByRole('button', { name: 'Create stall' }))
    expect(await within(dialog).findByText('This account already has a stall.')).toBeInTheDocument()
  })
})

describe('edit', () => {
  it('sends only the changed fields with the version', async () => {
    const { user, calls } = await open({ [`PATCH ${VN}`]: { json: { ok: true, vendor: vendor({ stall_name: 'Swag Corner 2', version: 5 }) } } })
    await user.click(screen.getByRole('button', { name: 'Edit Swag Corner' }))
    const dialog = await screen.findByRole('dialog', { name: 'Edit Swag Corner' })
    await user.clear(within(dialog).getByLabelText('Stall name'))
    await user.type(within(dialog).getByLabelText('Stall name'), 'Swag Corner 2')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(sent(calls, 'PATCH', VN)).toHaveLength(1))
    expect(sent(calls, 'PATCH', VN)[0]?.body).toEqual({ stall_name: 'Swag Corner 2', version: 4 })
  })

  it('shows a 409 on the version inline with a way to reload', async () => {
    const { user } = await open({ [`PATCH ${VN}`]: { status: 409, json: envelope('VALIDATION_FAILED', 'Conflict.', { version: 'Changed.' }) } })
    await user.click(screen.getByRole('button', { name: 'Edit Swag Corner' }))
    const dialog = await screen.findByRole('dialog', { name: 'Edit Swag Corner' })
    await user.clear(within(dialog).getByLabelText('Location'))
    await user.type(within(dialog).getByLabelText('Location'), 'Hall B')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(await within(dialog).findByText(/Another change to this stall was saved first/)).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Reload the list' })).toBeInTheDocument()
  })
})

describe('suspend, reinstate and rotate', () => {
  it('suspend needs a reason and posts the state with it', async () => {
    const { user, calls } = await open({ [`POST ${VN}/state`]: { json: { ok: true, vendor: vendor({ state: 'SUSPENDED' }) } } })
    await user.click(screen.getByRole('button', { name: 'Suspend Swag Corner' }))
    const dialog = await screen.findByRole('dialog', { name: 'Suspend Swag Corner' })
    await user.click(within(dialog).getByRole('button', { name: 'Suspend stall' }))
    expect(await within(dialog).findByText('A reason is required.')).toBeInTheDocument()
    expect(sent(calls, 'POST', `${VN}/state`)).toHaveLength(0)
    await user.type(within(dialog).getByLabelText('Reason'), 'Cash handling issue')
    await user.click(within(dialog).getByRole('button', { name: 'Suspend stall' }))
    await waitFor(() => expect(sent(calls, 'POST', `${VN}/state`)).toHaveLength(1))
    expect(sent(calls, 'POST', `${VN}/state`)[0]?.body).toEqual({ state: 'SUSPENDED', reason: 'Cash handling issue' })
  })

  it('a suspended stall can be reinstated with a reason', async () => {
    const { user, calls } = await open({
      'GET /api/admin/vendors?page=1&page_size=25': { json: page([vendor({ state: 'SUSPENDED' })]) },
      [`POST ${VN}/state`]: { json: { ok: true, vendor: vendor() } },
    })
    await user.click(screen.getByRole('button', { name: 'Reinstate Swag Corner' }))
    const dialog = await screen.findByRole('dialog', { name: 'Reinstate Swag Corner' })
    await user.type(within(dialog).getByLabelText('Reason'), 'Resolved')
    await user.click(within(dialog).getByRole('button', { name: 'Reinstate stall' }))
    await waitFor(() => expect(sent(calls, 'POST', `${VN}/state`)).toHaveLength(1))
    expect(sent(calls, 'POST', `${VN}/state`)[0]?.body).toEqual({ state: 'ACTIVE', reason: 'Resolved' })
  })

  it('rotating warns that the printed code stops working, and posts the reason', async () => {
    const { user, calls } = await open({ [`POST ${VN}/qr/rotate`]: { json: { ok: true, vendor: vendor() } } })
    await user.click(screen.getByRole('button', { name: 'Rotate the QR of Swag Corner' }))
    const dialog = await screen.findByRole('dialog', { name: 'Rotate the QR of Swag Corner' })
    expect(within(dialog).getByText(/The printed code stops working immediately/)).toBeInTheDocument()
    await user.type(within(dialog).getByLabelText('Reason'), 'Code photographed')
    await user.click(within(dialog).getByRole('button', { name: 'Rotate QR' }))
    await waitFor(() => expect(sent(calls, 'POST', `${VN}/qr/rotate`)).toHaveLength(1))
    expect(sent(calls, 'POST', `${VN}/qr/rotate`)[0]?.body).toEqual({ reason: 'Code photographed' })
  })

  it('a field error on the reason from the server is shown inline', async () => {
    const { user } = await open({ [`POST ${VN}/qr/rotate`]: { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { reason: 'This reason is too long.' }) } })
    await user.click(screen.getByRole('button', { name: 'Rotate the QR of Swag Corner' }))
    const dialog = await screen.findByRole('dialog', { name: 'Rotate the QR of Swag Corner' })
    await user.type(within(dialog).getByLabelText('Reason'), 'x')
    await user.click(within(dialog).getByRole('button', { name: 'Rotate QR' }))
    expect(await within(dialog).findByText('This reason is too long.')).toBeInTheDocument()
  })
})

describe('stall operators panel (4.12b2)', () => {
  const OP_GET = `GET ${VN}/operators`
  const OP_POST = `POST ${VN}/operators`
  const OP_END = `POST ${VN}/operators/SO-2345ABCD/end`
  const opRow = {
    ref: 'SO-2345ABCD',
    account: { id: 21, full_name: 'Fake Vol Operator', state: 'ACTIVE' },
    assigned_at: '2026-12-12T09:00:00+05:30',
    ended_at: null,
  }

  it('Admin assigns a Volunteer with a reason and can end an assignment', async () => {
    const { user, calls } = await open({
      [OP_GET]: { json: { ok: true, operators: [opRow] } },
      'GET /api/admin/accounts?role=VOLUNTEER&page_size=100': {
        json: page([
          { ...summary(21, 'Fake Vol Operator'), role: 'VOLUNTEER' },
          { ...summary(22, 'Fake Available Vol'), role: 'VOLUNTEER' },
        ]),
      },
      [OP_POST]: { status: 201, json: { ok: true, operator: { ...opRow, ref: 'SO-NEW23456', account: { id: 22, full_name: 'Fake Available Vol', state: 'ACTIVE' } } } },
      [OP_END]: { json: { ok: true, operator: { ...opRow, ended_at: '2026-12-12T12:00:00+05:30' }, replayed: false } },
    })

    await user.click(screen.getByRole('button', { name: 'Operators for Swag Corner' }))
    expect(await screen.findByText(/Never share the stall's Vendor login/)).toBeInTheDocument()
    expect(await screen.findByText('Fake Vol Operator')).toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText('Volunteer account'), '22')
    await user.type(screen.getByLabelText('Reason'), 'Morning desk duty')
    await user.click(screen.getByRole('button', { name: 'Assign Volunteer' }))
    await waitFor(() => expect(sent(calls, 'POST', `${VN}/operators`)).toHaveLength(1))
    expect(sent(calls, 'POST', `${VN}/operators`)[0]?.body).toEqual({ account_id: 22, reason: 'Morning desk duty' })

    await user.click(screen.getByRole('button', { name: 'End Fake Vol Operator (SO-2345ABCD)' }))
    const dialog = await screen.findByRole('dialog', { name: 'End operator Fake Vol Operator' })
    await user.type(within(dialog).getByLabelText('Reason'), 'Shift complete')
    await user.click(within(dialog).getByRole('button', { name: 'End assignment' }))
    await waitFor(() => expect(sent(calls, 'POST', `${VN}/operators/SO-2345ABCD/end`)).toHaveLength(1))
    expect(sent(calls, 'POST', `${VN}/operators/SO-2345ABCD/end`)[0]?.body).toEqual({ reason: 'Shift complete' })
  })
})
