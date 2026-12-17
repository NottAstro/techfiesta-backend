import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { AttemptDetail, FlagItem, ReversalDueItem, ReviewQueueItem } from '../../../api/sidequest'
import type { Role } from '../../../api/types'
import { installFetch, setCsrfCookie } from '../../../test/fetchMock'
import type { Handler } from '../../../test/fetchMock'
import { fakeAccount } from '../../../test/fixtures'
import { renderApp } from '../../../test/render'

// Slice 4.8c (plan C.8): flag form on session board, review queue + bulk approve, attempt detail +
// thresholds + evidence + force-settle, unresolved flags resolution, and reversals due. Fake names only.

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const ok = (extra: Record<string, unknown>) => ({ json: { ok: true, ...extra } })

const QUEUE_ROW: ReviewQueueItem = {
  ref: 'AT-ABCD2345',
  state: 'SUBMITTED',
  version: 2,
  event_ref: 'EV-AAAAAAAA',
  session_ref: 'LS-ABCD2345',
  festival_day: 1,
  attempt_number_for_day: 1,
  tier: 'EASY',
  tier_label: 'Easy',
  terminal: 'LAB-A-01',
  terminal_reported: 'LAB-A-01',
  review_reason: null,
  review_reasons: [],
  open_flags: 0,
  escalated: false,
  is_retrospective: false,
  accuracy: '97.50',
  time_taken_ms: 42000,
  score: '120.00',
  speed: '62.00',
  started_at: '2027-02-01T10:00:00+05:30',
  completed_at: '2027-02-01T10:01:00+05:30',
  submitted_at: '2027-02-01T10:02:00+05:30',
}

const DETAIL_FULL: AttemptDetail = {
  visibility: 'FULL',
  ref: 'AT-ABCD2345',
  state: 'FLAGGED',
  version: 3,
  event_ref: 'EV-AAAAAAAA',
  session_ref: 'LS-ABCD2345',
  festival_day: 1,
  attempt_number_for_day: 1,
  tier: { code: 'EASY', label: 'Easy', reward_coins: 10, min_accuracy: '90.00', min_score: null, min_speed: null },
  terminal_assigned: 'LAB-A-01',
  started_at: '2027-02-01T10:00:00+05:30',
  completed_at: '2027-02-01T10:01:00+05:30',
  is_retrospective: false,
  participant: { full_name: 'Fake Student', unique_user_id: 'TF26-ABCDEFGH' },
  result: {
    result_file_ref: 'RF-ABCD2345',
    terminal_reported: 'LAB-A-01',
    accuracy: '97.50',
    time_taken_ms: 42000,
    score: '120.00',
    speed: '62.00',
    error_count: 0,
    external_result_id: null,
    submitted_at: '2027-02-01T10:02:00+05:30',
  },
  flags: [
    {
      ref: 'PF-ABCD2345',
      observation: 'PHONE',
      reason: 'Spotted phone',
      recommended_outcome: 'DISQUALIFY',
      terminal_code: 'LAB-A-01',
      is_post_reward: false,
      created_at: '2027-02-01T10:03:00+05:30',
      own: false,
      resolution: null,
    },
  ],
  notes: [{ id: 1, kind: 'EVIDENCE', text: '', flag_ref: 'PF-ABCD2345', created_at: '2027-02-01T10:03:00+05:30', own: false, evidence_ref: 'SF-ABCD2345' }],
  decisions: [],
  allowed_decisions: ['APPROVE', 'REJECT', 'DISQUALIFY', 'ESCALATE'],
  can_force_settle: true,
}

async function openAt(path: string, role: Role, routes: Record<string, Handler>, heading: string | RegExp) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': meAs(role), ...routes })
  const user = userEvent.setup()
  renderApp(path)
  await screen.findByRole('heading', { level: 1, name: heading })
  return { ...fetch, user }
}

describe('SideQuest 4.8c portal screens', () => {
  it('allows flagging an attempt from the session board with the immutable notice (FR-RBAC-11)', async () => {
    const session = { ref: 'LS-ABCD2345', activity_id: 1, quest_type: 'TYPING', event_ref: 'EV-AAAAAAAA', day_number: 1, label: 'Day 1', opened_at: null, closed_at: null, is_open: true }
    const { user, calls } = await openAt(
      '/sidequest/board/LS-ABCD2345',
      'VOLUNTEER',
      {
        'GET /api/staff/sidequest/sessions/LS-ABCD2345/board': ok({
          session,
          terminals: [{ id: 1, code: 'LAB-A-01', label: '', status: 'AVAILABLE', occupied: true, attempt: { ref: 'AT-ABCD2345', tier: 'EASY', started_at: '2027-02-01T10:00:00+05:30', in_this_session: true } }],
        }),
        'POST /api/staff/sidequest/attempts/AT-ABCD2345/flag': { status: 201, json: { ok: true, flag: { ref: 'PF-NEW12345' }, attempt: { ref: 'AT-ABCD2345', state: 'FLAGGED', version: 2 }, evidence_count: 1 } },
      },
      'Terminal board',
    )
    await user.click(await screen.findByRole('button', { name: 'Flag' }))
    expect(screen.getByRole('note')).toHaveTextContent('Flags cannot be edited or withdrawn')
    await user.type(screen.getByLabelText('Reason'), 'Phone in lap')
    await user.upload(screen.getByLabelText(/Evidence attachments/), new File(['\x89PNG\r\n\x1a\n'], 'photo.png', { type: 'image/png' }))
    await user.click(screen.getByRole('button', { name: 'Submit flag' }))
    expect(await screen.findByText('Flag PF-NEW12345 raised.')).toBeInTheDocument()
    const sent = calls.find((c) => c.path === '/api/staff/sidequest/attempts/AT-ABCD2345/flag')
    expect(sent?.body).toBeInstanceOf(FormData)
  })

  it('shows the review queue without participant names and bulk approves clean rows after confirm', async () => {
    const { user, calls } = await openAt(
      '/sidequest/review',
      'SIDEQUEST_MANAGER',
      {
        'GET /api/staff/sidequest/review': ok({ results: [QUEUE_ROW] }),
        'POST /api/staff/sidequest/review/bulk-approve': ok({ results: [{ ref: 'AT-ABCD2345', status: 'approved', state: 'REWARDED' }] }),
      },
      'SideQuest review queue',
    )
    const table = await screen.findByRole('table', { name: 'Attempts awaiting review' })
    expect(within(table).getByText('AT-ABCD2345')).toBeInTheDocument()
    expect(table).not.toHaveTextContent('Fake Student')
    await user.click(screen.getByRole('button', { name: 'Bulk approve clean (1)' }))
    await user.click(screen.getByRole('button', { name: 'Confirm approve (1)' }))
    await waitFor(() => expect(calls.some((c) => c.path === '/api/staff/sidequest/review/bulk-approve')).toBe(true))
    expect(await screen.findByText(/AT-ABCD2345: approved/)).toBeInTheDocument()
  })

  it('shows attempt detail with thresholds, evidence download link and Admin force-settle confirmation', async () => {
    const { user, calls } = await openAt(
      '/sidequest/attempts/AT-ABCD2345',
      'ADMIN',
      {
        'GET /api/staff/sidequest/attempts/AT-ABCD2345': ok({ attempt: DETAIL_FULL }),
        'POST /api/staff/sidequest/attempts/AT-ABCD2345/force-settle': ok({ attempt: { ref: 'AT-ABCD2345', state: 'REJECTED', version: 4 } }),
      },
      'Attempt AT-ABCD2345',
    )
    expect(await screen.findByText(/Fake Student/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Download evidence \(SF-ABCD2345\)/ })).toHaveAttribute('href', '/api/staff/sidequest/evidence/SF-ABCD2345')
    const settleBtn = screen.getByRole('button', { name: 'Force settle' })
    expect(settleBtn).toBeDisabled()
    await user.type(screen.getByLabelText('Reason'), 'Reviewed camera')
    await user.type(screen.getByLabelText('Type SETTLE to confirm'), 'SETTLE')
    expect(settleBtn).toBeEnabled()
    await user.click(settleBtn)
    await waitFor(() => expect(calls.some((c) => c.path === '/api/staff/sidequest/attempts/AT-ABCD2345/force-settle')).toBe(true))
  })

  it('lists unresolved flags across decided and flagged attempts and resolves decided flags', async () => {
    const decidedFlag: FlagItem = {
      ref: 'PF-DECIDED1',
      attempt_ref: 'AT-DECIDED1',
      attempt_state: 'REWARDED',
      event_ref: 'EV-AAAAAAAA',
      session_ref: 'LS-ABCD2345',
      day_number: 1,
      observation: 'OTHER',
      reason: 'Post-reward audit',
      recommended_outcome: null,
      terminal_code: 'LAB-A-01',
      is_post_reward: true,
      created_at: null,
      resolved: false,
    }
    const { user, calls } = await openAt(
      '/sidequest/flags/unresolved',
      'SIDEQUEST_MANAGER',
      {
        'GET /api/staff/sidequest/flags/unresolved': ok({ results: [decidedFlag] }),
        'POST /api/staff/sidequest/flags/PF-DECIDED1/resolve': ok({ resolution: { flag_ref: 'PF-DECIDED1', kind: 'DISQUALIFIED', decision: 'DISQUALIFY' }, reversals_due: [] }),
      },
      'Unresolved SideQuest flags',
    )
    await user.click(await screen.findByRole('button', { name: 'Resolve' }))
    await user.selectOptions(screen.getByLabelText('Resolution'), 'DISQUALIFY')
    await user.type(screen.getByLabelText('Reason'), 'Confirmed issue')
    await user.click(screen.getByRole('button', { name: 'Confirm resolve' }))
    await waitFor(() => expect(calls.some((c) => c.path === '/api/staff/sidequest/flags/PF-DECIDED1/resolve')).toBe(true))
  })

  it('shows SD-116 notice when Coin Manager files a ReversalDue and hides Admin Waive', async () => {
    const due: ReversalDueItem = {
      ref: 'RD-DUE12345',
      status: 'OPEN',
      attempt_ref: 'AT-ABCD2345',
      attempt_state: 'DISQUALIFIED',
      flag_ref: 'PF-ABCD2345',
      transaction_id: 'TX-REWARD01',
      amount: 25,
      raised_at: null,
      reason: 'Disqualified',
      reversal_request_ref: null,
      filed_at: null,
      waived_at: null,
      waive_reason: null,
    }
    const { user, calls } = await openAt(
      '/sidequest/reversals-due',
      'COIN_MANAGER',
      {
        'GET /api/staff/sidequest/reversals-due': ok({ results: [due] }),
        'POST /api/staff/sidequest/reversals-due/RD-DUE12345/file': { status: 202, json: { ok: true, reversal_due: { ...due, status: 'FILED', reversal_request_ref: 'RV-11111111' }, reversal_request_ref: 'RV-11111111', applied: false } },
      },
      'SideQuest reversals due',
    )
    expect(await screen.findByText('RD-DUE12345')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Waive' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'File reversal' }))
    expect(screen.getByRole('note')).toHaveTextContent('The participant sees this reason.')
    await user.type(screen.getByLabelText('Reason'), 'Disqualification reversal')
    await user.click(screen.getByRole('button', { name: 'Confirm' }))
    await waitFor(() => expect(calls.some((c) => c.path === '/api/staff/sidequest/reversals-due/RD-DUE12345/file')).toBe(true))
  })

  it('lets an Admin waive a reversal that was filed and rejected, and offers no second filing (4.14c)', async () => {
    const due: ReversalDueItem = {
      ref: 'RD-REJ12345',
      status: 'REJECTED',
      attempt_ref: 'AT-ABCD2345',
      attempt_state: 'DISQUALIFIED',
      flag_ref: null,
      transaction_id: 'TX-REWARD01',
      amount: 25,
      raised_at: null,
      reason: 'Disqualified',
      reversal_request_ref: 'RV-11111111',
      filed_at: null,
      waived_at: null,
      waive_reason: null,
    }
    const { user, calls } = await openAt(
      '/sidequest/reversals-due',
      'ADMIN',
      {
        'GET /api/staff/sidequest/reversals-due': ok({ results: [due] }),
        'POST /api/staff/sidequest/reversals-due/RD-REJ12345/waive': ok({ reversal_due: { ...due, status: 'WAIVED' } }),
      },
      'SideQuest reversals due',
    )
    await user.click(await screen.findByRole('button', { name: 'Waive' }))
    expect(screen.queryByRole('button', { name: 'File reversal' })).not.toBeInTheDocument()
    await user.type(screen.getByLabelText('Reason'), 'Coins already spent')
    await user.click(screen.getByRole('button', { name: 'Confirm' }))
    await waitFor(() => expect(calls.some((c) => c.path === '/api/staff/sidequest/reversals-due/RD-REJ12345/waive')).toBe(true))
  })
})
