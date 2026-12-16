import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Pool } from '../../api/challenges'
import type { Role } from '../../api/types'
import { installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// Slice 4.9a: the pool list, the package an Admin approves, and who is offered which action.

const BASE = '/api/admin/sidequest/pools'
const challenge = {
  ref: 'CD-00000001',
  name: 'Visit the stall',
  description: 'Go.',
  failure_conditions: 'Not done.',
  eligibility_rules: { participant_types: ['NMIMS', 'EXTERNAL'] },
  acceptance_offset_minutes: 30,
  completion_offset_minutes: 60,
  required_event_id: null,
  requires_registration: false,
  requires_payment: false,
  requires_evidence: false,
  verification_method: 'STAFF_VERIFIED' as const,
  is_free: false,
  acceptance_fee: 4,
  reward_coins: 20,
  active: true,
  described: [
    ['Description', 'Go to the stall.'],
    ['Who may receive it', 'year 3'],
    ['Acceptance fee', '4 coins'],
  ] as [string, string][],
}
const pending: Pool = {
  ref: 'CP-00000001',
  name: 'Day one',
  festival_day: 1,
  state: 'PENDING_APPROVAL',
  version: 5,
  rejection_reason: '',
  definitions: [challenge],
  problems: {},
  changes: ['Visit the stall: Acceptance fee was “3 coins”, now “4 coins”'],
  last_approved: { version: 3, definitions: [{ ...challenge, acceptance_fee: 3 }] },
}

async function openPool(role: Role, pool: Pool, routes: Record<string, Handler> = {}) {
  setCsrfCookie('tok')
  const fetch = installFetch({
    'GET /api/auth/me': () => ({ json: { ok: true, account: fakeAccount({ role }) } }),
    [`GET ${BASE}`]: () => ({ json: { ok: true, pools: [pool] } }),
    [`GET ${BASE}/${pool.ref}`]: () => ({ json: { ok: true, pool } }),
    ...routes,
  })
  const user = userEvent.setup()
  renderApp('/sidequest/challenges')
  await user.click(await screen.findByRole('button', { name: `Open ${pool.ref}` }))
  const panel = await screen.findByRole('region', { name: `Pool ${pool.ref}` })
  return { ...fetch, user, panel }
}

describe('challenge pools', () => {
  it('shows the Admin every fee and reward, what changed, and approves the version on screen', async () => {
    const { user, panel, calls } = await openPool('ADMIN', pending, {
      [`POST ${BASE}/${pending.ref}/approve`]: () => ({ json: { ok: true, pool: { ...pending, state: 'APPROVED' } } }),
    })
    const table = within(panel).getByRole('table', { name: 'Challenges, rewards and fees' })
    expect(within(table).getByText('4 coins')).toBeInTheDocument()
    expect(within(table).getByText('20 coins')).toBeInTheDocument()
    expect(within(panel).getByText('Visit the stall: Acceptance fee was “3 coins”, now “4 coins”')).toBeInTheDocument()
    const terms = within(panel).getByRole('region', { name: 'Terms of Visit the stall' })
    for (const text of ['Go to the stall.', 'year 3']) expect(within(terms).getByText(text)).toBeInTheDocument()
    await user.click(within(panel).getByRole('button', { name: 'Approve pool, rewards and fees' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path === `${BASE}/${pending.ref}/approve`)).toBe(true))
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ version: 5 })
  })

  it('names what blocks approval', async () => {
    const { panel } = await openPool('ADMIN', {
      ...pending,
      problems: { 'definitions.CD-00000001': '“Visit the stall” needs to be marked free, or given a fee of at least 1 coin.' },
    })
    expect(within(panel).getByRole('alert')).toHaveTextContent('Visit the stall')
    expect(within(panel).getByRole('button', { name: 'Approve pool, rewards and fees' })).toBeDisabled()
  })

  it('offers a SideQuest Manager no approval, and activation only once approved', async () => {
    const { panel } = await openPool('SIDEQUEST_MANAGER', pending)
    expect(within(panel).queryByRole('button', { name: /Approve/ })).toBeNull()
    expect(within(panel).queryByRole('button', { name: 'Activate' })).toBeNull()
  })

  it('offers a Coin Manager neither approval, activation nor retirement', async () => {
    const { panel } = await openPool('COIN_MANAGER', { ...pending, state: 'APPROVED' })
    for (const name of [/Approve/, 'Activate', 'Retire']) expect(within(panel).queryByRole('button', { name })).toBeNull()
  })

  it('asks before retiring a pool for good', async () => {
    const { user, panel, calls } = await openPool('ADMIN', { ...pending, state: 'ACTIVE' })
    await user.click(within(panel).getByRole('button', { name: 'Retire' }))
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    expect(within(panel).getByRole('button', { name: 'Retire this pool' })).toBeInTheDocument()
  })

  it('refuses the page to a role without the capability', async () => {
    setCsrfCookie('tok')
    installFetch({ 'GET /api/auth/me': () => ({ json: { ok: true, account: fakeAccount({ role: 'EVENT_COORDINATOR' }) } }) })
    renderApp('/sidequest/challenges')
    expect(await screen.findByText('You do not have permission to manage challenge pools.')).toBeInTheDocument()
  })
})
