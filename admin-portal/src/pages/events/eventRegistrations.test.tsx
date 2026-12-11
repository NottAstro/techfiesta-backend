import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Role } from '../../api/types'
import { installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { EVENT_URL, evReply, meAs } from '../../test/events'
import { fakeEvent } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// Slice 4.6a2 (plan section 22): the Registrations tab of an event. Read only; name and Unique User ID only.

const SUMMARY = { id: 12, ref: 'EV-7K3M9Q2D', slug: 'code-relay', title: 'Code Relay', capacity_limit: 10, places_taken: 3, places_reserved: 2, places_remaining: 5 }
const ROW = (n: number, over: Record<string, unknown> = {}) => ({
  registration_id: `RG-0000000${n}`,
  participant: { name: `Person ${n}`, unique_user_id: `TF26-0000000${n}` },
  state: 'CONFIRMED',
  option: null,
  is_paid: true,
  void_reason: null,
  order_id: `OR-0000000${n}`,
  created_at: '2027-02-01T10:00:00+05:30',
  ...over,
})
const PAGE = (results: unknown[], count = results.length) => ({ json: { ok: true, count, next: null, previous: null, results, event: SUMMARY } })
const LIST = '/api/admin/events/12/registrations'
const FIRST = `GET ${LIST}?page=1&page_size=25`

async function open(role: Role, routes: Record<string, Handler> = {}) {
  setCsrfCookie('tok')
  const event = fakeEvent()
  const fetch = installFetch({ 'GET /api/auth/me': meAs(role), [`GET ${EVENT_URL(12)}`]: evReply(event), ...routes })
  const user = userEvent.setup()
  renderApp('/events/12/registrations')
  await screen.findByRole('heading', { name: event.title })
  return { ...fetch, user }
}

describe('Event registrations', () => {
  it('shows the counts and the rows with name and Unique User ID only, for an Admin and a Coordinator', async () => {
    for (const role of ['ADMIN', 'EVENT_COORDINATOR'] as Role[]) {
      const { unmount } = await openUnmountable(role)
      unmount()
    }
  })

  it('filters by state and searches, sending only the known parameters', async () => {
    const { user, calls } = await open('ADMIN', {
      [FIRST]: PAGE([ROW(1), ROW(2)]),
      [`GET ${LIST}?state=VOID&page=1&page_size=25`]: PAGE([ROW(2, { state: 'VOID', void_reason: 'ORDER_EXPIRED' })]),
      [`GET ${LIST}?q=Person%202&page=1&page_size=25`]: PAGE([ROW(2)]),
    })
    await screen.findByRole('table', { name: 'Registrations' })
    await user.selectOptions(screen.getByLabelText('State'), 'VOID')
    await waitFor(() => expect(within(screen.getByRole('table', { name: 'Registrations' })).getAllByRole('row')).toHaveLength(2))
    await user.selectOptions(screen.getByLabelText('State'), '')
    await user.type(screen.getByLabelText('Search by name or Unique User ID'), '  Person 2 ')
    await user.click(screen.getByRole('button', { name: 'Search' }))
    await waitFor(() => expect(calls.some((c) => c.path === `${LIST}?q=Person%202&page=1&page_size=25`)).toBe(true))
  })

  it('opens the detail with the order history and the payment', async () => {
    const { user } = await open('EVENT_COORDINATOR', {
      [FIRST]: PAGE([ROW(1)]),
      'GET /api/admin/registrations/RG-00000001': {
        json: {
          ok: true,
          registration: {
            ...ROW(1),
            event: { id: 12, ref: 'EV-7K3M9Q2D', slug: 'code-relay', title: 'Code Relay' },
            fee_amount: 10000,
            mode: 'SOLO',
            paid_at: '2027-02-01T10:05:00+05:30',
            voided_at: null,
            order: {
              order_id: 'OR-00000001',
              state: 'PAID',
              reservation_expires_at: null,
              created_at: null,
              expired_at: null,
              payment: { payment_id: 'PY-ABCD1234', state: 'SUCCESS' },
              state_history: [{ from: null, to: 'PAID', at: '2027-02-01T10:05:00+05:30' }],
            },
          },
        },
      },
    })
    await user.click(await screen.findByRole('button', { name: 'Details for Person 1' }))
    expect(await screen.findByText('PY-ABCD1234, SUCCESS')).toBeInTheDocument()
    expect(screen.getByText(/Start to PAID/)).toBeInTheDocument()
  })

  it('shows the server message when a Coordinator is refused a foreign event, with no retry', async () => {
    await open('EVENT_COORDINATOR', { [FIRST]: { status: 403, json: { ok: false, code: 'FORBIDDEN', message: 'You may use only the events you are assigned to.', errors: {} } } })
    expect(await screen.findByText('You may use only the events you are assigned to.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /retry|try again/i })).not.toBeInTheDocument()
  })

  it('shows an empty state', async () => {
    await open('ADMIN', { [FIRST]: PAGE([]) })
    expect(await screen.findByText('No registrations to show.')).toBeInTheDocument()
  })
})

async function openUnmountable(role: Role) {
  setCsrfCookie('tok')
  const event = fakeEvent()
  installFetch({ 'GET /api/auth/me': meAs(role), [`GET ${EVENT_URL(12)}`]: evReply(event), [FIRST]: PAGE([ROW(1), ROW(2)]) })
  const view = renderApp('/events/12/registrations')
  await screen.findByRole('heading', { name: event.title })
  expect(await screen.findByText(/Taken 3, reserved 2, remaining 5/)).toBeInTheDocument()
  const table = screen.getByRole('table', { name: 'Registrations' })
  expect(within(table).getByText('Person 1')).toBeInTheDocument()
  expect(within(table).getByText('TF26-00000002')).toBeInTheDocument()
  expect(within(table).queryByRole('columnheader', { name: /email|mobile|sap/i })).not.toBeInTheDocument()
  return view
}
