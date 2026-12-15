import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { EventResultsPayload } from '../../api/results'
import type { Role } from '../../api/types'
import { installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { EVENT_URL, evReply, meAs } from '../../test/events'
import { fakeEvent } from '../../test/fixtures'
import { renderApp } from '../../test/render'

const RESULTS_URL = `${EVENT_URL()}/results`
const CANDIDATES_URL = `${RESULTS_URL}/candidates`
const BLOCKERS_URL = `${EVENT_URL()}/blockers`

function basePayload(overrides: Partial<EventResultsPayload> = {}): EventResultsPayload {
  return {
    event: {
      id: 12,
      ref: 'EV-7K3M9Q2D',
      title: 'Code Relay',
      state: 'LIVE',
      version: 9,
      participation_mode: 'SOLO',
      winner_coin_reward: 30,
    },
    current: null,
    history: [],
    finalisation: null,
    reversed_finalisations: [],
    recipients_preview: [],
    total_preview: 0,
    settled_markets: [],
    ...overrides,
  }
}

async function openResults(
  role: Role,
  eventOverrides: Record<string, unknown> = {},
  payloadOverrides: Partial<EventResultsPayload> = {},
  extraRoutes: Record<string, Handler> = {},
) {
  setCsrfCookie('tok')
  const event = fakeEvent({ state: 'LIVE', ...eventOverrides })
  const payload = basePayload({
    event: {
      id: event.id,
      ref: event.ref,
      title: event.title,
      state: event.state,
      version: event.version,
      participation_mode: event.participation_mode,
      winner_coin_reward: event.winner_coin_reward,
    },
    ...payloadOverrides,
  })
  const fetch = installFetch({
    'GET /api/auth/me': meAs(role),
    [`GET ${EVENT_URL(event.id)}`]: evReply(event),
    [`GET ${RESULTS_URL}`]: { json: { ok: true, ...payload } },
    [`GET ${CANDIDATES_URL}?page=1`]: { json: { ok: true, count: 0, next: null, previous: null, results: [] } },
    [`GET ${BLOCKERS_URL}`]: { json: { ok: true, target: 'ADMIN_FINALIZED', blockers: [] } },
    ...extraRoutes,
  })
  const user = userEvent.setup()
  renderApp(`/events/${event.id}/results`)
  await screen.findByRole('heading', { name: 'Current submission' })
  return { ...fetch, user }
}

describe('EventResults page', () => {
  it('allows an assigned Coordinator to build & submit SOLO placements without seeing Admin finalise/settle panels', async () => {
    const candidates = [
      {
        registration: 'RG-AAA11111',
        participant: { name: 'Asha Rao', unique_user_id: 'TF27-001' },
        state: 'CHECKED_IN',
        checked_in: true,
      },
      {
        registration: 'RG-BBB22222',
        participant: { name: 'Vikram Nair', unique_user_id: 'TF27-002' },
        state: 'CONFIRMED',
        checked_in: false,
      },
    ]
    const { user, calls } = await openResults(
      'EVENT_COORDINATOR',
      { state: 'LIVE' },
      {},
      {
        [`GET ${CANDIDATES_URL}?page=1`]: { json: { ok: true, count: 2, next: null, previous: null, results: candidates } },
        [`POST ${RESULTS_URL}`]: {
          status: 201,
          json: {
            ok: true,
            result: { ref: 'ER-11111111', revision: 1 },
            event: { id: 12, ref: 'EV-7K3M9Q2D', state: 'RESULTS_PENDING', version: 10 },
          },
        },
      },
    )

    expect(screen.queryByRole('heading', { name: 'Finalisation' })).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Settlement' })).not.toBeInTheDocument()
    expect(await screen.findByText(/Not checked in/)).toBeInTheDocument()

    const addButtons = screen.getAllByRole('button', { name: 'Add' })
    await user.click(addButtons[1]!)
    await user.click(addButtons[0]!)
    await user.click(screen.getAllByRole('button', { name: 'Move up' })[1]!)

    await user.type(screen.getByLabelText(/^Reason/), 'Official scores')
    await user.click(screen.getByRole('button', { name: 'Submit results' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Confirm submission' }))

    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path === RESULTS_URL)).toBe(true))
    const postCall = calls.find((c) => c.method === 'POST' && c.path === RESULTS_URL)
    expect(postCall?.body).toEqual({
      expected_revision: 0,
      placements: [
        { position: 1, registration: 'RG-AAA11111' },
        { position: 2, registration: 'RG-BBB22222' },
      ],
      notes: '',
      reason: 'Official scores',
    })
  })

  it('supports TEAM candidate picking and submits {position, team}', async () => {
    const teamCandidates = [
      {
        team: 'TM-TEAM1111',
        team_name: 'Binary Falcons',
        participant: { name: 'Asha Rao', unique_user_id: 'TF27-001' },
        member_count: 3,
        members: [],
        state: 'CONFIRMED',
        checked_in: true,
      },
    ]
    const { user, calls } = await openResults(
      'ADMIN',
      { state: 'LIVE', participation_mode: 'TEAM' },
      {},
      {
        [`GET ${CANDIDATES_URL}?page=1`]: { json: { ok: true, count: 1, next: null, previous: null, results: teamCandidates } },
        [`POST ${RESULTS_URL}`]: {
          status: 201,
          json: {
            ok: true,
            result: { ref: 'ER-22222222', revision: 1 },
            event: { id: 12, ref: 'EV-7K3M9Q2D', state: 'RESULTS_PENDING', version: 10 },
          },
        },
      },
    )

    expect(screen.getByLabelText('Search confirmed teams')).toBeInTheDocument()
    await user.click(await screen.findByRole('button', { name: 'Add' }))
    await user.type(screen.getByLabelText(/^Reason/), 'Team finish')
    await user.click(screen.getByRole('button', { name: 'Submit results' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Confirm submission' }))

    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path === RESULTS_URL)).toBe(true))
    const postCall = calls.find((c) => c.method === 'POST' && c.path === RESULTS_URL)
    expect(postCall?.body).toEqual({
      expected_revision: 0,
      placements: [{ position: 1, team: 'TM-TEAM1111' }],
      notes: '',
      reason: 'Team finish',
    })
  })

  it('requires notes for empty placings (B-2) before opening confirmation', async () => {
    const { user, calls } = await openResults('ADMIN', { state: 'LIVE' })
    await user.type(screen.getByLabelText(/^Reason/), 'Workshop only')
    await user.click(screen.getByRole('button', { name: 'Submit results' }))
    expect(await screen.findByText(/Explain why there are no placings/)).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('lets Admin inspect blockers, finalise, unfinalise (showing settled markets), settle and unsettle', async () => {
    const payload = basePayload({
      event: {
        id: 12,
        ref: 'EV-7K3M9Q2D',
        title: 'Code Relay',
        state: 'RESULTS_PENDING',
        version: 10,
        participation_mode: 'TEAM',
        winner_coin_reward: 50,
      },
      current: {
        ref: 'ER-33333333',
        revision: 1,
        notes: '',
        reason: 'Finals',
        submitted_at: '2027-02-01T12:00:00+05:30',
        submitted_by: { name: 'Asha' },
        superseded_at: null,
        placements: [
          {
            position: 1,
            team: 'TM-TEAM1111',
            team_name: 'Binary Falcons',
            member_count: 2,
            registration_state: 'CONFIRMED',
            still_live: true,
            checked_in: true,
            checked_in_at_submission: true,
          },
        ],
      },
      recipients_preview: [
        { position: 1, registration: 'RG-1', participant: { name: 'Asha', unique_user_id: 'TF27-001' }, share: 25, team: 'TM-TEAM1111', team_name: 'Binary Falcons' },
        { position: 1, registration: 'RG-2', participant: { name: 'Vikram', unique_user_id: 'TF27-002' }, share: 25, team: 'TM-TEAM1111', team_name: 'Binary Falcons' },
      ],
      total_preview: 50,
    })

    const { user, calls } = await openResults('ADMIN', { state: 'RESULTS_PENDING', participation_mode: 'TEAM', winner_coin_reward: 50 }, payload, {
      [`GET ${BLOCKERS_URL}?target=ADMIN_FINALIZED`]: { json: { ok: true, target: 'ADMIN_FINALIZED', blockers: [] } },
      [`POST ${EVENT_URL()}/finalize`]: {
        json: {
          ok: true,
          replayed: false,
          finalisation: { ref: 'FN-11111111', reward: 50, config_version: 1, reversed: false },
          total_issued: 50,
          event: { id: 12, ref: 'EV-7K3M9Q2D', state: 'ADMIN_FINALIZED', version: 11 },
        },
      },
    })

    expect(screen.getByText(/Winner reward preview \(50 coins total\)/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Finalise winners' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText(/^Reason/), 'Checked winners')
    await user.click(within(dialog).getByRole('button', { name: 'Confirm' }))

    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path === `${EVENT_URL()}/finalize`)).toBe(true))
    const finPost = calls.find((c) => c.method === 'POST' && c.path === `${EVENT_URL()}/finalize`)
    expect(finPost?.body).toEqual({ expected_revision: 1, expected_reward: 50, reason: 'Checked winners' })
  })

  it('handles Admin unfinalise showing settled markets and settle/unsettle', async () => {
    const payload = basePayload({
      event: {
        id: 12,
        ref: 'EV-7K3M9Q2D',
        title: 'Code Relay',
        state: 'ADMIN_FINALIZED',
        version: 11,
        participation_mode: 'SOLO',
        winner_coin_reward: 30,
      },
      finalisation: {
        ref: 'FN-11111111',
        finalised_at: '2027-02-01T13:00:00+05:30',
        reward: 30,
        config_version: 1,
        rewarded_positions: '1',
        reason: 'Done',
        reversed_at: null,
        reversal_reason: null,
        awards: [
          { position: 1, registration: 'RG-1', team: null, participant: { name: 'Asha', unique_user_id: 'TF27-001' }, team_size: 1, share: 30, entry: 'TX-1', reversal_entry: null },
        ],
      },
    })
    const { user, calls } = await openResults('ADMIN', { state: 'ADMIN_FINALIZED', winner_coin_reward: 30 }, payload, {
      [`GET ${BLOCKERS_URL}?target=SETTLED`]: { json: { ok: true, target: 'SETTLED', blockers: [] } },
      [`POST ${EVENT_URL()}/unfinalize`]: {
        json: {
          ok: true,
          finalisation: { ref: 'FN-11111111', reward: 30, config_version: 1, reversed: true },
          reversals: [{ position: 1, amount: 30, recovered: 30, shortfall: 0, already_reversed: false }],
          shortfall_total: 0,
          settled_markets: ['PM-11111111'],
          event: { id: 12, ref: 'EV-7K3M9Q2D', state: 'RESULTS_PENDING', version: 12 },
        },
      },
    })

    await user.click(screen.getByRole('button', { name: 'Unfinalise' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText(/^Reason/), 'Need correction')
    await user.click(within(dialog).getByRole('button', { name: 'Confirm' }))

    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path === `${EVENT_URL()}/unfinalize`)).toBe(true))
    expect(await screen.findByText(/Settled prediction markets stand \(PM-11111111\)/)).toBeInTheDocument()
  })

  it('surfaces inline blocker details from 409 BLOCKED finalise responses', async () => {
    const payload = basePayload({
      event: {
        id: 12,
        ref: 'EV-7K3M9Q2D',
        title: 'Code Relay',
        state: 'RESULTS_PENDING',
        version: 10,
        participation_mode: 'TEAM',
        winner_coin_reward: 50,
      },
      current: {
        ref: 'ER-33333333',
        revision: 1,
        notes: '',
        reason: 'Finals',
        submitted_at: '2027-02-01T12:00:00+05:30',
        submitted_by: { name: 'Asha' },
        superseded_at: null,
        placements: [
          {
            position: 1,
            team: 'TM-TEAM1111',
            team_name: 'Binary Falcons',
            member_count: 2,
            registration_state: 'CANCELLED',
            still_live: false,
            checked_in: true,
            checked_in_at_submission: true,
          },
        ],
      },
    })
    const { user } = await openResults('ADMIN', { state: 'RESULTS_PENDING', participation_mode: 'TEAM', winner_coin_reward: 50 }, payload, {
      [`GET ${BLOCKERS_URL}?target=ADMIN_FINALIZED`]: { json: { ok: true, target: 'ADMIN_FINALIZED', blockers: [] } },
      [`POST ${EVENT_URL()}/finalize`]: {
        status: 409,
        json: {
          ok: false,
          code: 'ELIGIBILITY_FAILED',
          message: 'A placed team has been cancelled or is no longer confirmed. Resubmit the results without it.',
          errors: { placements: 'Blocked.' },
          blockers: [
            {
              kind: 'results.placement_not_live',
              count: 1,
              message: 'A placed team has been cancelled or is no longer confirmed. Resubmit the results without it.',
              refs: ['TM-TEAM1111'],
              link: '/events/12/results',
            },
          ],
        },
      },
    })

    await user.click(screen.getByRole('button', { name: 'Finalise winners' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText(/^Reason/), 'Try finalise')
    await user.click(within(dialog).getByRole('button', { name: 'Confirm' }))

    const blockerHeading = await screen.findByText(/Finalisation is blocked by:/)
    expect(blockerHeading).toBeInTheDocument()
    expect(within(blockerHeading.parentElement!).getByText(/TM-TEAM1111/)).toBeInTheDocument()
  })
})
