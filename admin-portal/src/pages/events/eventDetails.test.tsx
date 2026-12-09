import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { EventRecord } from '../../api/events'
import type { Role } from '../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { EVENT_URL, evReply, meAs, supportRoutes } from '../../test/events'
import { fakeEvent } from '../../test/fixtures'
import { renderApp } from '../../test/render'
import { fromEvent, differingFields } from './EventDetails'
import { fieldIdFor, istLocal, rupees, toPaise } from './eventShared'

// Plan 4.3 section 13 "Event: Details" and the portal test list: O-2 in the UI, nested field errors, the
// FR-API-19 slug confirmation, the 409 reload, independent roster lock and registration close.

async function open(role: Role, event: EventRecord = fakeEvent(), routes: Record<string, Handler> = {}) {
  setCsrfCookie('tok')
  const fetch = installFetch({
    'GET /api/auth/me': meAs(role),
    [`GET ${EVENT_URL(event.id)}`]: evReply(event),
    ...(role === 'ADMIN' ? supportRoutes([event, fakeEvent({ id: 20, ref: 'EV-PREREQ001', title: 'Warm Up', eligibility: { participant_types: ['NMIMS'], years: null, campus_ids: [], programmes: ['Computer Engineering'], prior_event_ids: [] } })]) : {}),
    ...routes,
  })
  const user = userEvent.setup()
  renderApp(`/events/${event.id}`)
  await screen.findByRole('heading', { name: event.title })
  await screen.findByRole('heading', { name: 'Details', level: 2 })
  if (role === 'ADMIN') await screen.findByLabelText('Title')
  return { ...fetch, user }
}
const patches = (calls: Array<{ method: string; body: unknown }>) => calls.filter((c) => c.method === 'PATCH')
const save = (user: ReturnType<typeof userEvent.setup>) => user.click(screen.getByRole('button', { name: 'Save event' }))

describe('Details for an Admin', () => {
  it('renders every group from the API shape', async () => {
    await open('ADMIN')
    expect(screen.getByLabelText('Title')).toHaveValue('Code Relay')
    expect(screen.getByLabelText('Slug')).toHaveValue('code-relay')
    expect(screen.getByLabelText('Exhibit')).toHaveValue('3')
    expect(screen.getByLabelText('Category')).toHaveValue('2')
    expect(screen.getByLabelText('Participation')).toHaveValue('TEAM')
    expect(screen.getByLabelText('Minimum team size')).toHaveValue('2')
    expect(screen.getByLabelText('Fee amount (rupees)')).toHaveValue('200') // 20000 paise
    expect(screen.getByLabelText('Capacity')).toHaveValue('30')
    expect(screen.getByLabelText('Registration opens')).toHaveValue('2027-02-01T10:00')
    expect(screen.getByLabelText('Roster lock')).toHaveValue('2027-02-15T23:59')
    expect(screen.getByLabelText('Any year')).toBeChecked()
    expect(screen.getByLabelText('NMIMS students')).toBeChecked()
    expect(screen.getByLabelText('Reason (optional)')).toHaveAccessibleDescription(/Never include passwords/)
    expect(screen.getByText(/Version 9\./)).toBeInTheDocument()
  })

  it('offers only active campuses and categories, and the events as prerequisites (not this one)', async () => {
    await open('ADMIN')
    expect(screen.getByLabelText('Test Campus A')).toBeInTheDocument()
    expect(screen.queryByLabelText(/Test Campus B/)).not.toBeInTheDocument() // inactive and not selected
    expect(screen.getByLabelText('Warm Up (EV-PREREQ001)')).toBeInTheDocument()
    expect(screen.queryByLabelText('Code Relay (EV-7K3M9Q2D)')).not.toBeInTheDocument()
    expect(within(screen.getByLabelText('Category')).getAllByRole('option').map((o) => o.textContent)).toEqual(['No category', 'Competition', 'Workshop'])
  })

  it('shows the description as Markdown source in a textarea and never renders it as HTML', async () => {
    const source = '# Heading\n<img src=x alt="injected" onerror="boom()">\n**bold**'
    await open('ADMIN', fakeEvent({ description: source }))
    const box = screen.getByLabelText('Description')
    expect(box.tagName).toBe('TEXTAREA')
    expect(box).toHaveValue(source)
    expect(document.querySelector('img[alt="injected"]')).toBeNull()
    expect(screen.getByLabelText('Description')).toHaveAccessibleDescription(/Markdown source, not HTML/)
  })

  it('sends only changed fields with version, and the fee as paise', async () => {
    const next = fakeEvent({ version: 10, title: 'Code Relay 2', fee_amount: 19950 })
    const { user, calls } = await open('ADMIN', fakeEvent(), { [`PATCH ${EVENT_URL()}`]: evReply(next) })
    await user.clear(screen.getByLabelText('Title'))
    await user.type(screen.getByLabelText('Title'), 'Code Relay 2')
    await user.clear(screen.getByLabelText('Fee amount (rupees)'))
    await user.type(screen.getByLabelText('Fee amount (rupees)'), '199.50')
    await save(user)
    expect(await screen.findByText('Event saved. Now at version 10.')).toBeInTheDocument()
    expect(patches(calls)[0]?.body).toEqual({ title: 'Code Relay 2', fee_type: 'PAID', fee_amount: 19950, version: 9 })
    expect(calls.find((c) => c.method === 'PATCH')?.headers.get('X-CSRFToken')).toBe('tok')
    expect(screen.getByRole('heading', { name: 'Code Relay 2' })).toBeInTheDocument()
  })

  it('sends the optional reason when given, and refuses an empty change locally', async () => {
    const { user, calls } = await open('ADMIN', fakeEvent(), { [`PATCH ${EVENT_URL()}`]: evReply(fakeEvent({ version: 10 })) })
    await save(user)
    expect(screen.getByRole('alert')).toHaveTextContent('Change at least one field.')
    expect(patches(calls)).toHaveLength(0)
    await user.type(screen.getByLabelText('Organising club'), 'Coding Club')
    await user.type(screen.getByLabelText('Reason (optional)'), 'typo')
    await save(user)
    await waitFor(() => expect(patches(calls)).toHaveLength(1))
    expect(patches(calls)[0]?.body).toEqual({ organising_club: 'Coding Club', reason: 'typo', version: 9 })
  })

  it('treats the roster lock and the registration close as independent: a lock before the close is sent', async () => {
    const { user, calls } = await open('ADMIN', fakeEvent(), { [`PATCH ${EVENT_URL()}`]: evReply(fakeEvent({ version: 10 })) })
    fireEvent.change(screen.getByLabelText('Roster lock'), { target: { value: '2027-02-10T09:00' } }) // earlier than the close
    await save(user)
    await waitFor(() => expect(patches(calls)).toHaveLength(1))
    expect(patches(calls)[0]?.body).toEqual({ roster_lock_at: '2027-02-10T09:00:00+05:30', version: 9 })
  })

  it('sends options and eligibility as the full list and the full object', async () => {
    const { user, calls } = await open('ADMIN', fakeEvent(), { [`PATCH ${EVENT_URL()}`]: evReply(fakeEvent({ version: 10 })) })
    await user.click(screen.getByRole('button', { name: 'Add option' }))
    await user.type(screen.getByLabelText('Option 1 title'), '  Beginner  ')
    await user.click(screen.getByLabelText('Any year'))
    await user.click(screen.getByLabelText('Year 2'))
    await user.click(screen.getByLabelText('Test Campus A'))
    await user.click(screen.getByLabelText('External participants')) // a campus restriction is NMIMS only
    await user.type(screen.getByLabelText('Programmes (one per line)'), 'BTech  CS{enter}{enter}MBA')
    await user.click(screen.getByLabelText('Warm Up (EV-PREREQ001)'))
    await save(user)
    await waitFor(() => expect(patches(calls)).toHaveLength(1))
    expect(patches(calls)[0]?.body).toEqual({
      options: [{ title: 'Beginner', display_order: 0, is_active: true }],
      eligibility: { participant_types: ['NMIMS'], years: ['2'], campus_ids: [1], programmes: ['BTech CS', 'MBA'], prior_event_ids: [20] },
      version: 9,
    })
  })

  it('SOLO sends both team sizes as null; TEAM needs both', async () => {
    const { user, calls } = await open('ADMIN', fakeEvent(), { [`PATCH ${EVENT_URL()}`]: evReply(fakeEvent({ version: 10 })) })
    await user.clear(screen.getByLabelText('Maximum team size'))
    await save(user)
    expect(screen.getByLabelText('Maximum team size')).toHaveAccessibleDescription(/Enter a maximum team size\./)
    expect(patches(calls)).toHaveLength(0)
    await user.selectOptions(screen.getByLabelText('Participation'), 'SOLO')
    await save(user)
    await waitFor(() => expect(patches(calls)).toHaveLength(1))
    expect(patches(calls)[0]?.body).toEqual({ participation_mode: 'SOLO', min_team_size: null, max_team_size: null, version: 9 })
  })
})

describe('nested field-error mapping', () => {
  it('shows options[i].title, eligibility.campus_ids and eligibility.programmes[i] against their inputs', async () => {
    const event = fakeEvent({ options: [{ id: 1, title: 'A', display_order: 0, is_active: true }, { id: 2, title: 'B', display_order: 1, is_active: true }] })
    const { user } = await open('ADMIN', event, {
      [`PATCH ${EVENT_URL()}`]: {
        status: 400,
        json: envelope('VALIDATION_FAILED', 'Invalid.', {
          'options[1].title': 'Titles must be unique ignoring case.',
          'eligibility.campus_ids': 'A campus restriction needs NMIMS only.',
          'eligibility.programmes[0]': 'Duplicate programme.',
          capacity_limit: 'Capacity cannot go below the 4 places taken or reserved. To stop sign-ups, close registration.',
          nonsense: 'Something else.',
        }),
      },
    })
    await user.type(screen.getByLabelText('Option 2 title'), 'x')
    await user.click(screen.getByLabelText('Test Campus A'))
    await save(user)
    await waitFor(() => expect(screen.getByLabelText('Option 2 title')).toHaveAccessibleDescription('Titles must be unique ignoring case.'))
    expect(screen.getByLabelText('Option 1 title')).not.toHaveAttribute('aria-invalid')
    expect(screen.getByRole('group', { name: 'Campuses' })).toHaveAccessibleDescription('A campus restriction needs NMIMS only.')
    expect(screen.getByLabelText('Programmes (one per line)')).toHaveAccessibleDescription(/Duplicate programme\./)
    expect(screen.getByLabelText('Capacity')).toHaveAccessibleDescription(/To stop sign-ups, close registration\./)
    expect(screen.getByText('Something else.')).toBeInTheDocument() // an unmapped key still reaches the user
  })
})

describe('FR-API-19 slug confirmation', () => {
  it('a published event: a changed slug opens the warning dialog, needs a reason, then sends confirm_slug_change', async () => {
    const { user, calls } = await open('ADMIN', fakeEvent(), { [`PATCH ${EVENT_URL()}`]: evReply(fakeEvent({ slug: 'code-relay-27', version: 10 })) })
    await user.clear(screen.getByLabelText('Slug'))
    await user.type(screen.getByLabelText('Slug'), 'code-relay-27')
    await save(user)
    const dialog = await screen.findByRole('dialog', { name: 'Change a published slug?' })
    expect(patches(calls)).toHaveLength(0)
    expect(within(dialog).getByRole('note')).toHaveTextContent(/Changing its slug from code-relay to code-relay-27/)
    expect(within(dialog).getByRole('note')).toHaveTextContent(/stays reserved/)
    await user.click(within(dialog).getByRole('button', { name: 'Change the slug' }))
    expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
    expect(patches(calls)).toHaveLength(0)
    await user.type(within(dialog).getByLabelText('Reason'), 'rebrand')
    await user.click(within(dialog).getByRole('button', { name: 'Change the slug' }))
    expect(await screen.findByText('Event saved. Now at version 10.')).toBeInTheDocument()
    expect(patches(calls)[0]?.body).toEqual({ slug: 'code-relay-27', confirm_slug_change: true, reason: 'rebrand', version: 9 })
  })

  it('Cancel sends nothing and keeps the edit', async () => {
    const { user, calls } = await open('ADMIN')
    await user.clear(screen.getByLabelText('Slug'))
    await user.type(screen.getByLabelText('Slug'), 'other')
    await save(user)
    const dialog = await screen.findByRole('dialog', { name: 'Change a published slug?' })
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(patches(calls)).toHaveLength(0)
    expect(screen.getByLabelText('Slug')).toHaveValue('other')
  })

  it('a never-published event changes its slug with no dialog and no confirmation field', async () => {
    const draft = fakeEvent({ state: 'DRAFT', first_published_at: null })
    const { user, calls } = await open('ADMIN', draft, { [`PATCH ${EVENT_URL()}`]: evReply({ ...draft, slug: 'fresh', version: 10 }) })
    await user.clear(screen.getByLabelText('Slug'))
    await user.type(screen.getByLabelText('Slug'), 'fresh')
    await save(user)
    await waitFor(() => expect(patches(calls)).toHaveLength(1))
    expect(patches(calls)[0]?.body).toEqual({ slug: 'fresh', version: 9 })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('a slug refusal from the server is shown in the dialog', async () => {
    const { user } = await open('ADMIN', fakeEvent(), { [`PATCH ${EVENT_URL()}`]: { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { slug: 'This slug is reserved.' }) } })
    await user.clear(screen.getByLabelText('Slug'))
    await user.type(screen.getByLabelText('Slug'), 'taken')
    await save(user)
    const dialog = await screen.findByRole('dialog', { name: 'Change a published slug?' })
    await user.type(within(dialog).getByLabelText('Reason'), 'why')
    await user.click(within(dialog).getByRole('button', { name: 'Change the slug' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('This slug is reserved.')
  })
})

describe('409 reload', () => {
  it('reloads the event, names the fields that differ and keeps the user edits', async () => {
    const fresh = fakeEvent({ version: 11, title: 'Code Relay (renamed)', capacity_limit: 50 })
    let reads = 0
    const { user } = await open('ADMIN', fakeEvent(), {
      [`GET ${EVENT_URL()}`]: () => {
        reads += 1
        return evReply(reads === 1 ? fakeEvent() : fresh)
      },
      [`PATCH ${EVENT_URL()}`]: { status: 409, json: envelope('VALIDATION_FAILED', 'Someone else changed this event.', { version: 'Reload and try again.' }) },
    })
    await user.type(screen.getByLabelText('Organising club'), 'Coding Club')
    await save(user)
    const alert = await screen.findByText(/Changed by someone else/)
    expect(alert).toHaveTextContent('Fields that differ: Title, Capacity.')
    expect(alert).toHaveFocus()
    expect(screen.getByLabelText('Organising club')).toHaveValue('Coding Club') // edit kept
    expect(screen.getByLabelText('Title')).toHaveValue('Code Relay (renamed)') // untouched fields take the fresh value
    expect(screen.getByLabelText('Capacity')).toHaveValue('50')
    expect(screen.getByText(/Version 11\./)).toBeInTheDocument()
  })
})

describe('O-2: read-only for an Event Coordinator', () => {
  it('shows the details with every control disabled, no Save, and no Admin list requests', async () => {
    const { calls } = await open('EVENT_COORDINATOR')
    expect(screen.getByText(/read-only for an Event Coordinator/)).toBeInTheDocument()
    expect(screen.getByLabelText('Title')).toBeDisabled()
    expect(screen.getByLabelText('Title')).toHaveValue('Code Relay')
    expect(screen.getByLabelText('Slug')).toBeDisabled()
    expect(screen.getByLabelText('Description')).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'Save event' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Lifecycle' })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Schedule' })).toBeInTheDocument()
    expect(calls.map((c) => c.path)).toEqual(['/api/auth/me', '/api/admin/events/12'])
  })

  it('shows the server 403 for an event that is not assigned, with no retry', async () => {
    setCsrfCookie('tok')
    installFetch({ 'GET /api/auth/me': meAs('EVENT_COORDINATOR'), 'GET /api/admin/events/12': { status: 403, json: envelope('FORBIDDEN', 'This event is not assigned to you.') } })
    renderApp('/events/12')
    expect(await screen.findByRole('alert')).toHaveTextContent('This event is not assigned to you.')
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
  })
})

describe('locked events', () => {
  it('an archived event is read-only for an Admin and points to Restore', async () => {
    await open('ADMIN', fakeEvent({ archived_at: '2027-01-02T00:00:00+05:30' }))
    expect(screen.getByText(/This event is archived\. Restore it on the Lifecycle page/)).toBeInTheDocument()
    expect(screen.getByLabelText('Title')).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'Save event' })).not.toBeInTheDocument()
  })
})

describe('helpers', () => {
  it('converts rupees and paise exactly', () => {
    expect(rupees(20000)).toBe('200')
    expect(rupees(19950)).toBe('199.50')
    expect(rupees(5)).toBe('0.05')
    expect(toPaise('199.50')).toBe(19950)
    expect(toPaise('200')).toBe(20000)
    expect(toPaise('0.5')).toBe(50)
    for (const bad of ['', '1.234', '-1', '1,5', 'abc']) expect(toPaise(bad)).toBeNull()
  })
  it('reads an instant in Asia/Kolkata whatever offset it carries', () => {
    expect(istLocal('2027-02-01T10:00:00+05:30')).toBe('2027-02-01T10:00')
    expect(istLocal('2027-02-01T04:30:00Z')).toBe('2027-02-01T10:00')
    expect(istLocal(null)).toBe('')
  })
  it('maps API error keys to control ids', () => {
    expect(fieldIdFor('registration_closes_at')).toBe('ev-registration_closes_at')
    expect(fieldIdFor('options[2].title')).toBe('ev-options-2-title')
    expect(fieldIdFor('eligibility.campus_ids')).toBe('ev-eligibility-campus_ids')
    expect(fieldIdFor('category')).toBe('ev-category_id')
  })
  it('lists the fields that differ between two events', () => {
    expect(differingFields(fromEvent(fakeEvent()), fromEvent(fakeEvent({ title: 'x', capacity_limit: 1 })))).toEqual(['title', 'capacity_limit'])
    expect(differingFields(fromEvent(fakeEvent()), fromEvent(fakeEvent()))).toEqual([])
  })
})
