import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { EventRecord } from '../../api/events'
import type { Role } from '../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { EVENT_URL, evReply, meAs } from '../../test/events'
import { fakeEvent } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// Plan 4.3 section 13 "Event: Staff": assign through the account search, a Coordinator sees Volunteers only,
// "not effective" badges, remove.

const STAFF = [
  { assignment_id: 9, account_id: 41, name: 'Cora Coordinator', kind: 'EVENT_COORDINATOR', effective: true, email: 'cora@example.invalid' },
  { assignment_id: 10, account_id: 42, name: 'Vera Volunteer', kind: 'VOLUNTEER', effective: false, email: 'vera@example.invalid' },
]
const LOOKUP = (q: string) => `GET /api/admin/accounts/lookup?q=${q}`
const found = (...r: Array<{ id: number; name: string; role: string; email: string }>) => ({ json: { ok: true, results: r, truncated: false } })

async function open(role: Role, event: EventRecord = fakeEvent({ staff: STAFF }), routes: Record<string, Handler> = {}) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': meAs(role), [`GET ${EVENT_URL(event.id)}`]: evReply(event), ...routes })
  const user = userEvent.setup()
  renderApp(`/events/${event.id}/staff`)
  await screen.findByRole('heading', { name: event.title })
  await screen.findByRole('heading', { name: 'Staff', level: 2 })
  return { ...fetch, user }
}

describe('Staff list', () => {
  it('lists staff with role, email (Admin) and a "Not effective" badge', async () => {
    await open('ADMIN')
    const table = screen.getByRole('table', { name: 'Assigned staff' })
    const [, cora, vera] = within(table).getAllByRole('row')
    expect(within(cora as HTMLElement).getByText('Event Coordinator')).toBeInTheDocument()
    expect(within(cora as HTMLElement).getByText('cora@example.invalid')).toBeInTheDocument()
    expect(within(cora as HTMLElement).getByText('Effective')).toBeInTheDocument()
    expect(within(vera as HTMLElement).getByText('Not effective')).toBeInTheDocument()
    expect(screen.getByText(/gives no access/)).toBeInTheDocument()
  })

  it('a Coordinator sees no email column, may remove Volunteers only, and searches Volunteers only', async () => {
    await open('EVENT_COORDINATOR', fakeEvent({ staff: STAFF.map(({ email: _e, ...s }) => s) }))
    expect(screen.queryByRole('columnheader', { name: 'Email' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Remove Cora Coordinator' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Remove Vera Volunteer' })).toBeInTheDocument()
    expect(screen.getByLabelText('Search Volunteers by name or email')).toBeInTheDocument()
  })

  it('no assignment controls on an archived or finalised event', async () => {
    await open('ADMIN', fakeEvent({ staff: STAFF, archived_at: '2027-02-01T00:00:00+05:30' }))
    expect(screen.getByText(/cannot be changed on an archived or finalised event/)).toBeInTheDocument()
    expect(screen.queryByLabelText(/Search/)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Remove/ })).not.toBeInTheDocument()
  })
})

describe('assign through the account search', () => {
  it('an Admin finds Coordinators and Volunteers (other roles dropped), assigns with an optional reason, then the list reloads', async () => {
    let reads = 0
    const after = fakeEvent({ staff: [...STAFF, { assignment_id: 11, account_id: 50, name: 'Newt Volunteer', kind: 'VOLUNTEER', effective: true, email: 'newt@example.invalid' }], version: 10 })
    const { user, calls } = await open('ADMIN', fakeEvent({ staff: STAFF }), {
      [`GET ${EVENT_URL()}`]: () => (reads += 1) === 1 ? evReply(fakeEvent({ staff: STAFF })) : evReply(after),
      [LOOKUP('newt')]: found({ id: 50, name: 'Newt Volunteer', role: 'VOLUNTEER', email: 'newt@example.invalid' }, { id: 51, name: 'Newt Vendor', role: 'VENDOR', email: 'v@example.invalid' }),
      [`POST ${EVENT_URL()}/staff`]: { status: 201, json: { ok: true, assignment: { assignment_id: 11, account_id: 50, name: 'Newt Volunteer', kind: 'VOLUNTEER', assigned_at: '2027-02-01T00:00:00+05:30', effective: true } } },
    })
    await user.type(screen.getByLabelText(/Search Event Coordinators and Volunteers/), 'newt')
    await user.click(screen.getByRole('button', { name: 'Search' }))
    expect(await screen.findByRole('button', { name: 'Assign Newt Volunteer' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Assign Newt Vendor' })).not.toBeInTheDocument()
    await user.type(screen.getByLabelText('Reason (optional)'), 'shift cover')
    await user.click(screen.getByRole('button', { name: 'Assign Newt Volunteer' }))
    expect(await screen.findByText('Newt Volunteer assigned.')).toBeInTheDocument()
    const post = calls.find((c) => c.method === 'POST')
    expect(post?.body).toEqual({ account_id: 50, reason: 'shift cover' })
    expect(post?.headers.get('X-CSRFToken')).toBe('tok')
    expect(await within(screen.getByRole('table', { name: 'Assigned staff' })).findByText('Newt Volunteer')).toBeInTheDocument()
  })

  it('a Coordinator is offered Volunteers only, even if the lookup returns Coordinators', async () => {
    const { user } = await open('EVENT_COORDINATOR', fakeEvent({ staff: [] }), {
      [LOOKUP('co')]: found({ id: 1, name: 'Cora Coordinator', role: 'EVENT_COORDINATOR', email: 'c@example.invalid' }, { id: 2, name: 'Cole Volunteer', role: 'VOLUNTEER', email: 'cole@example.invalid' }),
    })
    await user.type(screen.getByLabelText('Search Volunteers by name or email'), 'co')
    await user.click(screen.getByRole('button', { name: 'Search' }))
    expect(await screen.findByRole('button', { name: 'Assign Cole Volunteer' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Assign Cora Coordinator' })).not.toBeInTheDocument()
  })

  it('needs at least two characters and makes no request before', async () => {
    const { user, calls } = await open('ADMIN')
    await user.type(screen.getByLabelText(/Search Event Coordinators/), 'a')
    await user.click(screen.getByRole('button', { name: 'Search' }))
    expect(screen.getByLabelText(/Search Event Coordinators/)).toHaveAccessibleDescription(/Enter at least 2 characters\./)
    expect(calls.some((c) => c.path.includes('lookup'))).toBe(false)
  })

  it('shows a duplicate assignment against the account and the server 403 message', async () => {
    const { user } = await open('ADMIN', fakeEvent({ staff: [] }), {
      [LOOKUP('dup')]: found({ id: 50, name: 'Dup Volunteer', role: 'VOLUNTEER', email: 'd@example.invalid' }),
      [`POST ${EVENT_URL()}/staff`]: { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { account_id: 'This account is already assigned.' }) },
    })
    await user.type(screen.getByLabelText(/Search Event Coordinators/), 'dup')
    await user.click(screen.getByRole('button', { name: 'Search' }))
    await user.click(await screen.findByRole('button', { name: 'Assign Dup Volunteer' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('This account is already assigned.')
  })

  it('shows the lookup refusal', async () => {
    const { user } = await open('EVENT_COORDINATOR', fakeEvent({ staff: [] }), { [LOOKUP('zz')]: { status: 403, json: envelope('FORBIDDEN', 'Lookup is not available to you.') } })
    await user.type(screen.getByLabelText(/Search Volunteers/), 'zz')
    await user.click(screen.getByRole('button', { name: 'Search' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Lookup is not available to you.')
  })
})

describe('remove', () => {
  it('opens a dialog, posts an optional reason to the assignment, and reloads', async () => {
    let reads = 0
    const { user, calls } = await open('ADMIN', fakeEvent({ staff: STAFF }), {
      [`GET ${EVENT_URL()}`]: () => (reads += 1) === 1 ? evReply(fakeEvent({ staff: STAFF })) : evReply(fakeEvent({ staff: [STAFF[0] as never], version: 10 })),
      [`POST ${EVENT_URL()}/staff/10/remove`]: { json: { ok: true } },
    })
    await user.click(screen.getByRole('button', { name: 'Remove Vera Volunteer' }))
    const dialog = await screen.findByRole('dialog', { name: 'Remove Vera Volunteer' })
    await user.type(within(dialog).getByLabelText('Reason (optional)'), 'left')
    await user.click(within(dialog).getByRole('button', { name: 'Remove from event' }))
    expect(await screen.findByText('Vera Volunteer removed.')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ reason: 'left' })
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Remove Vera Volunteer' })).not.toBeInTheDocument())
  })

  it('sends an empty body without a reason', async () => {
    const { user, calls } = await open('ADMIN', fakeEvent({ staff: STAFF }), {
      [`POST ${EVENT_URL()}/staff/10/remove`]: { json: { ok: true } },
      [`GET ${EVENT_URL()}`]: evReply(fakeEvent({ staff: STAFF })),
    })
    await user.click(screen.getByRole('button', { name: 'Remove Vera Volunteer' }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Remove from event' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true))
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({})
  })
})
