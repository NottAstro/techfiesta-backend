import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { EventRecord } from '../../api/events'
import type { Role } from '../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { EVENT_URL, evReply, FEST, meAs } from '../../test/events'
import { fakeEvent } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// Plan 4.3 section 13 "Event: Schedule": day select from /api/fest, "onwards", one PUT with version, the
// Coordinator read-only from LIVE (SD-106 (4)), slots[i].day against its row.

async function open(role: Role, event: EventRecord = fakeEvent(), routes: Record<string, Handler> = {}) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': meAs(role), [`GET ${EVENT_URL(event.id)}`]: evReply(event), 'GET /api/fest': FEST, ...routes })
  const user = userEvent.setup()
  renderApp(`/events/${event.id}/schedule`)
  await screen.findByRole('heading', { name: event.title })
  await screen.findByRole('heading', { name: 'Schedule', level: 2 })
  await waitFor(() => expect(screen.queryByText('Loading…')).not.toBeInTheDocument())
  return { ...fetch, user }
}
const puts = (calls: Array<{ method: string; body: unknown }>) => calls.filter((c) => c.method === 'PUT')
const save = (user: ReturnType<typeof userEvent.setup>) => user.click(screen.getByRole('button', { name: 'Save schedule' }))

describe('Schedule editor', () => {
  it('lists the festival days with date and label, and renders an empty end as onwards', async () => {
    await open('ADMIN')
    const day = screen.getByLabelText('Slot 1 day')
    expect(within(day).getAllByRole('option').map((o) => o.textContent)).toEqual(['Choose a day', 'Day 1: 2027-02-18 (Opening)', 'Day 2: 2027-02-19'])
    expect(day).toHaveValue('1')
    expect(screen.getByLabelText('Slot 1 start')).toHaveValue('10:00')
    expect(screen.getByLabelText('Slot 1 end')).toHaveValue('')
    expect(screen.getByLabelText('Slot 1 end')).toHaveAccessibleDescription(/onwards/)
    expect(screen.getByLabelText('Slot 1 venue')).toHaveValue('Hall B')
  })

  it('saves with one PUT carrying version and the whole list (ids kept, empty end null, empty note null)', async () => {
    const next = fakeEvent({ version: 10 })
    const { user, calls } = await open('ADMIN', fakeEvent(), { [`PUT ${EVENT_URL()}/schedule`]: evReply(next) })
    await user.clear(screen.getByLabelText('Slot 1 venue'))
    await user.type(screen.getByLabelText('Slot 1 venue'), 'Hall C')
    await user.click(screen.getByRole('button', { name: 'Add slot' }))
    await user.selectOptions(screen.getByLabelText('Slot 2 day'), '2')
    fireEvent.change(screen.getByLabelText('Slot 2 start'), { target: { value: '21:00' } })
    fireEvent.change(screen.getByLabelText('Slot 2 end'), { target: { value: '23:30' } })
    await user.type(screen.getByLabelText('Reason (optional)'), 'venue moved')
    await save(user)
    expect(await screen.findByText('Schedule saved. Now at version 10.')).toBeInTheDocument()
    expect(puts(calls)).toHaveLength(1)
    expect(puts(calls)[0]?.body).toEqual({
      version: 9,
      reason: 'venue moved',
      slots: [
        { id: 5, day: 1, start: '10:00', end: null, venue: 'Hall C', note: null },
        { day: 2, start: '21:00', end: '23:30', venue: null, note: null },
      ],
    })
    expect(calls.find((c) => c.method === 'PUT')?.headers.get('X-CSRFToken')).toBe('tok')
  })

  it('checks the row locally: a day, a start, and an end later than the start', async () => {
    const { user, calls } = await open('ADMIN')
    await user.click(screen.getByRole('button', { name: 'Add slot' }))
    await save(user)
    expect(screen.getByLabelText('Slot 2 day')).toHaveAccessibleDescription('Choose a day.')
    expect(screen.getByLabelText('Slot 2 start')).toHaveAccessibleDescription(/Enter a start time/)
    fireEvent.change(screen.getByLabelText('Slot 1 end'), { target: { value: '09:00' } })
    await save(user)
    expect(screen.getByLabelText('Slot 1 end')).toHaveAccessibleDescription(/later than the start/)
    expect(puts(calls)).toHaveLength(0)
  })

  it('refuses a save with no change', async () => {
    const { user, calls } = await open('ADMIN')
    await save(user)
    expect(screen.getByRole('alert')).toHaveTextContent('Change at least one slot.')
    expect(puts(calls)).toHaveLength(0)
  })

  it('shows slots[i].day against its own row (a day that disappeared)', async () => {
    const event = fakeEvent({ slots: [{ id: 5, day: 1, date: '2027-02-18', start: '10:00', end: null, venue: 'A', note: null }, { id: 6, day: 2, date: '2027-02-19', start: '11:00', end: '12:00', venue: 'B', note: null }] })
    const { user } = await open('ADMIN', event, {
      [`PUT ${EVENT_URL()}/schedule`]: { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { 'slots[1].day': 'Day 2 no longer exists. Reload the festival days.' }) },
    })
    await user.clear(screen.getByLabelText('Slot 1 venue'))
    await user.type(screen.getByLabelText('Slot 1 venue'), 'A2')
    await save(user)
    await waitFor(() => expect(screen.getByLabelText('Slot 2 day')).toHaveAccessibleDescription('Day 2 no longer exists. Reload the festival days.'))
    expect(screen.getByLabelText('Slot 1 day')).not.toHaveAttribute('aria-invalid')
    expect(screen.getByLabelText('Slot 2 day')).toHaveFocus()
  })

  it('on 409 reloads the event, keeps the rows and shows the notice', async () => {
    let reads = 0
    const { user } = await open('ADMIN', fakeEvent(), {
      [`GET ${EVENT_URL()}`]: () => (reads += 1) === 1 ? evReply(fakeEvent()) : evReply(fakeEvent({ version: 11 })),
      [`PUT ${EVENT_URL()}/schedule`]: { status: 409, json: envelope('VALIDATION_FAILED', 'Someone else changed this event.', { version: 'Reload.' }) },
    })
    await user.clear(screen.getByLabelText('Slot 1 venue'))
    await user.type(screen.getByLabelText('Slot 1 venue'), 'Hall Z')
    await save(user)
    expect(await screen.findByText(/Changed by someone else/)).toBeInTheDocument()
    expect(screen.getByLabelText('Slot 1 venue')).toHaveValue('Hall Z')
    expect(screen.getByText(/Version 11\./)).toBeInTheDocument()
  })

  it('says to set the festival dates first when there are no days', async () => {
    await open('ADMIN', fakeEvent({ slots: [] }), { 'GET /api/fest': { json: { ok: true, fest: { days: [] } } } })
    expect(screen.getByText(/Set the festival dates first\./)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Add slot' })).toBeDisabled()
  })

  it('shows a day that no longer exists in the list instead of dropping it', async () => {
    await open('ADMIN', fakeEvent({ slots: [{ id: 5, day: 4, date: '2027-02-21', start: '10:00', end: null, venue: null, note: null }] }))
    expect(within(screen.getByLabelText('Slot 1 day')).getByRole('option', { name: 'Day 4 (no longer exists)' })).toBeInTheDocument()
  })
})

describe('Coordinator (O-2, SD-106 (4))', () => {
  it('edits the schedule before LIVE (registration closed is the last editable state)', async () => {
    const { user, calls } = await open('EVENT_COORDINATOR', fakeEvent({ state: 'REGISTRATION_CLOSED' }), { [`PUT ${EVENT_URL()}/schedule`]: evReply(fakeEvent({ version: 10 })) })
    await user.clear(screen.getByLabelText('Slot 1 venue'))
    await user.type(screen.getByLabelText('Slot 1 venue'), 'Room 4')
    await save(user)
    await waitFor(() => expect(puts(calls)).toHaveLength(1))
    expect(screen.queryByLabelText('Slot 1 end')).toBeInTheDocument()
  })

  it.each(['LIVE', 'RESULTS_PENDING'])('is read-only from %s, with the Admin-only message and onwards text', async (state) => {
    const { calls } = await open('EVENT_COORDINATOR', fakeEvent({ state }))
    expect(screen.getByRole('note')).toHaveTextContent('Only an Admin can change the schedule once the event is live.')
    expect(screen.queryByLabelText('Slot 1 venue')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Save schedule' })).not.toBeInTheDocument()
    expect(screen.getByText(/10:00 to onwards, Hall B/)).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'PUT')).toBe(false)
  })

  it('an Admin still edits a LIVE event', async () => {
    await open('ADMIN', fakeEvent({ state: 'LIVE' }))
    expect(screen.getByLabelText('Slot 1 venue')).toBeInTheDocument()
  })

  it('the server 400 errors.slots for a Coordinator is shown on the list', async () => {
    const { user } = await open('EVENT_COORDINATOR', fakeEvent({ state: 'REGISTRATION_CLOSED' }), {
      [`PUT ${EVENT_URL()}/schedule`]: { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { slots: 'Only an Admin can change the schedule once the event is live.' }) },
    })
    await user.clear(screen.getByLabelText('Slot 1 venue'))
    await user.type(screen.getByLabelText('Slot 1 venue'), 'X')
    await save(user)
    expect(await screen.findByRole('alert')).toHaveTextContent('Only an Admin can change the schedule once the event is live.')
  })

  it('shows the server 403 for an event that is not assigned', async () => {
    setCsrfCookie('tok')
    installFetch({ 'GET /api/auth/me': meAs('EVENT_COORDINATOR'), 'GET /api/admin/events/12': { status: 403, json: envelope('FORBIDDEN', 'This event is not assigned to you.') } })
    renderApp('/events/12/schedule')
    expect(await screen.findByRole('alert')).toHaveTextContent('This event is not assigned to you.')
  })
})
