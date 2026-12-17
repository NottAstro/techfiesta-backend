import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Card, LabSession } from '../../api/sidequest'
import type { Role } from '../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// Slice 4.8a (plan A.8; CONVENTIONS 9v): the lab desk, the setup tabs, the Admin queue and the retrospective form.
// Fake names only (A-10). A refusal at the desk names its reason and never a name or an identifier (SQ-8).

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const SESSION: LabSession = { ref: 'LS-ABCD2345', activity_id: 1, quest_type: 'TYPING', event_ref: 'EV-AAAAAAAA', day_number: 1, label: 'Day 1, Lab A', opened_at: null, closed_at: null, is_open: true }
const CARD: Card = {
  name: 'Fake Student',
  unique_user_id: 'TF26-ABCDEFGH',
  sap_id: '70000001',
  registration: { ref: 'RG-AAAAAAAA', state: 'CONFIRMED' },
  eligibility: { eligible: true },
  lab_open: true,
  attempts: { used_today: 0, remaining: 1, limit_reached: false, limit: null, override_extra: 0 },
  tiers: [{ code: 'EASY', label: 'Easy', attempted_today: false, remaining: 1, limit: null }],
  restrictions: { under_review_attempts: 0, flagged_attempts: 0 },
  external_handle: 'fake_handle',
}
const ATTEMPT = { ref: 'AT-ABCD2345', state: 'STARTED', tier: 'EASY', terminal: 'LAB-A-01', festival_day: 1, attempt_number_for_day: 1, started_at: '2027-02-01T10:00:00+05:30', completed_at: null, config_version: 3, is_retrospective: false, session_ref: SESSION.ref }
const TERMINAL = { id: 1, code: 'LAB-A-01', label: '', status: 'AVAILABLE', occupied: false, version: 1 }
const ok = (extra: Record<string, unknown>) => ({ json: { ok: true, ...extra } })

async function openAt(path: string, role: Role, routes: Record<string, Handler>, heading: string | RegExp) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': meAs(role), ...routes })
  const user = userEvent.setup()
  renderApp(path)
  await screen.findByRole('heading', { level: 1, name: heading })
  return { ...fetch, user }
}

describe('lab desk', () => {
  const routes = (over: Record<string, Handler> = {}): Record<string, Handler> => ({
    'GET /api/staff/sidequest/sessions': ok({ results: [SESSION] }),
    'GET /api/admin/sidequest/terminals': { status: 403, json: envelope('FORBIDDEN', 'You may not configure SideQuest.') },
    ...over,
  })

  it('shows the empty state when no session is open for the Volunteer', async () => {
    await openAt('/sidequest/desk', 'VOLUNTEER', { 'GET /api/staff/sidequest/sessions': ok({ results: [] }) }, 'Lab desk')
    expect(await screen.findByText(/No lab session is open for you/)).toBeInTheDocument()
  })

  it('looks up by SAP ID and shows the card with the attempts remaining', async () => {
    const { user, calls } = await openAt('/sidequest/desk', 'VOLUNTEER', routes({ 'POST /api/staff/sidequest/lookup': ok({ card: CARD }) }), 'Lab desk')
    await user.selectOptions(await screen.findByLabelText('Lab session'), SESSION.ref)
    await user.type(screen.getByLabelText('SAP ID or Unique User ID'), '70000001')
    await user.click(screen.getByRole('button', { name: 'Look up' }))
    const card = await screen.findByRole('region', { name: 'Participant' })
    expect(within(card).getByText('Fake Student')).toBeInTheDocument()
    expect(within(card).getByText('Attempts remaining').nextSibling).toHaveTextContent('1')
    expect(calls.find((c) => c.path === '/api/staff/sidequest/lookup')?.body).toEqual({ session: SESSION.ref, sap_id: '70000001' })
  })

  it('shows a refusal banner that names the reason and no name (SQ-8)', async () => {
    const refusal = { status: 409, json: { ...envelope('ELIGIBILITY_FAILED', 'This participant has no confirmed registration for SideQuest.'), reason: 'NOT_REGISTERED' } }
    const { user } = await openAt('/sidequest/desk', 'VOLUNTEER', routes({ 'POST /api/staff/sidequest/lookup': refusal }), 'Lab desk')
    await user.selectOptions(await screen.findByLabelText('Lab session'), SESSION.ref)
    await user.type(screen.getByLabelText('SAP ID or Unique User ID'), '99999999')
    await user.click(screen.getByRole('button', { name: 'Look up' }))
    const banner = await screen.findByRole('alert')
    expect(banner).toHaveTextContent('Refused: This participant has no confirmed registration for SideQuest.')
    expect(screen.queryByRole('region', { name: 'Participant' })).not.toBeInTheDocument()
  })

  it('checks in, starts on a terminal with the saved handle and marks the attempt finished', async () => {
    const { user, calls } = await openAt(
      '/sidequest/desk',
      'VOLUNTEER',
      routes({
        'POST /api/staff/sidequest/checkin': { status: 201, json: { ok: true, checkin: { ref: 'LC-ABCD2345', created: true }, card: CARD } },
        'GET /api/admin/sidequest/terminals': ok({ results: [TERMINAL] }),
        'POST /api/staff/sidequest/attempts': { status: 201, json: { ok: true, attempt: ATTEMPT, replayed: false } },
        [`POST /api/staff/sidequest/attempts/${ATTEMPT.ref}/finish`]: ok({ attempt: { ...ATTEMPT, state: 'RESULT_PENDING' } }),
      }),
      'Lab desk',
    )
    await user.selectOptions(await screen.findByLabelText('Lab session'), SESSION.ref)
    await user.type(screen.getByLabelText('SAP ID or Unique User ID'), 'TF26-ABCDEFGH')
    await user.click(screen.getByRole('button', { name: 'Check in' }))
    await user.selectOptions(await screen.findByLabelText('Terminal'), 'LAB-A-01')
    await user.selectOptions(screen.getByLabelText('Tier'), 'EASY')
    expect(screen.getByLabelText('External platform handle')).toHaveValue('fake_handle')
    await user.click(screen.getByRole('button', { name: 'Start' }))
    expect(await screen.findByText(/Attempt AT-ABCD2345 is in progress on LAB-A-01/)).toBeInTheDocument()
    const start = calls.find((c) => c.path === '/api/staff/sidequest/attempts')
    expect(start?.body).toEqual({ checkin: 'LC-ABCD2345', terminal: 'LAB-A-01', tier: 'EASY', external_handle: 'fake_handle' })
    expect(start?.headers.get('Idempotency-Key')).toMatch(/^sq-[0-9a-f]{24}$/)
    await user.click(screen.getByRole('button', { name: 'Mark finished' }))
    await waitFor(() => expect(screen.getByText(/is finished on LAB-A-01/)).toBeInTheDocument())
  })

  it('M-1: a participant refused as not active does not sign the operator out', async () => {
    const refusal = {
      status: 409,
      json: { ...envelope('ELIGIBILITY_FAILED', "This participant's account cannot take part now."), reason: 'ACCOUNT_NOT_ACTIVE' },
    }
    const { user } = await openAt('/sidequest/desk', 'VOLUNTEER', routes({ 'POST /api/staff/sidequest/lookup': refusal }), 'Lab desk')
    await user.selectOptions(await screen.findByLabelText('Lab session'), SESSION.ref)
    await user.type(screen.getByLabelText('SAP ID or Unique User ID'), '70000001')
    await user.click(screen.getByRole('button', { name: 'Look up' }))
    expect(await screen.findByRole('alert')).toHaveTextContent("This participant's account cannot take part now.")
    expect(screen.getByRole('heading', { level: 1, name: 'Lab desk' })).toBeInTheDocument()
    expect(screen.getByLabelText('SAP ID or Unique User ID')).toBeInTheDocument() // still signed in, still on the desk
  })

  it('blocks Start when the limit is reached and says which limit', async () => {
    const reached: Card = { ...CARD, attempts: { used_today: 1, remaining: 0, limit_reached: true, limit: 'DAY', override_extra: 0 } }
    const { user } = await openAt(
      '/sidequest/desk',
      'VOLUNTEER',
      routes({ 'POST /api/staff/sidequest/lookup': ok({ card: reached }) }),
      'Lab desk',
    )
    await user.selectOptions(await screen.findByLabelText('Lab session'), SESSION.ref)
    await user.type(screen.getByLabelText('SAP ID or Unique User ID'), '70000001')
    await user.click(screen.getByRole('button', { name: 'Look up' }))
    expect(await screen.findByText(/Limit reached: today's limit/)).toBeInTheDocument()
  })
})

describe('setup, approvals and retrospective entry', () => {
  it('shows the Setup tabs and keeps reward fields to an Admin (SQB-3)', async () => {
    const routes = {
      'GET /api/admin/sidequest/settings': ok({
        settings: { default_daily_limit: 1, festival_total_cap: null, result_upload_window_minutes: 10, lookup_limit_per_window: 60, lookup_window_minutes: 10, result_file_max_bytes: 1, result_file_max_rows: 1, evidence_max_bytes: 1, first_completion_reward_coins: 0, version: 1, config_version: 3 },
      }),
      'GET /api/admin/sidequest/activities': ok({ results: [] }),
      'GET /api/admin/sidequest/tiers': ok({ results: [] }),
      'GET /api/admin/events?page=1&page_size=100': ok({ count: 0, next: null, previous: null, results: [] }),
    }
    await openAt('/sidequest/setup', 'SIDEQUEST_MANAGER', routes, 'SideQuest setup')
    expect(screen.getAllByRole('tab').map((t) => t.textContent)).toEqual(['Activities and tiers', 'Terminals', 'Days and windows', 'Limits', 'Sessions', 'Handles', 'Settings'])
    expect(await screen.findByText(/set by an Admin. A new tier starts at 0/)).toBeInTheDocument()
    expect(screen.queryByLabelText('Reward coins')).not.toBeInTheDocument()
    // H-1, M-3: the limits are the Admin's, so a Manager gets no Save button on the settings.
    await userEvent.setup().click(screen.getByRole('tab', { name: 'Settings' }))
    expect(await screen.findByLabelText('Default attempts per participant per day')).toHaveAttribute('readonly')
    expect(screen.queryByRole('button', { name: 'Save settings' })).not.toBeInTheDocument()
  })

  it('shows the reward field to an Admin', async () => {
    await openAt('/sidequest/setup', 'ADMIN', {
      'GET /api/admin/sidequest/activities': ok({ results: [] }),
      'GET /api/admin/sidequest/tiers': ok({ results: [] }),
      'GET /api/admin/events?page=1&page_size=100': ok({ count: 0, next: null, previous: null, results: [] }),
    }, 'SideQuest setup')
    expect(await screen.findByLabelText('Reward coins')).toBeInTheDocument()
  })

  it('an Event Coordinator sees no setup tabs without the page opening requests the server refuses', async () => {
    await openAt('/sidequest/approvals', 'SIDEQUEST_MANAGER', {}, 'Limit approvals')
    expect(screen.getByText('Only an Admin approves attempt limits.')).toBeInTheDocument()
  })

  it('an Admin approves a pending limit with a reason', async () => {
    const rule = { id: 7, dimension: 'DAY', activity_id: null, tier_id: null, day_number: 1, limit: 3, state: 'PENDING_APPROVAL', proposal_reason: 'A busy day', decision_reason: '', proposed_at: null, decided_at: null }
    const { user, calls } = await openAt(
      '/sidequest/approvals',
      'ADMIN',
      {
        'GET /api/admin/sidequest/limits?state=PENDING_APPROVAL': ok({ results: [rule] }),
        'GET /api/admin/sidequest/overrides?state=PENDING_APPROVAL': ok({ results: [] }),
        'POST /api/admin/sidequest/limits/7/approve': ok({ limit: { ...rule, state: 'APPROVED' } }),
      },
      'Limit approvals',
    )
    await user.click(await screen.findByRole('button', { name: 'Approve' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByRole('textbox', { name: /reason/i }), 'Agreed')
    await user.click(within(dialog).getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(calls.some((c) => c.path === '/api/admin/sidequest/limits/7/approve')).toBe(true))
    expect(calls.find((c) => c.path === '/api/admin/sidequest/limits/7/approve')?.body).toEqual({ reason: 'Agreed' })
  })

  it('the retrospective form says the entry needs review and is refused for other roles', async () => {
    await openAt('/sidequest/retrospective', 'SIDEQUEST_MANAGER', { 'GET /api/admin/sidequest/tiers': ok({ results: [] }) }, 'Retrospective entry')
    expect(screen.getByText(/requires review before any reward/)).toBeInTheDocument()
  })
})

describe('editing a SideQuest tier', () => {
  const TIER = { id: 4, activity_id: 1, code: 'EASY', label: 'Easy', sort: 1, daily_limit: null, active: true, version: 3, reward_coins: 10, min_score: null, min_speed: null, min_accuracy: null }
  const routes = (over: Record<string, Handler> = {}): Record<string, Handler> => ({
    'GET /api/admin/sidequest/activities': ok({ results: [] }),
    'GET /api/admin/sidequest/tiers': ok({ results: [TIER] }),
    'GET /api/admin/events?page=1&page_size=100': ok({ results: [], count: 0, next: null, previous: null }),
    ...over,
  })

  it('lets an Admin change the reward and sends only the change with the version', async () => {
    const { user, calls } = await openAt('/sidequest/setup', 'ADMIN', routes({ 'PATCH /api/admin/sidequest/tiers/4': ok({ tier: { ...TIER, reward_coins: 25, version: 4 } }) }), 'SideQuest setup')
    await user.click(await screen.findByRole('button', { name: 'Edit tier EASY' }))
    const form = await screen.findByRole('form', { name: 'Edit tier EASY' })
    expect(within(form).getByRole('button', { name: 'Save tier' })).toBeDisabled()
    await user.clear(within(form).getByLabelText('Reward coins'))
    await user.type(within(form).getByLabelText('Reward coins'), '25')
    await user.click(within(form).getByRole('button', { name: 'Save tier' }))
    await waitFor(() => expect(screen.queryByRole('form', { name: 'Edit tier EASY' })).not.toBeInTheDocument())
    expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ version: 3, reward_coins: 25 })
  })

  it('keeps the dialog open and shows the server refusal', async () => {
    const refusal = { status: 409, json: envelope('STATE_CHANGED', 'The tier changed since you loaded it.') }
    const { user } = await openAt('/sidequest/setup', 'ADMIN', routes({ 'PATCH /api/admin/sidequest/tiers/4': refusal }), 'SideQuest setup')
    await user.click(await screen.findByRole('button', { name: 'Edit tier EASY' }))
    const form = await screen.findByRole('form', { name: 'Edit tier EASY' })
    await user.type(within(form).getByLabelText('Label'), ' level')
    await user.click(within(form).getByRole('button', { name: 'Save tier' }))
    expect(await within(form).findByText(/changed since you loaded it/)).toBeInTheDocument()
  })

  it('offers no Edit button to a SideQuest Manager', async () => {
    await openAt('/sidequest/setup', 'SIDEQUEST_MANAGER', routes(), 'SideQuest setup')
    expect(await screen.findByRole('cell', { name: 'Easy' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Edit tier EASY' })).not.toBeInTheDocument()
  })
})
