import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { AccountSummary } from '../../api/accounts'
import type { Grant } from '../../api/grants'
import type { Role } from '../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler, Reply } from '../../test/fetchMock'
import { fakeAccount, fakeEvent } from '../../test/fixtures'
import { renderApp } from '../../test/render'
import { toIstIso } from './Grants'

const LIST = 'GET /api/admin/accounts?page=1&page_size=25'
const GRANTS = (id: number) => `GET /api/admin/accounts/${id}/grants?page=1&page_size=10`
// Slice 4.3 (plan 6.4, 13): the events a grant may be scoped to; for an Event Coordinator the server returns only
// the events assigned to them.
const EVENTS = 'GET /api/admin/events?archived=all&page_size=200'
const OWN_EVENT = fakeEvent({ id: 12, ref: 'EV-7K3M9Q2D', title: 'Code Relay', requires_sidequest_linkage: true })
const OTHER_EVENT = fakeEvent({ id: 13, ref: 'EV-AAAAAAAA', title: 'Plain Quiz', requires_sidequest_linkage: false })
const ARCHIVED_EVENT = fakeEvent({ id: 14, ref: 'EV-BBBBBBBB', title: 'Old Hunt', requires_sidequest_linkage: true, archived_at: '2027-01-01T00:00:00+05:30' })
const SCOPE = { type: 'EVENT' as const, event_id: 12, event_ref: 'EV-7K3M9Q2D', title: 'Code Relay' }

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

function grant(over: Partial<Grant> = {}): Grant {
  return {
    id: 90,
    account_id: 11,
    permission: 'PROCTOR',
    scope: null,
    granted_by: 1,
    granted_at: '2026-12-02T10:00:00+05:30',
    expires_at: null,
    revoked_by: null,
    revoked_at: null,
    status: 'ACTIVE',
    ...over,
  }
}

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const rows = <T,>(items: T[]): Reply => ({ json: { ok: true, count: items.length, next: null, previous: null, results: items } })

async function open(role: Role, accounts: AccountSummary[], routes: Record<string, Handler>) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': meAs(role), [LIST]: rows(accounts), ...routes })
  const user = userEvent.setup()
  renderApp('/accounts')
  await screen.findByRole('heading', { name: 'Accounts' })
  await waitFor(() => expect(screen.queryByText('Loading…')).not.toBeInTheDocument())
  return { ...fetch, user }
}

async function openGrants(user: ReturnType<typeof userEvent.setup>, name: string) {
  await user.click(screen.getByRole('button', { name: `Permissions: ${name}` }))
  const dialog = await screen.findByRole('dialog', { name: `Permissions: ${name}` })
  await waitFor(() => expect(within(dialog).queryByText('Loading…')).not.toBeInTheDocument())
  return dialog
}

describe('entry points', () => {
  it('Admin gets the permissions button on staff rows only; an Event Coordinator on Volunteers only', async () => {
    await open('ADMIN', [staff({ id: 1, name: 'Staff One', role: 'VENDOR' }), staff({ id: 2, name: 'Part One', role: 'PARTICIPANT', participant_type: 'NMIMS' })], {})
    expect(screen.getByRole('button', { name: 'Permissions: Staff One' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Permissions: Part One' })).not.toBeInTheDocument()
  })

  it('Event Coordinator: Volunteer rows only', async () => {
    await open('EVENT_COORDINATOR', [staff({ id: 1, name: 'Vol One' }), staff({ id: 2, name: 'Other', role: 'VENDOR' })], {})
    expect(screen.getByRole('button', { name: 'Permissions: Vol One' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Permissions: Other' })).not.toBeInTheDocument()
  })
})

describe('/permissions page', () => {
  it.each(['COIN_MANAGER', 'VOLUNTEER', 'VENDOR'] as Role[])('%s sees "No access"', async (role) => {
    installFetch({ 'GET /api/auth/me': meAs(role) })
    renderApp('/permissions')
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
  })
})

describe('grants view', () => {
  // Plan 12.1 (deliberate change): the scope column shows the event when a grant is scoped; it showed a dash always.
  it('lists grants from GET /accounts/:id/grants, scope shown (a dash only for the whole platform), revoke only on live grants', async () => {
    const { user, calls } = await open('ADMIN', [staff()], {
      [GRANTS(11)]: rows([
        grant({ id: 90 }),
        grant({ id: 91, status: 'EXPIRED', expires_at: '2026-12-03T10:00:00+00:00', scope: SCOPE }),
        grant({ id: 92, status: 'REVOKED', revoked_at: '2026-12-04T10:00:00+00:00' }),
      ]),
    })
    const dialog = await openGrants(user, 'Vera Volunteer')
    expect(calls.some((c) => c.path === '/api/admin/accounts/11/grants?page=1&page_size=10')).toBe(true)
    const table = within(dialog).getByRole('table')
    const bodyRows = within(table).getAllByRole('row').slice(1)
    expect(bodyRows).toHaveLength(3)
    expect(within(bodyRows[0] as HTMLElement).getAllByText('—').length).toBeGreaterThanOrEqual(1) // scope
    expect(within(bodyRows[0] as HTMLElement).getByText('Active')).toBeInTheDocument()
    expect(within(bodyRows[1] as HTMLElement).getByText('Expired')).toBeInTheDocument()
    expect(within(bodyRows[1] as HTMLElement).getByText('Code Relay (EV-7K3M9Q2D)')).toBeInTheDocument() // plan 12.1: scope, not a dash
    expect(within(bodyRows[2] as HTMLElement).getByText('Revoked')).toBeInTheDocument()
    expect(within(dialog).getAllByRole('button', { name: /^Revoke / })).toHaveLength(1)
  })

  it('shows the server 403 when the account is outside the caller authority', async () => {
    const { user } = await open('EVENT_COORDINATOR', [staff()], {
      [GRANTS(11)]: { status: 403, json: envelope('FORBIDDEN', 'This account is outside your authority.') },
      [EVENTS]: rows([OWN_EVENT]), // plan 12.1: a Coordinator's dialog loads their events
    })
    await user.click(screen.getByRole('button', { name: 'Permissions: Vera Volunteer' }))
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('This account is outside your authority.')
  })

  it('returns focus to the permissions button when closed', async () => {
    const { user } = await open('ADMIN', [staff()], { [GRANTS(11)]: rows([]) })
    const opener = screen.getByRole('button', { name: 'Permissions: Vera Volunteer' })
    const dialog = await openGrants(user, 'Vera Volunteer')
    expect(within(dialog).getByText('No permissions have been granted to this account.')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Close' }))
    await waitFor(() => expect(opener).toHaveFocus())
  })
})

describe('paging', () => {
  it('a 404 for a page past the end goes back to page 1', async () => {
    const calls: string[] = []
    const { user } = await open('ADMIN', [staff()], {
      'GET /api/admin/accounts/11/grants?page=1&page_size=10': () => {
        calls.push('1')
        return { json: { ok: true, count: 15, next: null, previous: null, results: [grant()] } }
      },
      'GET /api/admin/accounts/11/grants?page=2&page_size=10': { status: 404, json: envelope('NOT_FOUND', 'Invalid page.') },
    })
    const dialog = await openGrants(user, 'Vera Volunteer')
    await user.click(within(dialog).getByRole('button', { name: 'Next' }))
    await waitFor(() => expect(calls.length).toBe(2))
    expect(await within(dialog).findByText('Page 1 of 2')).toBeInTheDocument()
  })
})

describe('grant form per role', () => {
  const options = (dialog: HTMLElement) => within(within(dialog).getByLabelText('Permission')).getAllByRole('option').map((o) => o.textContent)

  it('Admin on an Event Coordinator: all three permissions', async () => {
    const { user } = await open('ADMIN', [staff({ role: 'EVENT_COORDINATOR' })], { [GRANTS(11)]: rows([]) })
    const dialog = await openGrants(user, 'Vera Volunteer')
    expect(options(dialog)).toEqual(['Choose a permission', 'Proctor', 'SideQuest manage', 'SideQuest review'])
  })

  it('Admin on a Volunteer: Proctor only', async () => {
    const { user } = await open('ADMIN', [staff()], { [GRANTS(11)]: rows([]) })
    expect(options(await openGrants(user, 'Vera Volunteer'))).toEqual(['Proctor'])
  })

  // Plan 12.1 / SD-106 (5): Proctor only, and the scope is required: the Coordinator's dialog offers their own
  // assigned SideQuest-linked events and no "whole platform".
  it('Event Coordinator on a Volunteer: Proctor only, with a required event and no whole-platform option', async () => {
    const { user } = await open('EVENT_COORDINATOR', [staff()], { [GRANTS(11)]: rows([]), [EVENTS]: rows([OWN_EVENT, OTHER_EVENT, ARCHIVED_EVENT]) })
    const dialog = await openGrants(user, 'Vera Volunteer')
    expect(options(dialog)).toEqual(['Proctor'])
    expect(within(dialog).queryByLabelText('Scope')).not.toBeInTheDocument()
    const picker = await within(dialog).findByLabelText('Event (required)')
    expect(within(picker).getAllByRole('option').map((o) => o.textContent)).toEqual(['Choose an event', 'Code Relay (EV-7K3M9Q2D)'])
    expect(within(dialog).queryByRole('option', { name: /whole platform/i })).not.toBeInTheDocument()
  })

  it('Admin gets an optional scope: whole platform by default, SideQuest-linked events on request', async () => {
    const { user } = await open('ADMIN', [staff()], { [GRANTS(11)]: rows([]), [EVENTS]: rows([OWN_EVENT, OTHER_EVENT, ARCHIVED_EVENT]) })
    const dialog = await openGrants(user, 'Vera Volunteer')
    expect(within(within(dialog).getByLabelText('Scope')).getAllByRole('option').map((o) => o.textContent)).toEqual(['Whole platform', 'A single event'])
    expect(within(dialog).queryByLabelText('Event')).not.toBeInTheDocument()
    await user.selectOptions(within(dialog).getByLabelText('Scope'), 'event')
    const picker = await within(dialog).findByLabelText('Event')
    expect(within(picker).getAllByRole('option').map((o) => o.textContent)).toEqual(['Choose an event', 'Code Relay (EV-7K3M9Q2D)'])
  })

  it('Admin on a role that cannot hold anything: says so and offers no form', async () => {
    const { user } = await open('ADMIN', [staff({ role: 'VENDOR' })], { [GRANTS(11)]: rows([]) })
    const dialog = await openGrants(user, 'Vera Volunteer')
    expect(within(dialog).getByText(/cannot hold a permission you may grant/)).toBeInTheDocument()
    expect(within(dialog).queryByRole('button', { name: 'Grant permission' })).not.toBeInTheDocument()
  })

  // Plan 12.1 (consequence of SD-106 (5) and H H-1, not named in the 12.1 portal row): an Event Coordinator gets a
  // revoke button only on a PROCTOR grant scoped to one of their own events.
  it('an Event Coordinator gets a revoke button only on a Proctor grant scoped to their own event', async () => {
    const { user } = await open('EVENT_COORDINATOR', [staff()], {
      [GRANTS(11)]: rows([
        grant({ id: 1, permission: 'PROCTOR', scope: SCOPE }),
        grant({ id: 2, permission: 'SIDEQUEST_MANAGE', scope: SCOPE }),
        grant({ id: 3, permission: 'PROCTOR' }), // unscoped: an Admin or SideQuest Manager revokes it
        grant({ id: 4, permission: 'PROCTOR', scope: { ...SCOPE, event_id: 99, title: 'Foreign Event' } }),
      ]),
      [EVENTS]: rows([OWN_EVENT]),
    })
    const dialog = await openGrants(user, 'Vera Volunteer')
    await waitFor(() => expect(within(dialog).getAllByRole('button', { name: /^Revoke / })).toHaveLength(1))
    expect(within(dialog).getByRole('button', { name: /^Revoke / })).toHaveAttribute('id', 'revoke-1')
  })

  it('an Admin still revokes a grant whatever its scope', async () => {
    const { user } = await open('ADMIN', [staff()], { [GRANTS(11)]: rows([grant({ id: 1 }), grant({ id: 2, scope: SCOPE })]) })
    const dialog = await openGrants(user, 'Vera Volunteer')
    expect(within(dialog).getAllByRole('button', { name: /^Revoke / })).toHaveLength(2)
  })
})

describe('grant request', () => {
  it('posts {account_id, permission} with the CSRF header, no expires_at when empty, then reloads the list', async () => {
    let listed = 0
    const { user, calls } = await open('ADMIN', [staff()], {
      [GRANTS(11)]: () => {
        listed += 1
        return rows(listed === 1 ? [] : [grant()])
      },
      'POST /api/admin/permissions/grant': { status: 201, json: { ok: true, grant: grant() } },
    })
    const dialog = await openGrants(user, 'Vera Volunteer')
    await user.click(within(dialog).getByRole('button', { name: 'Grant permission' }))
    const post = calls.find((c) => c.method === 'POST')
    expect(post?.path).toBe('/api/admin/permissions/grant')
    expect(post?.body).toEqual({ account_id: 11, permission: 'PROCTOR' })
    expect(post?.headers.get('X-CSRFToken')).toBe('tok')
    expect(await within(dialog).findByText('Active')).toBeInTheDocument()
    expect(within(dialog).getByText('Permission granted.')).toBeInTheDocument()
  })

  it('sends expires_at as IST with an explicit +05:30 offset', async () => {
    const { user, calls } = await open('ADMIN', [staff()], {
      [GRANTS(11)]: rows([]),
      'POST /api/admin/permissions/grant': { status: 201, json: { ok: true, grant: grant() } },
    })
    const dialog = await openGrants(user, 'Vera Volunteer')
    await user.type(within(dialog).getByLabelText('Expires (optional, IST)'), '2031-03-01T10:00')
    await user.click(within(dialog).getByRole('button', { name: 'Grant permission' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true))
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({
      account_id: 11,
      permission: 'PROCTOR',
      expires_at: '2031-03-01T10:00:00+05:30', // IST, whatever the browser's zone is
    })
  })

  it('needs a chosen permission when several are offered', async () => {
    const { user, calls } = await open('ADMIN', [staff({ role: 'EVENT_COORDINATOR' })], { [GRANTS(11)]: rows([]) })
    const dialog = await openGrants(user, 'Vera Volunteer')
    await user.click(within(dialog).getByRole('button', { name: 'Grant permission' }))
    expect(within(dialog).getByLabelText('Permission')).toHaveAccessibleDescription('Choose a permission.')
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  // Plan 12.1 (request-body test, Coordinator variant): the body gains `scope`, and the dialog will not send without one.
  it('an Event Coordinator must choose an event, then posts {account_id, permission, scope}', async () => {
    const { user, calls } = await open('EVENT_COORDINATOR', [staff()], {
      [GRANTS(11)]: rows([]),
      [EVENTS]: rows([OWN_EVENT]),
      'POST /api/admin/permissions/grant': { status: 201, json: { ok: true, grant: grant({ scope: SCOPE }) } },
    })
    const dialog = await openGrants(user, 'Vera Volunteer')
    const picker = await within(dialog).findByLabelText('Event (required)')
    await user.click(within(dialog).getByRole('button', { name: 'Grant permission' }))
    expect(picker).toHaveAccessibleDescription('Choose one of your events.')
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    await user.selectOptions(picker, '12')
    await user.click(within(dialog).getByRole('button', { name: 'Grant permission' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true))
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ account_id: 11, permission: 'PROCTOR', scope: { type: 'EVENT', event_id: 12 } })
  })

  it('an Admin posts a scope only when an event is chosen', async () => {
    const { user, calls } = await open('ADMIN', [staff()], {
      [GRANTS(11)]: rows([]),
      [EVENTS]: rows([OWN_EVENT]),
      'POST /api/admin/permissions/grant': { status: 201, json: { ok: true, grant: grant({ scope: SCOPE }) } },
    })
    const dialog = await openGrants(user, 'Vera Volunteer')
    await user.selectOptions(within(dialog).getByLabelText('Scope'), 'event')
    await user.click(within(dialog).getByRole('button', { name: 'Grant permission' }))
    expect(await within(dialog).findByLabelText('Event')).toHaveAccessibleDescription('Choose an event.')
    await user.selectOptions(within(dialog).getByLabelText('Event'), '12')
    await user.click(within(dialog).getByRole('button', { name: 'Grant permission' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true))
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ account_id: 11, permission: 'PROCTOR', scope: { type: 'EVENT', event_id: 12 } })
  })

  it('a scope refusal from the server is shown against the event', async () => {
    const { user } = await open('ADMIN', [staff()], {
      [GRANTS(11)]: rows([]),
      [EVENTS]: rows([OWN_EVENT]),
      'POST /api/admin/permissions/grant': { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { 'scope.event_id': 'This event is archived.' }) },
    })
    const dialog = await openGrants(user, 'Vera Volunteer')
    await user.selectOptions(within(dialog).getByLabelText('Scope'), 'event')
    await user.selectOptions(await within(dialog).findByLabelText('Event'), '12')
    await user.click(within(dialog).getByRole('button', { name: 'Grant permission' }))
    await waitFor(() => expect(within(dialog).getByLabelText('Event')).toHaveAccessibleDescription('This event is archived.'))
  })

  it('an Event Coordinator with no assigned SideQuest event is told so and cannot submit', async () => {
    const { user } = await open('EVENT_COORDINATOR', [staff()], { [GRANTS(11)]: rows([]), [EVENTS]: rows([OTHER_EVENT]) })
    const dialog = await openGrants(user, 'Vera Volunteer')
    expect(await within(dialog).findByText(/None of your assigned events is linked to SideQuest/)).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Grant permission' })).toBeDisabled()
  })

  it('shows a field error from the server (already holds it) against the permission', async () => {
    const { user } = await open('ADMIN', [staff()], {
      [GRANTS(11)]: rows([]),
      'POST /api/admin/permissions/grant': { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { permission: 'This account already holds this permission.' }) },
    })
    const dialog = await openGrants(user, 'Vera Volunteer')
    await user.click(within(dialog).getByRole('button', { name: 'Grant permission' }))
    await waitFor(() => expect(within(dialog).getByLabelText('Permission')).toHaveAccessibleDescription('This account already holds this permission.'))
  })

  it('shows the server 403 for a grant it refuses', async () => {
    const { user } = await open('EVENT_COORDINATOR', [staff()], {
      [GRANTS(11)]: rows([]),
      [EVENTS]: rows([OWN_EVENT]), // plan 12.1: the Coordinator must name an event before the request is sent
      'POST /api/admin/permissions/grant': { status: 403, json: envelope('FORBIDDEN', 'You may not grant or revoke this permission.') },
    })
    const dialog = await openGrants(user, 'Vera Volunteer')
    await user.selectOptions(await within(dialog).findByLabelText('Event (required)'), '12')
    await user.click(within(dialog).getByRole('button', { name: 'Grant permission' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('You may not grant or revoke this permission.')
  })
})

describe('toIstIso', () => {
  it.each([
    ['2031-03-01T10:00', '2031-03-01T10:00:00+05:30'],
    ['2031-03-01T10:00:30', '2031-03-01T10:00:30+05:30'],
  ])('%s', (input, expected) => expect(toIstIso(input)).toBe(expected))
  it.each(['', 'tomorrow', '2031-13-01T10:00', '2031-03-01'])('rejects %j', (input) => expect(toIstIso(input)).toBeNull())
})

describe('revoke', () => {
  it('warns that it ends sessions, posts {grant_id, reason}, reloads and moves focus to the result', async () => {
    let listed = 0
    const { user, calls } = await open('ADMIN', [staff()], {
      [GRANTS(11)]: () => {
        listed += 1
        return rows([grant({ status: listed === 1 ? 'ACTIVE' : 'REVOKED' })])
      },
      'POST /api/admin/permissions/revoke': { json: { ok: true, grant: grant({ status: 'REVOKED' }) } },
    })
    const dialog = await openGrants(user, 'Vera Volunteer')
    await user.click(within(dialog).getByRole('button', { name: 'Revoke Proctor: Vera Volunteer' }))
    expect(within(dialog).getByRole('note')).toHaveTextContent(/ends all of this account.s sessions/)
    await user.type(within(dialog).getByLabelText('Reason (optional)'), 'fake reason')
    await user.click(within(dialog).getByRole('button', { name: 'Revoke and end sessions' }))
    const note = await within(dialog).findByText(/Permission revoked/)
    expect(note).toHaveFocus()
    const post = calls.find((c) => c.method === 'POST')
    expect(post?.path).toBe('/api/admin/permissions/revoke')
    expect(post?.body).toEqual({ grant_id: 90, reason: 'fake reason' })
    expect(post?.headers.get('X-CSRFToken')).toBe('tok')
    expect(await within(dialog).findByText('Revoked')).toBeInTheDocument()
  })

  // Plan 12.1 (consequence of SD-106 (5)): the Coordinator's revoke is on a grant scoped to their own event.
  it('omits an empty reason', async () => {
    const { user, calls } = await open('EVENT_COORDINATOR', [staff()], {
      [GRANTS(11)]: rows([grant({ scope: SCOPE })]),
      [EVENTS]: rows([OWN_EVENT]),
      'POST /api/admin/permissions/revoke': { json: { ok: true, grant: grant({ status: 'REVOKED' }) } },
    })
    const dialog = await openGrants(user, 'Vera Volunteer')
    await user.click(await within(dialog).findByRole('button', { name: 'Revoke Proctor: Vera Volunteer' }))
    await user.click(within(dialog).getByRole('button', { name: 'Revoke and end sessions' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true))
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ grant_id: 90 })
  })

  it('focuses the confirmation heading when it opens', async () => {
    const { user } = await open('ADMIN', [staff()], { [GRANTS(11)]: rows([grant()]) })
    const dialog = await openGrants(user, 'Vera Volunteer')
    await user.click(within(dialog).getByRole('button', { name: 'Revoke Proctor: Vera Volunteer' }))
    expect(within(dialog).getByRole('heading', { name: 'Revoke Proctor from Vera Volunteer' })).toHaveFocus()
  })

  it('reloads the grant list after a failed revoke (not live, or gone)', async () => {
    let listed = 0
    const { user } = await open('ADMIN', [staff()], {
      [GRANTS(11)]: () => {
        listed += 1
        return rows([grant({ status: listed === 1 ? 'ACTIVE' : 'EXPIRED' })])
      },
      'POST /api/admin/permissions/revoke': { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { grant_id: 'This grant is not live: it was revoked or has expired.' }) },
    })
    const dialog = await openGrants(user, 'Vera Volunteer')
    await user.click(within(dialog).getByRole('button', { name: 'Revoke Proctor: Vera Volunteer' }))
    await user.click(within(dialog).getByRole('button', { name: 'Revoke and end sessions' }))
    await waitFor(() => expect(listed).toBe(2))
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(await within(dialog).findByText('Expired')).toBeInTheDocument()
    // The Revoke button is gone, so focus falls back to the dialog heading, not the page body.
    await waitFor(() => expect(within(dialog).getByRole('heading', { name: 'Permissions: Vera Volunteer' })).toHaveFocus())
  })

  it('Cancel sends nothing and returns focus to the Revoke button', async () => {
    const { user, calls } = await open('ADMIN', [staff()], { [GRANTS(11)]: rows([grant()]) })
    const dialog = await openGrants(user, 'Vera Volunteer')
    await user.click(within(dialog).getByRole('button', { name: 'Revoke Proctor: Vera Volunteer' }))
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(within(dialog).getByRole('button', { name: 'Revoke Proctor: Vera Volunteer' })).toHaveFocus())
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('shows the server refusal for a grant that is no longer live', async () => {
    const { user } = await open('ADMIN', [staff()], {
      [GRANTS(11)]: rows([grant()]),
      'POST /api/admin/permissions/revoke': { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { grant_id: 'This grant is not live: it was revoked or has expired.' }) },
    })
    const dialog = await openGrants(user, 'Vera Volunteer')
    await user.click(within(dialog).getByRole('button', { name: 'Revoke Proctor: Vera Volunteer' }))
    await user.click(within(dialog).getByRole('button', { name: 'Revoke and end sessions' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('This grant is not live')
  })
})
