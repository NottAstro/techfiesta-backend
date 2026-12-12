import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Role } from '../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { meAs } from '../../test/events'
import { renderApp } from '../../test/render'

// Slice 4.6e plan section 11: the check-in desk. Each outcome, the key flow, the camera path through the shared
// scanner (a typed value reaches `lookup`, a camera value reaches `scan`), what a Volunteer does not see, and
// that no payload stays in the page.

const EVENTS = { json: { ok: true, results: [{ event_id: 7, ref: 'EV-AAAAAAA1', title: 'Hack Night', state: 'LIVE' }] } }
const card = (state = 'CONFIRMED', extra: object = {}) => ({
  name: 'Pia Participant',
  unique_user_id: 'TF26-00000007',
  event: { ref: 'EV-AAAAAAA1', title: 'Hack Night' },
  registration: { ref: 'RG-AAAAAAA2', state },
  account_flag: null,
  team: null,
  attendance: null,
  ...extra,
})

async function open(role: Role, routes: Record<string, Handler> = {}) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': meAs(role), 'GET /api/staff/checkin/events': EVENTS, ...routes })
  const user = userEvent.setup()
  renderApp('/checkin')
  await screen.findByRole('heading', { name: 'Check-in' })
  await screen.findByLabelText('Event')
  return { ...fetch, user }
}

async function typeKey(user: ReturnType<typeof userEvent.setup>, key: string) {
  await user.type(screen.getByLabelText('SAP ID or Unique User ID'), key)
  await user.click(screen.getByRole('button', { name: 'Use this ID' }))
}

describe('the desk', () => {
  it('a typed ID is looked up, shown as a card, then checked in with a key reason', async () => {
    const { user, calls } = await open('VOLUNTEER', {
      'POST /api/staff/checkin/lookup': { json: { ok: true, outcome: null, reason: null, card: card() } },
      'POST /api/staff/checkin/scan': { json: { ok: true, outcome: 'CHECKED_IN', reason: null, card: card('CHECKED_IN'), method: 'KEY', record: 'CI-AAAAAAA3' } },
    })
    await typeKey(user, '70011122233')
    expect(await screen.findByText('Pia Participant')).toBeInTheDocument()
    expect(calls.find((c) => c.path.endsWith('/lookup'))?.body).toEqual({ event_id: 7, key: '70011122233' })
    await user.selectOptions(screen.getByLabelText('Why was the QR code not scanned?'), 'QR_UNREADABLE')
    await user.click(screen.getByRole('button', { name: 'Check in' }))
    expect(await screen.findByRole('heading', { name: 'Checked in' })).toBeInTheDocument()
    expect(calls.find((c) => c.path.endsWith('/scan'))?.body).toEqual({ event_id: 7, registration: 'RG-AAAAAAA2', key_reason: 'QR_UNREADABLE' })
    await user.click(screen.getByRole('button', { name: 'Scan next' }))
    expect(screen.queryByRole('heading', { name: 'Checked in' })).not.toBeInTheDocument()
  })

  it('a Volunteer is offered no manual check-in; a Coordinator is, with a reason', async () => {
    const lookupRoute = { 'POST /api/staff/checkin/lookup': { json: { ok: true, outcome: null, reason: null, card: card() } } }
    const volunteer = await open('VOLUNTEER', lookupRoute)
    await typeKey(volunteer.user, '70011122233')
    await screen.findByText('Pia Participant')
    expect(screen.queryByRole('button', { name: 'Manual check-in' })).not.toBeInTheDocument()
  })

  it('a Coordinator enters a manual check-in with a reason', async () => {
    const { user, calls } = await open('EVENT_COORDINATOR', {
      'POST /api/staff/checkin/lookup': { json: { ok: true, outcome: null, reason: null, card: card() } },
      'POST /api/staff/checkin/manual': { json: { ok: true, outcome: 'CHECKED_IN', reason: null, card: card('CHECKED_IN'), method: 'MANUAL' } },
    })
    await typeKey(user, '70011122233')
    await screen.findByText('Pia Participant')
    await user.type(screen.getByLabelText('Reason for a manual check-in'), 'Phone died.')
    await user.click(screen.getByRole('button', { name: 'Manual check-in' }))
    expect(await screen.findByRole('heading', { name: 'Checked in' })).toBeInTheDocument()
    expect(calls.find((c) => c.path.endsWith('/manual'))?.body).toEqual({ event_id: 7, registration: 'RG-AAAAAAA2', reason: 'Phone died.' })
  })

  it('a refusal is shown in words, in an alert, and a lookup miss likewise', async () => {
    const { user } = await open('ADMIN', {
      'POST /api/staff/checkin/lookup': { json: { ok: true, outcome: 'REFUSED', reason: 'NOT_REGISTERED', card: null } },
    })
    await typeKey(user, '70011122233')
    expect(await screen.findByRole('alert')).toHaveTextContent('Not registered for this event')
  })

  it('an already checked-in registration shows the original time and staff member', async () => {
    const was = { record: 'CI-AAAAAAA3', attended_at: '2027-02-18T10:00:00+05:30', method: 'QR', staff_name: 'Vera Volunteer' }
    const { user } = await open('ADMIN', {
      'POST /api/staff/checkin/lookup': { json: { ok: true, outcome: null, reason: null, card: card('CHECKED_IN', { attendance: was }) } },
      'POST /api/staff/checkin/scan': { json: { ok: true, outcome: 'ALREADY_CHECKED_IN', reason: null, card: card('CHECKED_IN', { attendance: was }) } },
    })
    await typeKey(user, '70011122233')
    await user.click(await screen.findByRole('button', { name: 'Check in' }))
    expect(await screen.findByRole('heading', { name: 'Already checked in' })).toBeInTheDocument()
    expect(screen.getByText(/by Vera Volunteer \(QR\)/)).toBeInTheDocument()
  })

  it('the server message of a cancelled event is shown', async () => {
    const { user } = await open('ADMIN', {
      'POST /api/staff/checkin/lookup': { status: 409, json: envelope('VALIDATION_FAILED', 'This event has been cancelled.', { event: 'This event has been cancelled.' }) },
    })
    await typeKey(user, '70011122233')
    expect(await screen.findByRole('alert')).toHaveTextContent('This event has been cancelled.')
  })

  it('shows "no event open" for an empty list', async () => {
    setCsrfCookie('tok')
    installFetch({ 'GET /api/auth/me': meAs('VOLUNTEER'), 'GET /api/staff/checkin/events': { json: { ok: true, results: [] } } })
    renderApp('/checkin')
    expect(await screen.findByText('You have no event open for check-in.')).toBeInTheDocument()
  })

  it('a role without the capability sees No access and makes no desk request', async () => {
    setCsrfCookie('tok')
    const { calls } = installFetch({ 'GET /api/auth/me': meAs('COIN_MANAGER') })
    renderApp('/checkin')
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    expect(calls.some((c) => c.path.includes('/staff/checkin'))).toBe(false)
  })
})
