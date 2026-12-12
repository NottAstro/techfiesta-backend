import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Role } from '../../api/types'
import { installFetch, setCsrfCookie } from '../../test/fetchMock'
import { EVENT_URL, evReply, meAs } from '../../test/events'
import { fakeEvent } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// Slice 4.6e plan section 11: the Attendance tab (FR-REG-31, FR-REG-32).

const PAGE = {
  ok: true,
  count: 1,
  next: null,
  previous: null,
  results: [{ ref: 'CI-AAAAAAA3', participant_name: 'Pia Participant', unique_user_id: 'TF26-00000007', method: 'KEY', key_reason: 'QR_UNREADABLE', attended_at: '2027-02-18T10:00:00+05:30', staff_name: 'Vera Volunteer' }],
  counts: { registered: 5, paid: 5, confirmed: 4, checked_in: 1, checked_in_by_method: { QR: 0, KEY: 1, MANUAL: 0 } },
  event: { event_id: 12, ref: 'EV-AAAAAAA1', title: 'Hack Night', state: 'LIVE' },
}

async function open(role: Role) {
  setCsrfCookie('tok')
  const event = fakeEvent()
  const fetch = installFetch({
    'GET /api/auth/me': meAs(role),
    [`GET ${EVENT_URL(event.id)}`]: evReply(event),
    [`GET ${EVENT_URL(event.id)}/attendance?page=1`]: { json: PAGE },
    [`GET ${EVENT_URL(event.id)}/attendance?method=KEY&page=1`]: { json: PAGE },
  })
  const user = userEvent.setup()
  renderApp(`/events/${event.id}/attendance`)
  await screen.findByRole('heading', { name: 'Attendance', level: 2 })
  return { ...fetch, user }
}

describe('Attendance', () => {
  it('shows the counts and the list with the method and the staff member', async () => {
    await open('EVENT_COORDINATOR')
    const counts = await screen.findByRole('list', { name: 'Counts' })
    expect(within(counts).getByText('Checked in: 1')).toBeInTheDocument()
    expect(within(counts).getByText('By key: 1')).toBeInTheDocument()
    const table = screen.getByRole('table', { name: 'Attendance' })
    expect(within(table).getByText('Pia Participant')).toBeInTheDocument()
    expect(within(table).getByText('Vera Volunteer')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Attendance' })).toBeInTheDocument()
  })

  it('filters by method through the server', async () => {
    const { user, calls } = await open('ADMIN')
    await screen.findByRole('table', { name: 'Attendance' })
    await user.selectOptions(screen.getByLabelText('Method'), 'KEY')
    await screen.findByRole('table', { name: 'Attendance' })
    expect(calls.some((c) => c.path.endsWith('attendance?method=KEY&page=1'))).toBe(true)
  })
})
