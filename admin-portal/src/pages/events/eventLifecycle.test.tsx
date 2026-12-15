import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { EventRecord } from '../../api/events'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { EVENT_URL, evReply, meAs } from '../../test/events'
import { fakeEvent } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// Plan 4.3 section 13 "Event: Lifecycle": the stepper, only the allowed moves, a reason dialog for every
// move, archive and restore (SD-106 (6)), readiness errors with links, the blockers list.

const BLOCKERS = `GET ${EVENT_URL()}/blockers`
const NO_BLOCKERS: Handler = { json: { ok: true, target: 'ADMIN_FINALIZED', blockers: [] } }

async function open(event: EventRecord, routes: Record<string, Handler> = {}) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': meAs('ADMIN'), [`GET ${EVENT_URL(event.id)}`]: evReply(event), [BLOCKERS]: NO_BLOCKERS, ...routes })
  const user = userEvent.setup()
  renderApp(`/events/${event.id}/lifecycle`)
  await screen.findByRole('heading', { name: event.title })
  await screen.findByText('Nothing blocks finalisation.')
  return { ...fetch, user }
}
const buttons = () => screen.getAllByRole('button').map((b) => b.textContent)
const posts = (calls: Array<{ method: string; path: string; body: unknown }>) => calls.filter((c) => c.method === 'POST')

describe('stepper and allowed moves', () => {
  it('marks the current state and lists the eight states', async () => {
    await open(fakeEvent({ state: 'REGISTRATION_OPEN' }))
    const steps = within(screen.getByRole('list', { name: 'Event state' })).getAllByRole('listitem')
    expect(steps.map((s) => s.textContent)).toEqual(['Draft', 'Published', 'Registration open (current)', 'Registration closed', 'Live', 'Results pending', 'Finalised', 'Settled'])
    expect(steps[2]).toHaveAttribute('aria-current', 'step')
  })

  it.each([
    ['DRAFT', ['Publish', 'Archive event']],
    ['PUBLISHED', ['Open registration', 'Archive event']],
    ['REGISTRATION_OPEN', ['Close registration', 'Back to Published']],
    ['REGISTRATION_CLOSED', ['Go live', 'Reopen registration']],
    ['LIVE', []],
    ['RESULTS_PENDING', []],
  ])('%s offers exactly the moves of plan 5.2', async (state, moves) => {
    await open(fakeEvent({ state }))
    const offered = buttons().filter((b) => ['Publish', 'Open registration', 'Close registration', 'Back to Published', 'Go live', 'Reopen registration', 'Archive event', 'Restore event'].includes(b ?? ''))
    expect(offered).toEqual(moves)
  })

  it('an archived event offers Restore only', async () => {
    await open(fakeEvent({ state: 'PUBLISHED', archived_at: '2027-01-02T00:00:00+05:30' }))
    expect(screen.getByRole('button', { name: 'Restore event' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Open registration' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Archive event' })).not.toBeInTheDocument()
  })

  it('offers a direct link to Results in LIVE and later states', async () => {
    await open(fakeEvent({ state: 'LIVE' }))
    expect(screen.getByRole('link', { name: 'Submit results' })).toHaveAttribute('href', '/events/12/results')
  })
})

describe('the reason dialog on every move, archive and restore (SD-106 (6))', () => {
  it.each([
    ['DRAFT', 'Publish', 'PUBLISHED'],
    ['PUBLISHED', 'Open registration', 'REGISTRATION_OPEN'],
    ['REGISTRATION_OPEN', 'Close registration', 'REGISTRATION_CLOSED'],
    ['REGISTRATION_OPEN', 'Back to Published', 'PUBLISHED'],
    ['REGISTRATION_CLOSED', 'Reopen registration', 'REGISTRATION_OPEN'],
    ['REGISTRATION_CLOSED', 'Go live', 'LIVE'],
  ])('%s: "%s" asks for a reason, refuses an empty one, then posts {to, expected_state, reason}', async (state, label, to) => {
    const { user, calls } = await open(fakeEvent({ state }), { [`POST ${EVENT_URL()}/transition`]: evReply(fakeEvent({ state: to, version: 10 })) })
    await user.click(screen.getByRole('button', { name: label }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: label }))
    expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
    expect(posts(calls)).toHaveLength(0)
    await user.type(within(dialog).getByLabelText('Reason'), 'because')
    await user.click(within(dialog).getByRole('button', { name: label }))
    await waitFor(() => expect(posts(calls)).toHaveLength(1))
    expect(posts(calls)[0]?.path).toBe(`${EVENT_URL()}/transition`)
    expect(posts(calls)[0]?.body).toEqual({ to, expected_state: state, reason: 'because' })
    expect(await screen.findByText(/Event moved to /)).toBeInTheDocument()
  })

  it('archive needs a reason and posts {version, reason}; the event then shows Restore', async () => {
    const { user, calls } = await open(fakeEvent({ state: 'PUBLISHED' }), { [`POST ${EVENT_URL()}/archive`]: evReply(fakeEvent({ archived_at: '2027-02-01T00:00:00+05:30', version: 10 })) })
    await user.click(screen.getByRole('button', { name: 'Archive event' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Archive' }))
    expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
    await user.type(within(dialog).getByLabelText('Reason'), 'entered by mistake')
    await user.click(within(dialog).getByRole('button', { name: 'Archive' }))
    await waitFor(() => expect(posts(calls)).toHaveLength(1))
    expect(posts(calls)[0]?.body).toEqual({ version: 9, reason: 'entered by mistake' })
    expect(await screen.findByRole('button', { name: 'Restore event' })).toBeInTheDocument()
  })

  it('restore needs a reason and posts {version, reason}', async () => {
    const { user, calls } = await open(fakeEvent({ archived_at: '2027-02-01T00:00:00+05:30' }), { [`POST ${EVENT_URL()}/restore`]: evReply(fakeEvent({ version: 10 })) })
    await user.click(screen.getByRole('button', { name: 'Restore event' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Restore' }))
    expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
    await user.type(within(dialog).getByLabelText('Reason'), 'needed again')
    await user.click(within(dialog).getByRole('button', { name: 'Restore' }))
    await waitFor(() => expect(posts(calls)).toHaveLength(1))
    expect(posts(calls)[0]?.body).toEqual({ version: 9, reason: 'needed again' })
  })

  it('Cancel sends nothing', async () => {
    const { user, calls } = await open(fakeEvent({ state: 'DRAFT' }))
    await user.click(screen.getByRole('button', { name: 'Publish' }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Cancel' }))
    expect(posts(calls)).toHaveLength(0)
  })

  it('a not-allowed move (errors.to) stays in the dialog', async () => {
    const { user } = await open(fakeEvent({ state: 'REGISTRATION_CLOSED' }), {
      [`POST ${EVENT_URL()}/transition`]: { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { to: 'Results submission arrives with a later release.' }) },
    })
    await user.click(screen.getByRole('button', { name: 'Go live' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Reason'), 'r')
    await user.click(within(dialog).getByRole('button', { name: 'Go live' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Results submission arrives with a later release.')
  })
})

describe('readiness errors', () => {
  it('lists each failure with a link to the field and closes the dialog', async () => {
    const { user } = await open(fakeEvent({ state: 'PUBLISHED' }), {
      [`POST ${EVENT_URL()}/transition`]: {
        status: 400,
        json: envelope('VALIDATION_FAILED', 'Invalid.', { registration_closes_at: 'Set a close time in the future.', roster_lock_at: 'A team event needs a roster lock.' }),
      },
    })
    await user.click(screen.getByRole('button', { name: 'Open registration' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Reason'), 'go')
    await user.click(within(dialog).getByRole('button', { name: 'Open registration' }))
    const alert = await screen.findByText(/The event is not ready/)
    const box = alert.closest('[role="alert"]') as HTMLElement
    expect(within(box).getByRole('link', { name: 'Registration closes' })).toHaveAttribute('href', '/events/12')
    expect(within(box).getByText(/Set a close time in the future\./)).toBeInTheDocument()
    expect(within(box).getByRole('link', { name: 'Roster lock' })).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByRole('dialog', { hidden: false })).not.toBeInTheDocument())
  })

  it('a readiness link opens Details focused on the field', async () => {
    const event = fakeEvent({ state: 'PUBLISHED' })
    const { user } = await open(event, {
      [`POST ${EVENT_URL()}/transition`]: { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { registration_closes_at: 'Set a close time in the future.' }) },
      'GET /api/admin/campuses?page_size=200': { json: { ok: true, count: 0, next: null, previous: null, results: [] } },
      'GET /api/admin/event-categories?page_size=200': { json: { ok: true, count: 0, next: null, previous: null, results: [] } },
      'GET /api/admin/exhibits?page_size=200': { json: { ok: true, count: 0, next: null, previous: null, results: [] } },
      'GET /api/admin/events?page_size=200': { json: { ok: true, count: 0, next: null, previous: null, results: [] } },
    })
    await user.click(screen.getByRole('button', { name: 'Open registration' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Reason'), 'go')
    await user.click(within(dialog).getByRole('button', { name: 'Open registration' }))
    await user.click(await screen.findByRole('link', { name: 'Registration closes' }))
    await waitFor(() => expect(screen.getByLabelText('Registration closes')).toHaveFocus())
  })

  it('a stale expected_state (409) reloads the event and says what it is now', async () => {
    let reads = 0
    const { user } = await open(fakeEvent({ state: 'PUBLISHED' }), {
      [`GET ${EVENT_URL()}`]: () => ((reads += 1) === 1 ? evReply(fakeEvent({ state: 'PUBLISHED' })) : evReply(fakeEvent({ state: 'REGISTRATION_OPEN', version: 10 }))),
      [`POST ${EVENT_URL()}/transition`]: { status: 409, json: envelope('VALIDATION_FAILED', 'Stale.', { expected_state: 'The event is now REGISTRATION_OPEN.' }) },
    })
    await user.click(screen.getByRole('button', { name: 'Open registration' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Reason'), 'go')
    await user.click(within(dialog).getByRole('button', { name: 'Open registration' }))
    expect(await screen.findByText('The event is now REGISTRATION_OPEN.')).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Close registration' })).toBeInTheDocument()
  })
})

describe('blockers', () => {
  it('lists each blocker with its refs and an in-portal link only', async () => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': meAs('ADMIN'),
      [`GET ${EVENT_URL()}`]: evReply(fakeEvent()),
      [BLOCKERS]: {
        json: {
          ok: true,
          target: 'ADMIN_FINALIZED',
          blockers: [
            { kind: 'sidequest.unresolved_flags', count: 2, message: 'Unresolved SideQuest flags', refs: ['FL-1', 'FL-2'], link: '/sidequest/flags' },
            { kind: 'x', count: 1, message: 'Odd link', refs: [], link: 'https://evil.example/' },
          ],
        },
      },
    })
    renderApp('/events/12/lifecycle')
    expect(await screen.findByText(/Unresolved SideQuest flags \(2\): FL-1, FL-2/)).toBeInTheDocument()
    expect(screen.getAllByRole('link', { name: 'Resolve' })).toHaveLength(1) // the external link is not offered
    expect(screen.getByRole('link', { name: 'Resolve' })).toHaveAttribute('href', '/sidequest/flags')
  })

  it('shows the blockers error with retry when the list cannot be loaded', async () => {
    setCsrfCookie('tok')
    installFetch({ 'GET /api/auth/me': meAs('ADMIN'), [`GET ${EVENT_URL()}`]: evReply(fakeEvent()), [BLOCKERS]: { networkError: true } })
    renderApp('/events/12/lifecycle')
    expect(await screen.findByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })
})
