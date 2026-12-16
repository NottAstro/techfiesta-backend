import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Role } from '../../api/types'
import { installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { EVENT_URL, evReply, meAs } from '../../test/events'
import { fakeEvent } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// Slice 4.6c2 (plan §21; FR-TEAM-45, FR-TEAM-51, FR-TEAM-52, ED-08): Event Teams tab, at-risk panel,
// and Admin Eligibility review flags screen.

const SUMMARY = { id: 12, ref: 'EV-7K3M9Q2D', slug: 'code-relay', title: 'Code Relay', capacity_limit: 10, places_taken: 1, places_reserved: 0, places_remaining: 9 }

const TEAM = {
  team_id: 'TM-7K3M9Q2D',
  name: 'Vector Squad',
  event: { id: 12, ref: 'EV-7K3M9Q2D', slug: 'code-relay', title: 'Code Relay' },
  order_id: 'OR-12345678',
  state: 'PENDING_CONFIRMATION',
  held_reason: 'OUTSTANDING_INVITATIONS',
  roster_lock_at: '2027-02-15T23:59:00+05:30',
  roster_locked: false,
  roster_locked_at: null,
  leader_changed_at: null,
  leader_member_id: 'IV-1A2B3C4D',
  size: { current: 3, min: 2, max: 4, slots_open: 1 },
  members: [
    { member_id: 'IV-1A2B3C4D', name: 'Ada Leader', unique_user_id: 'TF26-00000001', role: 'LEADER', is_leader: true, account_state: 'ACTIVE', invitation_state: 'ACCEPTED', registration_id: 'RG-00000001', registration_state: 'PENDING_TEAM_CONFIRMATION' },
    { member_id: 'IV-2B3C4D5E', name: 'Ben Bound', unique_user_id: 'TF26-00000002', role: 'MEMBER', is_leader: false, account_state: 'ACTIVE', invitation_state: 'INVITED', registration_id: null, registration_state: null },
    { member_id: 'IV-3C4D5E6F', name: null, unique_user_id: null, role: 'MEMBER', is_leader: false, account_state: 'NOT_ACTIVATED', invitation_state: 'INVITED', registration_id: null, registration_state: null },
  ],
}

const AT_RISK = {
  ok: true,
  event: SUMMARY,
  roster_lock_at: '2027-02-15T23:59:00+05:30',
  roster_locked: false,
  count: 1,
  results: [
    {
      team_id: 'TM-7K3M9Q2D',
      name: 'Vector Squad',
      state: 'PENDING_CONFIRMATION',
      held_reason: 'OUTSTANDING_INVITATIONS',
      ready_to_confirm: false,
      size: { accepted: 1, current: 3, min: 2, max: 4 },
      reasons: [
        { code: 'OUTSTANDING_INVITATIONS', count: 2, message: '2 invitations are still pending.' },
        { code: 'TEAM_SIZE', current: 1, min: 2, shortfall: 1, message: 'Below minimum size (1 of 2).' },
      ],
    },
  ],
}

const FLAG = {
  flag_id: 'RF-1A2B3C4D',
  state: 'OPEN',
  event: { id: 12, ref: 'EV-7K3M9Q2D', slug: 'code-relay', title: 'Code Relay' },
  registration_id: 'RG-00000001',
  registration_state: 'CONFIRMED',
  participant: { name: 'Ada Student', unique_user_id: 'TF26-00000001' },
  changed_fields: ['year'],
  reasons: [{ constraint: 'year', field: 'year', message: 'Open to Year 4 students only.' }],
  created_at: '2027-02-01T10:00:00+05:30',
  resolved_at: null,
  resolved_by: null,
  resolution_reason: null,
}

function setupTeams(role: Role, extra: Record<string, Handler> = {}) {
  setCsrfCookie('tok')
  const event = fakeEvent()
  const fetch = installFetch({
    'GET /api/auth/me': meAs(role),
    [`GET ${EVENT_URL(12)}`]: evReply(event),
    'GET /api/admin/events/12/teams?page=1&page_size=25': { json: { ok: true, count: 1, next: null, previous: null, results: [TEAM], event: SUMMARY } },
    'GET /api/admin/events/12/teams/at-risk': { json: AT_RISK },
    'GET /api/admin/teams/TM-7K3M9Q2D': { json: { ok: true, team: TEAM } },
    ...extra,
  })
  const user = userEvent.setup()
  const rendered = renderApp('/events/12/teams')
  return { ...fetch, user, event, ...rendered }
}

describe('EventTeams page', () => {
  it('renders at-risk reason chips, roster table, awaiting sign-up held slot, and stays read-only for Coordinator', async () => {
    const { user, event, unmount } = setupTeams('EVENT_COORDINATOR')
    await screen.findByRole('heading', { name: event.title })
    const riskList = await screen.findByLabelText('Reasons for TM-7K3M9Q2D')
    expect(within(riskList).getByText('OUTSTANDING_INVITATIONS')).toBeInTheDocument()
    expect(within(riskList).getByText('TEAM_SIZE')).toBeInTheDocument()

    await user.click(await screen.findByRole('button', { name: 'Details for Vector Squad' }))
    const dialog = await screen.findByRole('dialog', { name: 'Vector Squad (TM-7K3M9Q2D)' })
    expect(within(dialog).getByText('Awaiting sign-up')).toBeInTheDocument()
    expect(within(dialog).getByText('Ada Leader')).toBeInTheDocument()
    expect(within(dialog).queryByRole('button', { name: /transfer leader|cancel team/i })).not.toBeInTheDocument()
    unmount()
  })

  it('shows Admin intervention buttons for Admin and filters roster by state/held reason', async () => {
    const { user, calls, event, unmount } = setupTeams('ADMIN', {
      'GET /api/admin/events/12/teams?state=CONFIRMED&page=1&page_size=25': { json: { ok: true, count: 0, next: null, previous: null, results: [], event: SUMMARY } },
    })
    await screen.findByRole('heading', { name: event.title })
    await user.click(await screen.findByRole('button', { name: 'Details for Vector Squad' }))
    const dialog = await screen.findByRole('dialog', { name: 'Vector Squad (TM-7K3M9Q2D)' })
    expect(within(dialog).getByRole('button', { name: 'Transfer leader' })).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Cancel team' })).toBeInTheDocument()
    await user.keyboard('{Escape}')

    await user.selectOptions(screen.getByLabelText('Team state'), 'CONFIRMED')
    await waitFor(() => expect(calls.some((c) => c.path.includes('state=CONFIRMED'))).toBe(true))
    expect(await screen.findByText('No teams to show.')).toBeInTheDocument()
    unmount()
  })

  it.each<Role>(['COIN_MANAGER', 'SIDEQUEST_MANAGER', 'VOLUNTEER', 'VENDOR'])('denies %s from Teams route', async (role) => {
    setCsrfCookie('tok')
    installFetch({ 'GET /api/auth/me': meAs(role), [`GET ${EVENT_URL(12)}`]: evReply(fakeEvent()) })
    const view = renderApp('/events/12/teams')
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    view.unmount()
  })

  it('redirects PARTICIPANT to /not-staff from Teams route', async () => {
    setCsrfCookie('tok')
    installFetch({ 'GET /api/auth/me': meAs('PARTICIPANT') })
    const view = renderApp('/events/12/teams')
    expect(await screen.findByRole('heading', { name: 'No staff access' })).toBeInTheDocument()
    view.unmount()
  })
})

describe('ReviewFlags page', () => {
  it('lists and resolves an open eligibility flag for Admin', async () => {
    setCsrfCookie('tok')
    const { calls } = installFetch({
      'GET /api/auth/me': meAs('ADMIN'),
      'GET /api/admin/registrations/review-flags?state=OPEN&page=1&page_size=25': { json: { ok: true, count: 1, next: null, previous: null, results: [FLAG] } },
      'POST /api/admin/registrations/review-flags/RF-1A2B3C4D/resolve': { json: { ok: true, replayed: false, flag: { ...FLAG, state: 'RESOLVED', resolution_reason: 'Committee approved' } } },
    })
    const user = userEvent.setup()
    const view = renderApp('/registrations/review-flags')
    await user.click(await screen.findByRole('button', { name: 'Resolve RF-1A2B3C4D' }))
    const dialog = await screen.findByRole('dialog', { name: 'Resolve RF-1A2B3C4D' })
    await user.type(within(dialog).getByLabelText('Reason'), 'Committee approved')
    await user.click(within(dialog).getByRole('button', { name: 'Confirm resolution' }))
    await waitFor(() => expect(calls.some((c) => c.path === '/api/admin/registrations/review-flags/RF-1A2B3C4D/resolve')).toBe(true))
    expect(await screen.findByText('Resolved RF-1A2B3C4D.')).toBeInTheDocument()
    view.unmount()
  })

  it.each<Role>(['EVENT_COORDINATOR', 'COIN_MANAGER', 'SIDEQUEST_MANAGER', 'VOLUNTEER', 'VENDOR'])('denies %s from review flags', async (role) => {
    setCsrfCookie('tok')
    installFetch({ 'GET /api/auth/me': meAs(role) })
    const view = renderApp('/registrations/review-flags')
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    view.unmount()
  })

  it('redirects PARTICIPANT to /not-staff from review flags', async () => {
    setCsrfCookie('tok')
    installFetch({ 'GET /api/auth/me': meAs('PARTICIPANT') })
    const view = renderApp('/registrations/review-flags')
    expect(await screen.findByRole('heading', { name: 'No staff access' })).toBeInTheDocument()
    view.unmount()
  })
})
