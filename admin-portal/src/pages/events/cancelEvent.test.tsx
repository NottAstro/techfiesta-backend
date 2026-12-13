import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { EventRecord } from '../../api/events'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler, Reply } from '../../test/fetchMock'
import { EVENT_URL, evReply, meAs } from '../../test/events'
import { fakeEvent } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// Slice 4.6d1 (plan 4.6d section 14; ED-10): the cancel dialog runs the dry run, shows the counts, needs a
// reason and the event's own slug typed back, and posts exactly {reason, confirm, expected_version}; the
// progress banner lists the cascade's remainder and its blocked units.

const BLOCKERS = `GET ${EVENT_URL()}/blockers`
const CANCEL = `POST ${EVENT_URL()}/cancel`
const PROGRESS = `GET ${EVENT_URL()}/cancellation`
const COUNTS = {
  registrations: { PENDING_TEAM_CONFIRMATION: 0, CONFIRMED: 41, CHECKED_IN: 2 },
  participants: 43,
  teams: 0,
  open_orders: 3,
  coins_to_reverse: 2050,
  expected_shortfall_participants: 4,
  markets: { open: 1, closed: 1, voided: 0, active_stakes: 18 },
  dependent_events: ['EV-ABCDEFGH'],
}
const PREVIEW: Handler = { json: { ok: true, dry_run: true, event: { id: 'EV-7K3M9Q2D', slug: 'code-relay', state: 'REGISTRATION_OPEN', version: 9 }, counts: COUNTS } }
const PROGRESS_BODY = { cancelled_at: '2027-02-10T10:00:00+05:30', cancelled_by: 'Ada Admin', reason: 'The venue is unavailable.', completed_at: null, remaining: { open_orders: 3, registrations: 43, teams: 0 }, blocked: [], markets_voided: 2 }

/** The dry run answers the counts; any other body gets `real`. */
const cancelHandler = (real: Reply): Handler => (call) => ((call.body as { dry_run?: boolean }).dry_run === true ? (PREVIEW as Reply) : real)

async function open(event: EventRecord, routes: Record<string, Handler> = {}) {
  setCsrfCookie('tok')
  const fetch = installFetch({
    'GET /api/auth/me': meAs('ADMIN'),
    [`GET ${EVENT_URL(event.id)}`]: evReply(event),
    [BLOCKERS]: { json: { ok: true, target: 'ADMIN_FINALIZED', blockers: [] } },
    [CANCEL]: PREVIEW,
    [PROGRESS]: { json: { ok: true, cancellation: null } },
    ...routes,
  })
  const user = userEvent.setup()
  renderApp(`/events/${event.id}/lifecycle`)
  await screen.findByRole('heading', { name: event.title })
  await screen.findByText('Nothing blocks finalisation.')
  return { ...fetch, user }
}
const cancelPosts = (calls: Array<{ method: string; path: string; body: unknown }>) => calls.filter((c) => c.method === 'POST' && c.path === `${EVENT_URL()}/cancel`)

describe('who is offered "Cancel event"', () => {
  it.each(['PUBLISHED', 'REGISTRATION_OPEN', 'REGISTRATION_CLOSED', 'LIVE'])('%s offers it', async (state) => {
    await open(fakeEvent({ state }))
    expect(screen.getByRole('button', { name: 'Cancel event' })).toBeInTheDocument()
  })

  it.each(['DRAFT', 'RESULTS_PENDING', 'ADMIN_FINALIZED', 'SETTLED'])('%s does not', async (state) => {
    await open(fakeEvent({ state }))
    expect(screen.queryByRole('button', { name: 'Cancel event' })).not.toBeInTheDocument()
  })

  it('an archived event does not', async () => {
    await open(fakeEvent({ state: 'PUBLISHED', archived_at: '2027-01-02T00:00:00+05:30' }))
    expect(screen.queryByRole('button', { name: 'Cancel event' })).not.toBeInTheDocument()
  })
})

describe('the dialog', () => {
  it('runs the dry run with exactly {dry_run: true} and shows the counts', async () => {
    const { user, calls } = await open(fakeEvent({ state: 'REGISTRATION_OPEN' }))
    await user.click(screen.getByRole('button', { name: 'Cancel event' }))
    const dialog = await screen.findByRole('dialog')
    await within(dialog).findByText(/Registrations to cancel: 41 confirmed, 2 checked in \(43 participants\)/)
    expect(within(dialog).getByText('Unpaid orders to close: 3')).toBeInTheDocument()
    expect(within(dialog).getByText(/Base Coins to reverse: 2050 \(participants who may not have enough left: 4\)/)).toBeInTheDocument()
    expect(within(dialog).getByText(/Prediction markets to void: 2 \(18 active stakes returned\)/)).toBeInTheDocument()
    expect(within(dialog).getByText(/EV-ABCDEFGH/)).toBeInTheDocument()
    expect(cancelPosts(calls)).toHaveLength(1)
    expect(cancelPosts(calls)[0]?.body).toEqual({ dry_run: true })
  })

  it('tells the Admin the participants see the reason and that nothing is refunded', async () => {
    const { user } = await open(fakeEvent({ state: 'LIVE' }))
    await user.click(screen.getByRole('button', { name: 'Cancel event' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/The participants see this reason\. No personal or health data\./)
    expect(within(dialog).getByText(/Nothing is refunded\./)).toBeInTheDocument()
  })

  it('keeps the confirm button off until the slug matches exactly', async () => {
    const { user, calls } = await open(fakeEvent({ state: 'LIVE' }))
    await user.click(screen.getByRole('button', { name: 'Cancel event' }))
    const dialog = await screen.findByRole('dialog')
    const confirm = within(dialog).getByRole('button', { name: 'Cancel event' })
    expect(confirm).toBeDisabled()
    await user.type(within(dialog).getByLabelText(/Type the event's slug/), 'code-rela')
    expect(confirm).toBeDisabled()
    await user.type(within(dialog).getByLabelText(/Type the event's slug/), 'y')
    expect(confirm).toBeEnabled()
    await user.click(confirm)
    expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
    expect(cancelPosts(calls).filter((c) => (c.body as { dry_run?: boolean }).dry_run !== true)).toHaveLength(0)
  })

  it('posts exactly {reason, confirm, expected_version} and then shows the progress banner', async () => {
    const { user, calls } = await open(fakeEvent({ state: 'REGISTRATION_OPEN', version: 9 }), {
      [CANCEL]: cancelHandler({ status: 202, json: { ok: true, replayed: false, cancellation: PROGRESS_BODY } }),
    })
    await user.click(screen.getByRole('button', { name: 'Cancel event' }))
    const dialog = await screen.findByRole('dialog')
    await within(dialog).findByText(/Registrations to cancel/)
    await user.type(within(dialog).getByLabelText('Reason'), '  The venue is unavailable.  ')
    await user.type(within(dialog).getByLabelText(/Type the event's slug/), 'code-relay')
    await user.click(within(dialog).getByRole('button', { name: 'Cancel event' }))
    await waitFor(() => expect(cancelPosts(calls)).toHaveLength(2))
    expect(cancelPosts(calls)[1]?.body).toEqual({ reason: 'The venue is unavailable.', confirm: 'code-relay', expected_version: 9 })
    const banner = await screen.findByRole('status', { name: 'Cancellation progress' })
    expect(within(banner).getByText(/by Ada Admin\. Reason: The venue is unavailable\./)).toBeInTheDocument()
    expect(within(banner).getByText(/43 registrations and 3 unpaid orders remain/)).toBeInTheDocument()
  })

  it('shows the server\'s refusal of the slug on the field and keeps the dialog open', async () => {
    const refusal = { status: 400, json: envelope('VALIDATION_FAILED', 'The request is invalid.', { confirm: "Type the event's slug to confirm." }) }
    const { user } = await open(fakeEvent({ state: 'LIVE' }), { [CANCEL]: cancelHandler(refusal) })
    await user.click(screen.getByRole('button', { name: 'Cancel event' }))
    const dialog = await screen.findByRole('dialog')
    await within(dialog).findByText(/Registrations to cancel/)
    await user.type(within(dialog).getByLabelText('Reason'), 'Venue lost')
    await user.type(within(dialog).getByLabelText(/Type the event's slug/), 'code-relay')
    await user.click(within(dialog).getByRole('button', { name: 'Cancel event' }))
    expect(await within(dialog).findByText("Type the event's slug to confirm.")).toBeInTheDocument()
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })
})

describe('the progress banner', () => {
  it('lists the remainder and every blocked unit for a cancelled event', async () => {
    const blocked = [{ ref: 'RG-ABCDEFGH', code: 'REVERSAL_PENDING', message: 'A reversal request for this reward is pending.' }]
    await open(fakeEvent({ state: 'REGISTRATION_OPEN', cancelled_at: '2027-02-10T10:00:00+05:30', cancel_reason: 'The venue is unavailable.' }), {
      [PROGRESS]: { json: { ok: true, cancellation: { ...PROGRESS_BODY, blocked } } },
    })
    const banner = await screen.findByRole('status', { name: 'Cancellation progress' })
    expect(within(banner).getByText(/These could not be completed yet/)).toBeInTheDocument()
    expect(within(banner).getByText('RG-ABCDEFGH: A reversal request for this reward is pending.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Cancel event' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Close registration' })).not.toBeInTheDocument()
  })

  it('says it is finished once the cascade is complete', async () => {
    await open(fakeEvent({ state: 'LIVE', cancelled_at: '2027-02-10T10:00:00+05:30', cancel_reason: 'x', cancellation_completed_at: '2027-02-10T10:05:00+05:30' }), {
      [PROGRESS]: { json: { ok: true, cancellation: { ...PROGRESS_BODY, completed_at: '2027-02-10T10:05:00+05:30', remaining: { open_orders: 0, registrations: 0, teams: 0 } } } },
    })
    expect(await screen.findByText('Every registration and unpaid order has been ended.')).toBeInTheDocument()
  })
})
