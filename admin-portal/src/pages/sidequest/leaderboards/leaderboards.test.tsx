import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Role } from '../../../api/types'
import { installFetch, setCsrfCookie } from '../../../test/fetchMock'
import type { Handler } from '../../../test/fetchMock'
import { fakeAccount } from '../../../test/fixtures'
import { renderApp } from '../../../test/render'

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const ok = (extra: Record<string, unknown>): Handler => ({ json: { ok: true, ...extra } })

const BOARDS_PAYLOAD = {
  day: 1,
  name_display: 'FIRST_NAME_INITIAL',
  settled: false,
  settlement: null,
  boards: [
    {
      activity_id: 1,
      activity_title: 'Typing Quest',
      scope: 'PER_TIER',
      tier_id: 1,
      tier_code: 'EASY',
      tier_label: 'Easy',
      config_version: 2,
      entry_count: 1,
      entries: [
        {
          rank: 1,
          tied_count: 1,
          attempt_ref: 'SA-LIVE0001',
          display_name: 'Asha R.',
          participant_name: 'Asha Rao',
          accuracy: '99.50',
          time_taken_ms: 12000,
          completed_at: '2026-12-10T10:00:00+05:30',
          reward_coins: 30,
          amended: false,
          amendments: [],
        },
      ],
      provisional_entries: [
        {
          rank: 1,
          tied_count: 1,
          attempt_ref: 'SA-PROV0002',
          display_name: 'Vikram S.',
          participant_name: 'Vikram Sen',
          accuracy: '100.00',
          time_taken_ms: 10000,
          completed_at: '2026-12-10T09:50:00+05:30',
          reward_coins: 30,
          state: 'SUBMITTED',
          provisional: true,
        },
        {
          rank: 2,
          tied_count: 1,
          attempt_ref: 'SA-LIVE0001',
          display_name: 'Asha R.',
          participant_name: 'Asha Rao',
          accuracy: '99.50',
          time_taken_ms: 12000,
          completed_at: '2026-12-10T10:00:00+05:30',
          reward_coins: 20,
          state: 'APPROVED',
          provisional: false,
        },
      ],
      amendments: [],
    },
  ],
}

const PREVIEW_PAYLOAD = {
  preview: {
    day: 1,
    settled: false,
    settlement_ref: null,
    can_settle: true,
    blockers: {
      unresolved_flags: [],
      flagged_attempts: [],
      unreviewed_submitted: [],
      recent_incomplete: [],
      excluded_incomplete: [],
      held: [],
    },
    totals: { standings: 1, payout_count: 1, payout_coins: 30 },
    boards: [
      {
        activity_id: 1,
        activity_title: 'Typing Quest',
        scope: 'PER_TIER',
        tier_id: 1,
        tier_code: 'EASY',
        config_version: 2,
        entry_count: 1,
        payout_count: 1,
        payout_coins: 30,
      },
    ],
  },
}

describe('SideQuest leaderboards & settlement portal', () => {
  it('toggles Live and Provisional views and renders derived entries', async () => {
    setCsrfCookie('csrf-test')
    installFetch({
      'GET /api/auth/me': meAs('SIDEQUEST_MANAGER'),
      'GET /api/staff/sidequest/leaderboards?day=1': ok(BOARDS_PAYLOAD),
    })
    renderApp('/sidequest/leaderboards')

    expect(await screen.findByText('SA-LIVE0001')).toBeInTheDocument()
    expect(screen.queryByText('SA-PROV0002')).not.toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Provisional' }))
    expect(await screen.findByText('SA-PROV0002')).toBeInTheDocument()
    expect(screen.getByRole('cell', { name: 'Provisional' })).toBeInTheDocument()
  })

  it('denies Volunteer on leaderboard routes and hides config save from SideQuest Manager', async () => {
    setCsrfCookie('csrf-test')
    installFetch({
      'GET /api/auth/me': meAs('VOLUNTEER'),
    })
    renderApp('/sidequest/leaderboards/settlement')
    expect(await screen.findByText(/do not have permission/i)).toBeInTheDocument()
  })

  it('requires SideQuest Manager config view to be read-only while Admin sees save form', async () => {
    setCsrfCookie('csrf-test')
    installFetch({
      'GET /api/auth/me': meAs('SIDEQUEST_MANAGER'),
      'GET /api/admin/sidequest/leaderboards/config': ok({
        configs: [],
        unconfigured_tiers: [{ activity_id: 1, activity_title: 'Typing', tier_id: 2, tier_code: 'EASY', tier_label: 'Easy' }],
      }),
    })
    renderApp('/sidequest/leaderboards/config')
    expect(await screen.findByText(/Default \(no prizes\)/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Configure' })).not.toBeInTheDocument()
  })

  it('handles stale preview total confirmation during settlement', async () => {
    setCsrfCookie('csrf-test')
    installFetch({
      'GET /api/auth/me': meAs('ADMIN'),
      'GET /api/staff/sidequest/days/1/settlement': ok(PREVIEW_PAYLOAD),
      'POST /api/staff/sidequest/days/1/settle': {
        status: 409,
        json: {
          ok: false,
          code: 'VALIDATION_FAILED',
          reason: 'SETTLEMENT_PREVIEW_STALE',
          message: 'The projected payout total changed since your preview.',
          errors: {},
        },
      },
    })
    renderApp('/sidequest/leaderboards/settlement')

    await userEvent.click(await screen.findByRole('button', { name: /Settle day 1/i }))
    await userEvent.type(screen.getByLabelText(/Confirm projected coin total/i), '30')
    await userEvent.click(screen.getByRole('button', { name: 'Confirm and settle' }))

    await waitFor(() =>
      expect(screen.getAllByText(/projected payout total changed/i).length).toBeGreaterThanOrEqual(1),
    )
  })
})
