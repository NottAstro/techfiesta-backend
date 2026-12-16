import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { MysteryConfig } from '../../../api/mystery'
import type { Role } from '../../../api/types'
import { installFetch, setCsrfCookie } from '../../../test/fetchMock'
import type { Handler } from '../../../test/fetchMock'
import { fakeAccount } from '../../../test/fixtures'
import { renderApp } from '../../../test/render'

const meAs = (role: Role, uid = 'TF26-CREATOR1'): Handler => ({
  json: { ok: true, account: fakeAccount({ role, unique_user_id: uid }) },
})
const ok = (extra: Record<string, unknown>) => ({ json: { ok: true, ...extra } })

const SAMPLE_CONFIG: MysteryConfig = {
  ref: 'MQ-ABCD2345',
  activity_id: 2,
  event_ref: 'EV-AAAAAAAA',
  festival_day: 1,
  title: 'Golden Clue',
  description: 'Find the hidden mascot.',
  level: { id: 5, code: 'L1', label: 'Level 1', reward_coins: 50 },
  opens_local: '10:00',
  closes_local: '18:00',
  attempt_limit: 2,
  eligibility_rules: {},
  completion_rules: {},
  evidence_required: false,
  evidence_constraints: {},
  activity_kind: 'CLUE',
  verification_method: 'IN_SYSTEM',
  has_expected_answer: true,
  target_event_id: null,
  target_event_ref: null,
  coin_reward: 50,
  version: 1,
  state: 'PENDING_APPROVAL',
  created_by_id: 99,
  created_by_uid: 'TF26-CREATOR1',
  created_at: '2027-02-01T09:00:00+05:30',
  submitted_at: '2027-02-01T09:05:00+05:30',
  approved_by_id: null,
  approved_at: null,
  rejected_at: null,
  rejection_reason: '',
  activated_at: null,
  retired_at: null,
}

const MYSTERY_QUEUE_ROW = {
  ref: 'AT-MYST2345',
  state: 'SUBMITTED',
  version: 2,
  event_ref: 'EV-AAAAAAAA',
  session_ref: null,
  festival_day: 1,
  attempt_number_for_day: 1,
  quest_type: 'MYSTERY',
  activity_kind: 'PHOTO',
  mystery_ref: 'MQ-ABCD2345',
  mystery_title: 'Campus Photo',
  mystery_photo_ref: 'SF-11112222',
  tier: 'L1',
  tier_label: 'Level 1',
  terminal: null,
  terminal_reported: null,
  review_reason: null,
  review_reasons: [],
  open_flags: 0,
  escalated: false,
  is_retrospective: false,
  accuracy: null,
  time_taken_ms: null,
  score: null,
  speed: null,
  started_at: '2027-02-01T10:00:00+05:30',
  completed_at: '2027-02-01T10:00:00+05:30',
  submitted_at: '2027-02-01T10:00:00+05:30',
}

describe('SideQuest Mystery Quest UI', () => {
  it('allows Coin Manager to create draft without showing Approve/Reject or levels admin form', async () => {
    setCsrfCookie('tok')
    const { calls } = installFetch({
      'GET /api/auth/me': meAs('COIN_MANAGER', 'TF26-CREATOR1'),
      'GET /api/admin/sidequest/mystery': ok({ configs: [{ ...SAMPLE_CONFIG, state: 'DRAFT' }] }),
      'POST /api/admin/sidequest/mystery/MQ-ABCD2345/submit': ok({
        config: { ...SAMPLE_CONFIG, state: 'PENDING_APPROVAL' },
      }),
    })
    renderApp('/sidequest/mystery')
    await waitFor(() => expect(screen.getByText('Golden Clue')).toBeInTheDocument())
    expect(screen.queryByRole('heading', { name: 'Mystery difficulty levels' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Submit' }))
    await waitFor(() =>
      expect(calls.some((r) => r.method === 'POST' && r.path === '/api/admin/sidequest/mystery/MQ-ABCD2345/submit')).toBe(true),
    )
  })

  it('allows Admin to approve a pending Mystery Quest', async () => {
    setCsrfCookie('tok')
    const { calls } = installFetch({
      'GET /api/auth/me': meAs('ADMIN', 'TF26-ADMIN001'),
      'GET /api/admin/sidequest/mystery/levels': ok({
        levels: [{ id: 5, activity_id: 2, event_ref: 'EV-AAAAAAAA', code: 'L1', label: 'Level 1', sort: 0, reward_coins: 50, daily_limit: 2, active: true, version: 1 }],
      }),
      'GET /api/admin/sidequest/mystery': ok({ configs: [SAMPLE_CONFIG] }),
      'POST /api/admin/sidequest/mystery/MQ-ABCD2345/approve': ok({ config: { ...SAMPLE_CONFIG, state: 'APPROVED', approved_by_id: 1 } }),
    })
    renderApp('/sidequest/mystery')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Approve' })).toBeInTheDocument())
    await userEvent.click(screen.getByRole('button', { name: 'Approve' }))
    await waitFor(() =>
      expect(calls.some((r) => r.method === 'POST' && r.path === '/api/admin/sidequest/mystery/MQ-ABCD2345/approve')).toBe(true),
    )
  })

  it('hides direct approve checkbox from Volunteer on verify page and submits without approve', async () => {
    setCsrfCookie('tok')
    const { calls } = installFetch({
      'GET /api/auth/me': meAs('VOLUNTEER', 'TF26-VOLUN001'),
      'POST /api/staff/sidequest/mystery/verify': ok({
        attempt: { ref: 'AT-ABCD2345', state: 'SUBMITTED', version: 2, activity_kind: 'SPONSOR_BOOTH', reward_entry_ref: null, first_completion_entry_ref: null },
        approved: false,
      }),
    })
    renderApp('/sidequest/mystery/verify')
    await waitFor(() => expect(screen.getByLabelText('Participant identifier')).toBeInTheDocument())
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Participant identifier'), 'TF26-ABCDEFGH')
    await userEvent.type(screen.getByLabelText('Verification note / reason (required)'), 'Visited sponsor booth B2')
    await userEvent.click(screen.getByRole('button', { name: 'Verify completion' }))
    expect(await screen.findByText(/Verified attempt AT-ABCD2345 in state SUBMITTED/)).toHaveAttribute('role', 'status')
    const post = calls.find((r) => r.method === 'POST' && r.path === '/api/staff/sidequest/mystery/verify')
    expect(post).toBeDefined()
    expect(post?.body).not.toHaveProperty('approve', true)
  })

  it('filters review queue by quest_type=MYSTERY and renders photo attempt without terminal', async () => {
    setCsrfCookie('tok')
    const { calls } = installFetch({
      'GET /api/auth/me': meAs('SIDEQUEST_MANAGER', 'TF26-SQM00001'),
      'GET /api/staff/sidequest/review': ok({ results: [MYSTERY_QUEUE_ROW] }),
      'GET /api/staff/sidequest/review?quest_type=MYSTERY': ok({ results: [MYSTERY_QUEUE_ROW] }),
    })
    renderApp('/sidequest/review')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Mystery Quest' })).toBeInTheDocument())
    await userEvent.click(screen.getByRole('button', { name: 'Mystery Quest' }))
    await waitFor(() =>
      expect(calls.some((r) => r.path === '/api/staff/sidequest/review?quest_type=MYSTERY')).toBe(true),
    )
    expect(screen.getByText('AT-MYST2345')).toBeInTheDocument()
  })
})
