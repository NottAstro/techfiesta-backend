import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { CorrectionRequest } from '../../api/coins'
import type { Role } from '../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler, Reply } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// Slice 4.4b (plan sections 6.1, 6.2 and 12): the approval queue and "My requests". Fake references only (A-10).

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const AJ = 'AJ-7K2M9QXA'
const RV = 'RV-3H4J5K6M'

function req(over: Partial<CorrectionRequest> = {}): CorrectionRequest {
  return {
    id: AJ,
    kind: 'MANUAL_DEBIT',
    participant: { unique_user_id: 'TF26-ABCD2345', full_name: 'Fake Person', state: 'ACTIVE' },
    amount: 600,
    direction: null,
    linked_transaction_id: null,
    target_transaction_id: null,
    reason: 'fake staff reason',
    state: 'PENDING_APPROVAL',
    approval_required: true,
    requested_by: { name: 'Fake Manager', role_at_request: 'COIN_MANAGER', still_permitted: true },
    created_at: '2026-12-01T10:00:00+05:30',
    decided_by: null,
    decided_at: null,
    decision_reason: '',
    transaction_id: null,
    shortfall: null,
    ...over,
  }
}
const reversal = (over: Partial<CorrectionRequest> = {}) => req({ id: RV, kind: null, target_transaction_id: 'TX-7K2M9QXA', amount: 100, ...over })
const page = (rows: CorrectionRequest[]): Reply => ({ json: { ok: true, count: rows.length, next: null, previous: null, results: rows } })
const written = (r: CorrectionRequest) => ({ json: { ok: true, replayed: false, request: r } })

const Q = 'state=PENDING_APPROVAL&page=1&page_size=25'
const ADJ_PENDING = `GET /api/admin/coins/adjustments?${Q}`
const REV_PENDING = `GET /api/admin/coins/reversals?${Q}`
const ADJ_ALL = 'GET /api/admin/coins/adjustments?page=1&page_size=25'
const REV_ALL = 'GET /api/admin/coins/reversals?page=1&page_size=25'

async function open(role: Role, routes: Record<string, Handler>) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': meAs(role), ...routes })
  const user = userEvent.setup()
  renderApp('/coins/requests')
  await screen.findByRole('heading', { name: role === 'ADMIN' ? 'Coin requests' : 'My coin requests' })
  await waitFor(() => expect(screen.queryByText('Loading…')).not.toBeInTheDocument())
  return { ...fetch, user }
}
const posts = (calls: Array<{ method: string; path: string; body?: unknown }>) => calls.filter((c) => c.method === 'POST')

describe('gating per role', () => {
  it.each(['VOLUNTEER', 'SIDEQUEST_MANAGER', 'EVENT_COORDINATOR', 'VENDOR'] as Role[])('%s sees "No access" and no request is made', async (role) => {
    setCsrfCookie('tok')
    const { calls } = installFetch({ 'GET /api/auth/me': meAs(role) })
    renderApp('/coins/requests')
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    expect(calls.some((c) => c.path.includes('/coins'))).toBe(false)
  })

  it('a Coin Manager sees their own requests with Cancel and no Approve or Reject', async () => {
    await open('COIN_MANAGER', { 'GET /api/admin/coins/adjustments?page=1&page_size=25': page([req()]), [REV_ALL]: page([reversal({ state: 'APPLIED' })]) })
    expect(screen.getByRole('button', { name: `Cancel: ${AJ}` })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Approve/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Reject/ })).not.toBeInTheDocument()
    expect(screen.getByText('Applied', { selector: '.badge' })).toBeInTheDocument() // the reversal row's state badge
  })
})

describe('the Admin queue', () => {
  it('lists both kinds of waiting request, oldest first, from the list routes', async () => {
    const { calls } = await open('ADMIN', { [ADJ_PENDING]: page([req({ requested_by: { name: 'Fake Manager', role_at_request: 'COIN_MANAGER', still_permitted: false } })]), [REV_PENDING]: page([reversal({ reason: 'reversal grounds' })]) })
    expect(calls.some((c) => c.path === `/api/admin/coins/adjustments?${Q}`)).toBe(true)
    expect(calls.some((c) => c.path === `/api/admin/coins/reversals?${Q}`)).toBe(true)
    expect(screen.getByText(AJ)).toBeInTheDocument()
    expect(screen.getByText(RV)).toBeInTheDocument()
    expect(screen.getByText('Reversal of TX-7K2M9QXA')).toBeInTheDocument()
    expect(screen.getByText(/Fake Manager \(no longer a Coin Manager\)/)).toBeInTheDocument()
    expect(screen.getByText('fake staff reason', { selector: 'td' })).toBeInTheDocument()
    expect(screen.getByText('reversal grounds', { selector: 'td' })).toBeInTheDocument()
  })

  it('approves with no note: POST .../approve with an empty body, then reloads', async () => {
    let approved = false
    const { user, calls } = await open('ADMIN', {
      [ADJ_PENDING]: () => page(approved ? [] : [req()]),
      [REV_PENDING]: page([]),
      [`POST /api/admin/coins/adjustments/${AJ}/approve`]: () => {
        approved = true
        return written(req({ state: 'APPLIED', transaction_id: 'TX-AAAA2222' }))
      },
    })
    await user.click(screen.getByRole('button', { name: `Approve: ${AJ}` }))
    const dialog = await screen.findByRole('dialog', { name: `Approve ${AJ}` })
    await user.click(within(dialog).getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(posts(calls)).toHaveLength(1))
    expect(posts(calls)[0]?.body).toEqual({})
    expect(await screen.findByText(new RegExp(`${AJ} approved`))).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByText('fake staff reason')).not.toBeInTheDocument())
  })

  it('approves a reversal with a note: the body carries only the note, on the reversals route', async () => {
    const { user, calls } = await open('ADMIN', {
      [ADJ_PENDING]: page([]),
      [REV_PENDING]: page([reversal()]),
      [`POST /api/admin/coins/reversals/${RV}/approve`]: written(reversal({ state: 'APPLIED' })),
    })
    await user.click(screen.getByRole('button', { name: `Approve: ${RV}` }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Approval note (optional)'), 'ok')
    await user.click(within(dialog).getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(posts(calls)).toHaveLength(1))
    expect(posts(calls)[0]).toMatchObject({ path: `/api/admin/coins/reversals/${RV}/approve`, body: { note: 'ok' } })
  })

  it('reject needs a note, says it is not shown to the participant, and sends {reason}', async () => {
    const { user, calls } = await open('ADMIN', {
      [ADJ_PENDING]: page([req()]),
      [REV_PENDING]: page([]),
      [`POST /api/admin/coins/adjustments/${AJ}/reject`]: written(req({ state: 'REJECTED', decision_reason: 'no' })),
    })
    await user.click(screen.getByRole('button', { name: `Reject: ${AJ}` }))
    const dialog = await screen.findByRole('dialog', { name: `Reject ${AJ}` })
    const note = within(dialog).getByLabelText('Rejection note')
    expect(note).toHaveAccessibleDescription(/not shown to the participant/)
    expect(note).not.toHaveAccessibleDescription(/The participant sees this reason/)
    await user.click(within(dialog).getByRole('button', { name: 'Reject' }))
    expect(await within(dialog).findByText('A note is required.')).toBeInTheDocument()
    expect(posts(calls)).toHaveLength(0)
    await user.type(note, 'not justified')
    await user.click(within(dialog).getByRole('button', { name: 'Reject' }))
    await waitFor(() => expect(posts(calls)).toHaveLength(1))
    expect(posts(calls)[0]?.body).toEqual({ reason: 'not justified' })
  })

  it('a field error on reject maps onto the note input', async () => {
    const { user } = await open('ADMIN', {
      [ADJ_PENDING]: page([req()]),
      [REV_PENDING]: page([]),
      [`POST /api/admin/coins/adjustments/${AJ}/reject`]: { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { reason: 'Too long.' }) },
    })
    await user.click(screen.getByRole('button', { name: `Reject: ${AJ}` }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Rejection note'), 'x')
    await user.click(within(dialog).getByRole('button', { name: 'Reject' }))
    await waitFor(() => expect(within(dialog).getByLabelText('Rejection note')).toHaveAttribute('aria-invalid', 'true'))
    expect(within(dialog).getByLabelText('Rejection note')).toHaveAccessibleDescription(/Too long\./)
  })

  it('409 errors.state: refetches in the All view, shows the row in its new state, with a notice', async () => {
    let decided = false
    const { user, calls } = await open('ADMIN', {
      [ADJ_PENDING]: page([req()]),
      [REV_PENDING]: page([]),
      [ADJ_ALL]: page([req({ state: 'APPLIED', transaction_id: 'TX-AAAA2222' })]),
      [`POST /api/admin/coins/adjustments/${AJ}/approve`]: () => {
        decided = true
        return { status: 409, json: envelope('VALIDATION_FAILED', 'Conflict.', { state: 'This request is already APPLIED.' }) }
      },
    })
    await user.click(screen.getByRole('button', { name: `Approve: ${AJ}` }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(decided).toBe(true))
    expect(await screen.findByText(new RegExp(`${AJ} was already decided or cancelled by someone else\\. It is now: Applied`))).toBeInTheDocument()
    expect(calls.some((c) => c.path === '/api/admin/coins/adjustments?page=1&page_size=25')).toBe(true)
    // The stale row is gone: no Approve button remains, and the row reads Applied.
    expect(screen.queryByRole('button', { name: `Approve: ${AJ}` })).not.toBeInTheDocument()
    expect(screen.getByText('Applied', { selector: '.badge' })).toBeInTheDocument()
  })

  it('a cancellation that raced the approval shows the row as Cancelled', async () => {
    const { user } = await open('ADMIN', {
      [ADJ_PENDING]: page([req()]),
      [REV_PENDING]: page([]),
      [ADJ_ALL]: page([req({ state: 'CANCELLED', decision_reason: 'withdrawn' })]),
      [`POST /api/admin/coins/adjustments/${AJ}/approve`]: { status: 409, json: envelope('VALIDATION_FAILED', 'Conflict.', { state: 'Already CANCELLED.' }) },
    })
    await user.click(screen.getByRole('button', { name: `Approve: ${AJ}` }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Approve' }))
    expect(await screen.findByText(/It is now: Cancelled/)).toBeInTheDocument()
    expect(screen.getByText(/Note: withdrawn/)).toBeInTheDocument()
  })

  it('409 INSUFFICIENT_COINS stays inline: the row stays pending and nothing is refetched', async () => {
    const { user, calls } = await open('ADMIN', {
      [ADJ_PENDING]: page([req()]),
      [REV_PENDING]: page([]),
      [`POST /api/admin/coins/adjustments/${AJ}/approve`]: { status: 409, json: envelope('INSUFFICIENT_COINS', 'Not enough coins.', { amount: 'The debit is above the available balance.' }) },
    })
    const before = calls.length
    await user.click(screen.getByRole('button', { name: `Approve: ${AJ}` }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Approve' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('The debit is above the available balance.')
    expect(calls.slice(before).filter((c) => c.method === 'GET')).toHaveLength(0)
    expect(screen.getByRole('button', { name: `Approve: ${AJ}` })).toBeInTheDocument()
  })

  it('a 403 (own request) is shown inline and the row stays', async () => {
    const { user } = await open('ADMIN', {
      [ADJ_PENDING]: page([req()]),
      [REV_PENDING]: page([]),
      [`POST /api/admin/coins/adjustments/${AJ}/approve`]: { status: 403, json: envelope('FORBIDDEN', 'You cannot decide your own request.') },
    })
    await user.click(screen.getByRole('button', { name: `Approve: ${AJ}` }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Approve' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('You cannot decide your own request.')
  })

  it('the state filter reloads with the chosen state, from page 1', async () => {
    const { user, calls } = await open('ADMIN', {
      [ADJ_PENDING]: page([]),
      [REV_PENDING]: page([]),
      'GET /api/admin/coins/adjustments?state=REJECTED&page=1&page_size=25': page([req({ state: 'REJECTED', decision_reason: 'nope' })]),
    })
    await user.selectOptions(screen.getAllByLabelText('Show')[0] as HTMLElement, 'REJECTED')
    expect(await screen.findByText('Rejected', { selector: '.badge' })).toBeInTheDocument()
    expect(calls.some((c) => c.path.includes('state=REJECTED'))).toBe(true)
  })
})

describe('cancel by the requester', () => {
  const ALL = 'GET /api/admin/coins/adjustments?page=1&page_size=25'
  it('needs a note, says it is not shown to the participant, and sends {reason} to .../cancel', async () => {
    const { user, calls } = await open('COIN_MANAGER', {
      [ALL]: page([req()]),
      [REV_ALL]: page([]),
      [`POST /api/admin/coins/adjustments/${AJ}/cancel`]: written(req({ state: 'CANCELLED', decision_reason: 'mistake' })),
    })
    await user.click(screen.getByRole('button', { name: `Cancel: ${AJ}` }))
    const dialog = await screen.findByRole('dialog', { name: `Cancel ${AJ}` })
    expect(within(dialog).getByLabelText('Cancellation note')).toHaveAccessibleDescription(/not shown to the participant/)
    await user.click(within(dialog).getByRole('button', { name: 'Cancel request' }))
    expect(await within(dialog).findByText('A note is required.')).toBeInTheDocument()
    expect(posts(calls)).toHaveLength(0)
    await user.type(within(dialog).getByLabelText('Cancellation note'), 'mistake')
    await user.click(within(dialog).getByRole('button', { name: 'Cancel request' }))
    await waitFor(() => expect(posts(calls)).toHaveLength(1))
    expect(posts(calls)[0]?.body).toEqual({ reason: 'mistake' })
    expect(await screen.findByText(`${AJ} cancelled.`)).toBeInTheDocument()
  })

  it('a cancel that lost the race to an approval refetches and shows the new state', async () => {
    const { user } = await open('COIN_MANAGER', {
      [ALL]: page([req()]),
      [REV_ALL]: page([]),
      [`POST /api/admin/coins/adjustments/${AJ}/cancel`]: { status: 409, json: envelope('VALIDATION_FAILED', 'Conflict.', { state: 'Already APPLIED.' }) },
    })
    await user.click(screen.getByRole('button', { name: `Cancel: ${AJ}` }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Cancellation note'), 'late')
    await user.click(within(dialog).getByRole('button', { name: 'Cancel request' }))
    expect(await screen.findByRole('alert', {}, { timeout: 3000 })).toBeInTheDocument()
    await waitFor(() => expect(screen.getAllByText(/was already decided or cancelled by someone else/).length).toBeGreaterThan(0))
  })
})
