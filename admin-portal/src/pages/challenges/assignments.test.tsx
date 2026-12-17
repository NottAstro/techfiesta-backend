import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Assignment } from '../../api/challenges'
import type { Role } from '../../api/types'
import { installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// Slice 4.9c: the monitor, the review queue, the decision and who sees evidence.

const BASE = '/api/staff/challenges/assignments'
const assignment: Assignment = {
  ref: 'CA-00000001',
  participant: 'FL-SYNTHETIC',
  festival_day: 1,
  state: 'UNDER_REVIEW',
  name: 'Visit the stall',
  verification_method: 'EVIDENCE_REVIEWED',
  assigned_at: '2027-02-01T10:00:00+05:30',
  completion_deadline: '2027-02-01T12:00:00+05:30',
  evidence_ref: 'CE-00000001',
  evidence_submitted_at: '2027-02-01T11:00:00+05:30',
  reward_coins: 8,
  reward_blocked_reason: '',
  sweep_deferred_at: null,
  description: 'Go to the stall.',
  failure_conditions: 'Not done.',
  challenge_ref: 'CD-00000001',
  definition_version: 1,
  requires_registration: false,
  requires_payment: false,
  requires_evidence: true,
  unmet: ['VERIFICATION'],
  accepted_at: '2027-02-01T10:05:00+05:30',
  acceptance_deadline: '2027-02-01T10:30:00+05:30',
  registration_ref: null,
  registration_confirmed_at: null,
  payment_ref: null,
  payment_confirmed_at: null,
  completed_at: null,
  closed_at: null,
  failure_reason: '',
  verified_by: null,
  verification_reason: '',
  reward_entry_ref: null,
  evidence: [{ file_ref: 'SF-00000001', position: 1, type: 'png', size_bytes: 10, removed: false }],
  can_review: true,
}
const page = (row: Assignment) => ({
  ok: true,
  count: 1,
  next: null,
  previous: null,
  results: [row],
  counts: { states: { UNDER_REVIEW: 1 } },
})

async function open(role: Role, path: string, row: Assignment, routes: Record<string, Handler> = {}) {
  setCsrfCookie('tok')
  const query = path.endsWith('review') ? '?state=UNDER_REVIEW&page=1' : '?page=1'
  const fetch = installFetch({
    'GET /api/auth/me': () => ({ json: { ok: true, account: fakeAccount({ role }) } }),
    [`GET ${BASE}${query}`]: () => ({ json: page(row) }),
    [`GET ${BASE}/${row.ref}`]: () => ({ json: { ok: true, assignment: row } }),
    ...routes,
  })
  const user = userEvent.setup()
  renderApp(path)
  await user.click(await screen.findByRole('button', { name: `Open ${row.ref}` }))
  const panel = await screen.findByRole('region', { name: `Assignment ${row.ref}` })
  return { ...fetch, user, panel }
}

describe('challenge assignments', () => {
  it('lets a reviewer complete from the queue only with a reason', async () => {
    const { user, panel, calls } = await open('SIDEQUEST_MANAGER', '/sidequest/challenge-review', assignment, {
      [`POST ${BASE}/${assignment.ref}/verify`]: () => ({ json: { ok: true, assignment: { ...assignment, state: 'REWARDED' } } }),
    })
    const complete = within(panel).getByRole('button', { name: 'Complete and reward 8 coins' })
    expect(complete).toBeDisabled()
    expect(within(panel).getByRole('button', { name: 'Show evidence 1' })).toBeInTheDocument()
    await user.type(within(panel).getByLabelText('Reason'), 'Clear photo')
    await user.click(complete)
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path.endsWith('/verify'))).toBe(true))
  })

  it('shows the Coin Manager the monitor with no evidence and no decision', async () => {
    const { panel } = await open('COIN_MANAGER', '/sidequest/challenge-assignments', { ...assignment, evidence: [], can_review: false })
    expect(screen.getByText('States: UNDER_REVIEW 1')).toBeInTheDocument()
    expect(within(panel).queryByRole('button')).toBeNull()
  })

  it('refuses a role with neither capability without calling the API', async () => {
    setCsrfCookie('tok')
    const { calls } = installFetch({ 'GET /api/auth/me': () => ({ json: { ok: true, account: fakeAccount({ role: 'VOLUNTEER' }) } }) })
    renderApp('/sidequest/challenge-assignments')
    expect(await screen.findByText(/do not have permission/)).toBeInTheDocument()
    expect(calls.filter((c) => c.path.includes('/staff/challenges'))).toHaveLength(0)
  })
})

describe('the dashboard drill (4.14c)', () => {
  it('opens the monitor already narrowed to the state in the address', async () => {
    setCsrfCookie('tok')
    const { calls } = installFetch({
      'GET /api/auth/me': { json: { ok: true, account: fakeAccount({ role: 'ADMIN' }) } },
      [`GET ${BASE}?state=FAILED&page=1`]: { json: page({ ...assignment, state: 'FAILED' }) },
    })
    renderApp('/sidequest/challenge-assignments?state=FAILED')
    expect(await screen.findByLabelText('State')).toHaveValue('FAILED')
    await waitFor(() => expect(calls.some((c) => c.path.startsWith(`${BASE}?`) && c.path.includes('state=FAILED'))).toBe(true))
  })
})
