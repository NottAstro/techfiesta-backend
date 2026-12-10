import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Role } from '../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'
import type { RequestWrite } from '../../api/coins'
import { resultText } from './AdjustForm'

// Slice 4.4b (plan sections 6 and 12): the Coins screen. Fake references only (A-10).

const UID = 'TF26-ABCD2345'
const TX = 'TX-7K2M9QXA'
const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })

const participant = {
  ok: true,
  participant: { unique_user_id: UID, full_name: 'Fake Person', state: 'ACTIVE' },
  balance: { confirmed_balance: 500, active_holds: 100, available_balance: 400 },
  holds: [],
  open_requests: { adjustments: ['AJ-7K2M9QXA'], reversals: [] },
}
const written = (state: string, over: Record<string, unknown> = {}) => ({
  ok: true,
  replayed: false,
  request: { id: 'AJ-7K2M9QXA', state, transaction_id: state === 'APPLIED' ? TX : null, ...over },
})
// The entry's fields sit at the top level of the envelope, as the backend answers (staff_views.EntryView).
const entry = (over: Record<string, unknown> = {}) => ({
  ok: true,
  transaction_id: TX,
  type: 'MANUAL_DEBIT',
  amount: 100,
  created_at: '2026-12-01T10:00:00+05:30',
  participant: participant.participant,
  reversible: true,
  not_reversible_because: null,
  reversal_request: null,
  preview: { amount: 100, would_recover: 30, shortfall: 70 },
  ...over,
})

const LOOKUP = `GET /api/admin/coins/participants/${UID}`
const ADJUST = 'POST /api/admin/coins/adjust'

async function open(role: Role = 'COIN_MANAGER', routes: Record<string, Handler> = {}, lookedUp = true) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': meAs(role), [LOOKUP]: { json: participant }, ...routes })
  const user = userEvent.setup()
  renderApp('/coins')
  await screen.findByRole('heading', { name: 'Coins' })
  if (lookedUp) {
    await user.type(screen.getByLabelText('Unique User ID'), UID.toLowerCase())
    await user.click(screen.getByRole('button', { name: 'Look up' }))
    await screen.findByText(/Fake Person \(TF26-ABCD2345\), account ACTIVE/)
  }
  return { ...fetch, user }
}
const post = (calls: Array<{ method: string; path: string; body?: unknown; headers: Headers }>, path = '/api/admin/coins/adjust') => calls.filter((c) => c.method === 'POST' && c.path === path)

async function fill(user: ReturnType<typeof userEvent.setup>, amount: string, reason = 'fake reason') {
  await user.clear(screen.getByLabelText('Amount (coins)'))
  if (amount) await user.type(screen.getByLabelText('Amount (coins)'), amount)
  await user.clear(screen.getByLabelText('Reason'))
  if (reason) await user.type(screen.getByLabelText('Reason'), reason)
  await user.click(screen.getByRole('button', { name: 'Review correction' }))
}
const confirm = async (user: ReturnType<typeof userEvent.setup>) => {
  const dialog = await screen.findByRole('dialog', { name: 'Confirm correction' })
  await user.click(within(dialog).getByRole('button', { name: 'Confirm' }))
}

describe('gating per role', () => {
  it.each(['ADMIN', 'COIN_MANAGER'] as Role[])('%s sees the Coins screen with the lookup', async (role) => {
    await open(role, {}, false)
    expect(screen.getByLabelText('Unique User ID')).toBeInTheDocument()
    expect(within(screen.getByRole('main')).getByRole('link', { name: /coin requests/i })).toBeInTheDocument()
  })

  it.each(['VOLUNTEER', 'SIDEQUEST_MANAGER', 'EVENT_COORDINATOR', 'VENDOR'] as Role[])('%s sees "No access" and makes no coin request', async (role) => {
    setCsrfCookie('tok')
    const { calls } = installFetch({ 'GET /api/auth/me': meAs(role) })
    renderApp('/coins')
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    expect(calls.some((c) => c.path.includes('/coins'))).toBe(false)
  })
})

describe('participant lookup', () => {
  it('upper-cases the Unique User ID, shows the three balances and public references only', async () => {
    const { calls } = await open()
    expect(calls.some((c) => c.path === `/api/admin/coins/participants/${UID}`)).toBe(true)
    expect(screen.getByText('Confirmed balance: 500')).toBeInTheDocument()
    expect(screen.getByText('Held: 100')).toBeInTheDocument()
    expect(screen.getByText('Available: 400')).toBeInTheDocument()
    expect(screen.getByText('Open requests: AJ-7K2M9QXA')).toBeInTheDocument()
  })

  it('refuses a malformed id without a request, and shows a 404 as a message', async () => {
    const { user, calls } = await open('ADMIN', {}, false)
    await user.type(screen.getByLabelText('Unique User ID'), 'nope')
    await user.click(screen.getByRole('button', { name: 'Look up' }))
    expect(await screen.findByText('Enter a Unique User ID like TF26-ABCD2345.')).toBeInTheDocument()
    expect(calls.some((c) => c.path.includes('participants'))).toBe(false)
  })

  it('maps a 404 to a plain message', async () => {
    setCsrfCookie('tok')
    installFetch({ 'GET /api/auth/me': meAs('ADMIN'), [LOOKUP]: { status: 404, json: envelope('NOT_FOUND', 'Not found.') } })
    const user = userEvent.setup()
    renderApp('/coins')
    await user.type(await screen.findByLabelText('Unique User ID'), UID)
    await user.click(screen.getByRole('button', { name: 'Look up' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('No participant has this Unique User ID.')
  })
})

describe('the adjustment form', () => {
  it('says the participant sees the reason (SD-116)', async () => {
    await open()
    expect(screen.getByLabelText('Reason')).toHaveAccessibleDescription(/The participant sees this reason/)
  })

  it('posts the exact body and an Idempotency-Key, and reports an applied entry (201)', async () => {
    const { user, calls } = await open('ADMIN', { [ADJUST]: { status: 201, json: written('APPLIED') } })
    await user.selectOptions(screen.getByLabelText('Type'), 'MANUAL_DEBIT')
    await fill(user, '600', '  fake reason  ')
    const dialog = await screen.findByRole('dialog', { name: 'Confirm correction' })
    expect(dialog).toHaveTextContent('Debit 600 coins from Fake Person (TF26-ABCD2345).')
    expect(post(calls)).toHaveLength(0) // nothing is sent before the confirmation
    await confirm(user)
    await waitFor(() => expect(post(calls)).toHaveLength(1))
    const call = post(calls)[0]
    expect(call?.body).toEqual({ unique_user_id: UID, kind: 'MANUAL_DEBIT', amount: 600, reason: 'fake reason' })
    expect(call?.headers.get('Idempotency-Key')).toMatch(/^[A-Za-z0-9_-]{8,64}$/)
    expect(call?.headers.get('X-CSRFToken')).toBe('tok')
    expect(await screen.findByText(`Applied: ${TX}.`)).toBeInTheDocument()
  })

  it('a request that will wait for approval (202) says so: no coins have moved', async () => {
    const { user } = await open('COIN_MANAGER', { [ADJUST]: { status: 202, json: written('PENDING_APPROVAL') } })
    await fill(user, '150')
    await confirm(user)
    expect(await screen.findByText(/Sent for Admin approval: AJ-7K2M9QXA\. This request waits for an Admin; no coins have moved\./)).toBeInTheDocument()
  })

  it('a linked correction sends direction and the upper-cased linked transaction id', async () => {
    const { user, calls } = await open('ADMIN', { [ADJUST]: { status: 201, json: written('APPLIED') } })
    await user.selectOptions(screen.getByLabelText('Type'), 'ADJUSTMENT')
    await user.selectOptions(screen.getByLabelText('Direction'), 'DEBIT')
    await user.type(screen.getByLabelText('Linked transaction id'), 'tx-7k2m9qxa')
    await fill(user, '5')
    await confirm(user)
    await waitFor(() => expect(post(calls)).toHaveLength(1))
    expect(post(calls)[0]?.body).toEqual({ unique_user_id: UID, kind: 'ADJUSTMENT', amount: 5, reason: 'fake reason', direction: 'DEBIT', linked_transaction_id: TX })
  })

  it('refuses an empty reason, a bad amount and a bad link locally, without a request', async () => {
    const { user, calls } = await open()
    await user.selectOptions(screen.getByLabelText('Type'), 'ADJUSTMENT')
    await fill(user, '0', '')
    expect(await screen.findByText('A reason is required.')).toBeInTheDocument()
    expect(screen.getByText(/Enter a whole number of coins/)).toBeInTheDocument()
    expect(screen.getByText(/Enter the transaction id of the entry/)).toBeInTheDocument()
    expect(screen.getByLabelText('Amount (coins)')).toHaveAttribute('aria-invalid', 'true')
    expect(post(calls)).toHaveLength(0)
    expect(screen.queryByRole('dialog', { name: 'Confirm correction' })).not.toBeInTheDocument()
  })

  it('maps server field errors onto their inputs and keeps the form', async () => {
    const { user } = await open('ADMIN', {
      [ADJUST]: { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { reason: 'Contains a control character.', amount: 'Too large.' }) },
    })
    await fill(user, '7')
    await confirm(user)
    await waitFor(() => expect(screen.getByLabelText('Reason')).toHaveAttribute('aria-invalid', 'true'))
    expect(screen.getByLabelText('Reason')).toHaveAccessibleDescription(/Contains a control character\./)
    expect(screen.getByLabelText('Amount (coins)')).toHaveAccessibleDescription(/Too large\./)
    expect(screen.getByLabelText('Reason')).toHaveValue('fake reason')
  })

  it('a 409 INSUFFICIENT_COINS (errors.amount) shows on the amount input', async () => {
    const { user } = await open('ADMIN', { [ADJUST]: { status: 409, json: envelope('INSUFFICIENT_COINS', 'Not enough coins.', { amount: 'The debit is above the available balance.' }) } })
    await user.selectOptions(screen.getByLabelText('Type'), 'MANUAL_DEBIT')
    await fill(user, '9000')
    await confirm(user)
    await waitFor(() => expect(screen.getByLabelText('Amount (coins)')).toHaveAccessibleDescription(/above the available balance/))
  })

  it('reuses the key for a retry of the same body and takes a new key after an edit', async () => {
    let n = 0
    const { user, calls } = await open('ADMIN', {
      [ADJUST]: () => {
        n += 1
        return n === 1 ? { status: 503, json: envelope('SERVER_ERROR', 'Try again.') } : { status: 201, json: written('APPLIED') }
      },
    })
    await fill(user, '10')
    await confirm(user)
    await waitFor(() => expect(post(calls)).toHaveLength(1))
    await user.click(await screen.findByRole('button', { name: 'Review correction' }))
    await confirm(user)
    await waitFor(() => expect(post(calls)).toHaveLength(2))
    const [first, second] = post(calls)
    expect(second?.headers.get('Idempotency-Key')).toBe(first?.headers.get('Idempotency-Key'))
    // After success the form resets; a new body is a new key.
    await fill(user, '10')
    await confirm(user)
    await waitFor(() => expect(post(calls)).toHaveLength(3))
    expect(post(calls)[2]?.headers.get('Idempotency-Key')).not.toBe(first?.headers.get('Idempotency-Key'))
  })

  it('a changed amount gets a new key', async () => {
    let n = 0
    const { user, calls } = await open('ADMIN', {
      [ADJUST]: () => {
        n += 1
        return n === 1 ? { status: 503, json: envelope('SERVER_ERROR', 'Try again.') } : { status: 201, json: written('APPLIED') }
      },
    })
    await fill(user, '10')
    await confirm(user)
    await waitFor(() => expect(post(calls)).toHaveLength(1))
    await fill(user, '11')
    await confirm(user)
    await waitFor(() => expect(post(calls)).toHaveLength(2))
    expect(post(calls)[1]?.headers.get('Idempotency-Key')).not.toBe(post(calls)[0]?.headers.get('Idempotency-Key'))
  })

  it('a replay reports the request as it is now: never "Applied" for a rejected or cancelled request', () => {
    // Review nit (4.4b): a replay returns the current row, which may since have been rejected or cancelled.
    const text = (state: string) => resultText({ ...written(state), replayed: true } as unknown as RequestWrite)
    expect(text('REJECTED')).toBe('AJ-7K2M9QXA was rejected by an Admin; no coins moved. This was already submitted; nothing was repeated.')
    expect(text('CANCELLED')).toBe('AJ-7K2M9QXA was cancelled; no coins moved. This was already submitted; nothing was repeated.')
    expect(text('APPLIED')).toBe(`Applied: ${TX}. This was already submitted; nothing was repeated.`)
    expect(text('PENDING_APPROVAL')).toMatch(/^Sent for Admin approval: AJ-7K2M9QXA\./)
  })
})

describe('reversal by transaction id', () => {
  const ENTRY = `GET /api/admin/coins/entries/${TX}`
  const REVERSE = 'POST /api/admin/coins/reversals'
  const lookup = async (user: ReturnType<typeof userEvent.setup>) => {
    await user.type(screen.getByLabelText('Transaction id'), TX.toLowerCase())
    await user.click(screen.getByRole('button', { name: 'Look up entry' }))
    return screen.findByRole('dialog', { name: `Reverse ${TX}` })
  }

  it('a Coin Manager sees the preview and "Waits for Admin approval", and posts the exact body', async () => {
    const { user, calls } = await open('COIN_MANAGER', { [ENTRY]: { json: entry() }, [REVERSE]: { status: 202, json: written('PENDING_APPROVAL', { id: 'RV-7K2M9QXA' }) } }, false)
    const dialog = await lookup(user)
    expect(dialog).toHaveTextContent('recovers 30 of 100 coins; the shortfall is 70')
    expect(dialog).toHaveTextContent('Waits for Admin approval')
    expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/The participant sees this reason/)
    await user.type(within(dialog).getByLabelText('Reason'), 'fake reason')
    await user.click(within(dialog).getByRole('button', { name: 'Request reversal' }))
    await waitFor(() => expect(post(calls, '/api/admin/coins/reversals')).toHaveLength(1))
    const call = post(calls, '/api/admin/coins/reversals')[0]
    expect(call?.body).toEqual({ transaction_id: TX, reason: 'fake reason' })
    expect(call?.headers.get('Idempotency-Key')).toMatch(/^[A-Za-z0-9_-]{8,64}$/)
    expect(await screen.findByText(/Sent for Admin approval: RV-7K2M9QXA/)).toBeInTheDocument()
  })

  it('an Admin reverses at once and is not told it waits', async () => {
    const { user } = await open('ADMIN', { [ENTRY]: { json: entry() }, [REVERSE]: { status: 201, json: written('APPLIED') } }, false)
    const dialog = await lookup(user)
    expect(dialog).not.toHaveTextContent('Waits for Admin approval')
    await user.type(within(dialog).getByLabelText('Reason'), 'fake reason')
    await user.click(within(dialog).getByRole('button', { name: 'Reverse entry' }))
    expect(await screen.findByText(`Applied: ${TX}.`)).toBeInTheDocument()
  })

  it('says why an entry cannot be reversed and offers no form', async () => {
    const { user } = await open('ADMIN', { [ENTRY]: { json: entry({ reversible: false, not_reversible_because: 'ALREADY_REVERSED', preview: null }) } }, false)
    const dialog = await lookup(user)
    expect(dialog).toHaveTextContent('This entry has already been reversed.')
    expect(within(dialog).queryByLabelText('Reason')).not.toBeInTheDocument()
  })

  it('requires a reason before any request', async () => {
    const { user, calls } = await open('ADMIN', { [ENTRY]: { json: entry() } }, false)
    const dialog = await lookup(user)
    await user.click(within(dialog).getByRole('button', { name: 'Reverse entry' }))
    expect(await within(dialog).findByText('A reason is required.')).toBeInTheDocument()
    expect(post(calls, '/api/admin/coins/reversals')).toHaveLength(0)
  })

  it('refuses a malformed transaction id locally', async () => {
    const { user } = await open('ADMIN', {}, false)
    await user.type(screen.getByLabelText('Transaction id'), '12')
    await user.click(screen.getByRole('button', { name: 'Look up entry' }))
    expect(await screen.findByText('Enter a transaction id like TX-ABCD2345.')).toBeInTheDocument()
  })
})
