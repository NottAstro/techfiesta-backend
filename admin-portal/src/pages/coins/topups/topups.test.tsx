import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Role } from '../../../api/types'
import type { TopUpDetail, TopUpRow } from '../../../api/topups'
import { envelope, installFetch, setCsrfCookie } from '../../../test/fetchMock'
import type { Handler, Reply } from '../../../test/fetchMock'
import { fakeAccount } from '../../../test/fixtures'
import { renderApp } from '../../../test/render'

// Slice 4.11a2 (§C.8): Top-ups exceptions tab, detail drawer, top-up mode reversal dialog, and approval queue display.

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const TU = 'TU-7K2M9QXA'
const PY = 'PY-3H4J5K6M'
const TX = 'TX-9A8B7C6D'
const RV = 'RV-22334455'
const UID = 'TF26-ABCD2345'

function topupRow(over: Partial<TopUpRow> = {}): TopUpRow {
  return {
    ref: TU,
    participant: { unique_user_id: UID },
    state: 'CREDITED',
    close_reason: null,
    amount_paise: 10000,
    coins: 1000,
    created_at: '2026-12-01T10:00:00+05:30',
    resolved_at: '2026-12-01T10:01:00+05:30',
    exceptions: ['REFUNDED'],
    reversal: null,
    ...over,
  }
}

function topupDetail(over: Partial<TopUpDetail> = {}): { ok: true; topup: TopUpDetail } {
  return {
    ok: true,
    topup: {
      ...topupRow(),
      transaction_id: TX,
      payments: [
        {
          ref: PY,
          state: 'SUCCESS',
          terminal_reason: null,
          applied_outcome: 'APPLIED',
          amount_paise: 10000,
          receipt_outcomes: { APPLIED: 1, REFUNDED: 1 },
        },
      ],
      ...over,
    },
  }
}

const page = (rows: TopUpRow[]): Reply => ({
  json: { ok: true, count: rows.length, next: null, previous: null, results: rows },
})

const LIST_ALL = 'GET /api/admin/topups?page=1&page_size=25'

async function openTopupsTab(role: Role, routes: Record<string, Handler> = {}) {
  setCsrfCookie('tok')
  const fetch = installFetch({
    'GET /api/auth/me': meAs(role),
    [LIST_ALL]: page([topupRow()]),
    ...routes,
  })
  const user = userEvent.setup()
  renderApp('/coins')
  const tab = await screen.findByRole('tab', { name: 'Top-ups' })
  await user.click(tab)
  await screen.findByRole('heading', { name: 'Top-ups' })
  await waitFor(() => expect(screen.queryByText('Loading…')).not.toBeInTheDocument())
  return { ...fetch, user }
}

describe('role visibility and exceptions list', () => {
  it.each(['ADMIN', 'COIN_MANAGER'] as Role[])('%s sees the Top-ups tab and loads exceptions without PII', async (role) => {
    await openTopupsTab(role, {
      [LIST_ALL]: page([
        topupRow({
          exceptions: ['REVERSED', 'SHORTFALL'],
          reversal: { ref: RV, state: 'APPLIED', amount: 1000, recovered: 300, shortfall: 700 },
        }),
      ]),
    })
    expect(screen.getByText(UID)).toBeInTheDocument()
    expect(screen.getByText(/recovered 300, shortfall 700/)).toBeInTheDocument()
    expect(screen.getByText('REVERSED, SHORTFALL')).toBeInTheDocument()
  })

  it('filters by state chip, exception chip and Unique User ID', async () => {
    const { user, calls } = await openTopupsTab('COIN_MANAGER', {
      'GET /api/admin/topups?state=CREDITED&page=1&page_size=25': page([topupRow()]),
      'GET /api/admin/topups?state=CREDITED&exception=SHORTFALL&page=1&page_size=25': page([]),
      [`GET /api/admin/topups?state=CREDITED&exception=SHORTFALL&participant=${UID}&page=1&page_size=25`]: page([topupRow()]),
    })
    await user.click(screen.getByRole('button', { name: 'Credited' }))
    await user.click(screen.getByRole('button', { name: 'Shortfall' }))
    await user.type(screen.getByLabelText('Filter by Unique User ID'), UID.toLowerCase())
    await user.click(screen.getByRole('button', { name: 'Filter' }))
    await waitFor(() =>
      expect(
        calls.some(
          (c) =>
            c.path === `/api/admin/topups?state=CREDITED&exception=SHORTFALL&participant=${UID}&page=1&page_size=25`,
        ),
      ).toBe(true),
    )
  })
})

describe('detail drawer and top-up reversal dialog', () => {
  it('shows payments, receipt outcomes, Coin Manager waiting note, required fields and exact POST body', async () => {
    const { user, calls } = await openTopupsTab('COIN_MANAGER', {
      [`GET /api/admin/topups/${TU}`]: { json: topupDetail() },
      'POST /api/admin/coins/reversals': {
        status: 202,
        json: {
          ok: true,
          replayed: false,
          request: { id: RV, state: 'PENDING_APPROVAL', transaction_id: null, shortfall: null },
        },
      },
    })
    await user.click(screen.getByRole('button', { name: TU }))
    const drawer = await screen.findByRole('dialog', { name: `Top-up ${TU}` })
    expect(within(drawer).getByText(/APPLIED: 1, REFUNDED: 1/)).toBeInTheDocument()

    await user.click(within(drawer).getByRole('button', { name: 'Request reversal' }))
    const revDialog = await screen.findByRole('dialog', { name: `Reverse ${TU}` })
    expect(revDialog).toHaveTextContent("A Coin Manager's request waits for an Admin.")

    // Required field validation blocks empty submit
    await user.click(within(revDialog).getByRole('button', { name: 'Request reversal' }))
    expect(await within(revDialog).findByText('Select a gateway reason.')).toBeInTheDocument()
    expect(await within(revDialog).findByText('A reason is required.')).toBeInTheDocument()

    // Select gateway_reason + enter reason (evidence_payment pre-selected because single SUCCESS payment)
    await user.selectOptions(within(revDialog).getByLabelText('Gateway reason'), 'CHARGEBACK')
    await user.type(within(revDialog).getByLabelText('Reason'), 'Bank chargeback notice')
    await user.click(within(revDialog).getByRole('button', { name: 'Request reversal' }))

    await waitFor(() =>
      expect(calls.some((c) => c.method === 'POST' && c.path === '/api/admin/coins/reversals')).toBe(true),
    )
    const postCall = calls.find((c) => c.method === 'POST' && c.path === '/api/admin/coins/reversals')
    expect(postCall?.body).toEqual({
      transaction_id: TX,
      reason: 'Bank chargeback notice',
      gateway_reason: 'CHARGEBACK',
      evidence_payment: PY,
    })
    expect(postCall?.headers.get('Idempotency-Key')).toMatch(/^[A-Za-z0-9_-]{8,64}$/)
  })

  it('shows 409 errors.evidence_payment on the evidence field', async () => {
    const { user } = await openTopupsTab('ADMIN', {
      [`GET /api/admin/topups/${TU}`]: { json: topupDetail() },
      'POST /api/admin/coins/reversals': {
        status: 409,
        json: envelope('VALIDATION_FAILED', 'Invalid evidence.', {
          evidence_payment: 'That payment is not a successful payment of this top-up.',
        }),
      },
    })
    await user.click(screen.getByRole('button', { name: TU }))
    const drawer = await screen.findByRole('dialog', { name: `Top-up ${TU}` })
    await user.click(within(drawer).getByRole('button', { name: 'Request reversal' }))
    const revDialog = await screen.findByRole('dialog', { name: `Reverse ${TU}` })

    await user.selectOptions(within(revDialog).getByLabelText('Gateway reason'), 'DUPLICATE_CHARGE')
    await user.type(within(revDialog).getByLabelText('Reason'), 'Duplicate capture check')
    await user.click(within(revDialog).getByRole('button', { name: 'Reverse entry' }))

    expect(
      await within(revDialog).findByText('That payment is not a successful payment of this top-up.'),
    ).toBeInTheDocument()
  })

  it('shows gateway_reason and evidence_payment in the 4.4b Coin requests queue', async () => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': meAs('ADMIN'),
      'GET /api/admin/coins/adjustments?state=PENDING_APPROVAL&page=1&page_size=25': {
        json: { ok: true, count: 0, next: null, previous: null, results: [] },
      },
      'GET /api/admin/coins/reversals?state=PENDING_APPROVAL&page=1&page_size=25': {
        json: {
          ok: true,
          count: 1,
          next: null,
          previous: null,
          results: [
            {
              id: RV,
              kind: null,
              participant: { unique_user_id: UID, full_name: 'Fake Person', state: 'ACTIVE' },
              amount: 1000,
              direction: null,
              linked_transaction_id: null,
              target_transaction_id: TX,
              reason: 'Gateway reversal notice',
              state: 'PENDING_APPROVAL',
              approval_required: true,
              requested_by: { name: 'Fake Manager', role_at_request: 'COIN_MANAGER', still_permitted: true },
              created_at: '2026-12-01T10:00:00+05:30',
              decided_by: null,
              decided_at: null,
              decision_reason: '',
              transaction_id: null,
              shortfall: null,
              gateway_reason: 'CHARGEBACK',
              evidence_payment: PY,
            },
          ],
        },
      },
    })
    renderApp('/coins/requests')
    expect(await screen.findByText(`Reversal of ${TX} (Chargeback, ${PY})`)).toBeInTheDocument()
  })
})
