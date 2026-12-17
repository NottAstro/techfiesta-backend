import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { AccountSummary } from '../../api/accounts'
import { actionsFor } from '../../auth/accountActions'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler, Reply } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// ED-C4: restoring a taken-over participant account.

const LIST = 'GET /api/admin/accounts?page=1&page_size=25'
const POST = 'POST /api/admin/accounts/5/recover'
const BUTTON = 'Restore taken-over account: Asha Student'

function participant(over: Partial<AccountSummary> = {}): AccountSummary {
  return {
    id: 5,
    name: 'Asha Student',
    email: 'taken@example.invalid',
    phone: null,
    role: 'PARTICIPANT',
    participant_type: 'NMIMS',
    state: 'ACTIVE',
    security_state: 'NONE',
    unique_user_id: 'TF26-00000005',
    created_at: '2026-12-01T00:00:00+00:00',
    is_self: false,
    ...over,
  }
}

const list = (row: AccountSummary): Reply => ({ json: { ok: true, count: 1, next: null, previous: null, results: [row] } })

async function openDialog(row: AccountSummary, post: Handler) {
  setCsrfCookie('tok')
  const fetch = installFetch({
    'GET /api/auth/me': { json: { ok: true, account: fakeAccount({ role: 'ADMIN' }) } },
    [LIST]: list(row),
    [POST]: post,
  })
  const user = userEvent.setup()
  renderApp('/accounts')
  await user.click(await screen.findByRole('button', { name: BUTTON }))
  const dialog = await screen.findByRole('dialog', { name: 'Restore account: Asha Student' })
  return { ...fetch, user, dialog }
}

const posts = (calls: { method: string }[]) => calls.filter((c) => c.method === 'POST')

describe('restore a taken-over account', () => {
  it('is offered to an Admin on an active participant only', () => {
    expect(actionsFor('ADMIN', participant())).toContain('restore')
    expect(actionsFor('ADMIN', participant({ participant_type: 'EXTERNAL' }))).toContain('restore')
    for (const row of [
      participant({ state: 'SUSPENDED' }),
      participant({ state: 'PENDING_APPROVAL' }),
      participant({ role: 'VOLUNTEER', participant_type: 'STAFF' }),
      participant({ role: 'ADMIN', participant_type: 'STAFF' }),
      participant({ is_self: true }),
    ]) {
      expect(actionsFor('ADMIN', row)).not.toContain('restore')
    }
    expect(actionsFor('COIN_MANAGER', participant())).toEqual([])
  })

  it('needs the identity check confirmed, then posts the address, the document type and the reason', async () => {
    const restored = participant({ email: 'back@nmims.in', security_state: 'FORCE_PASSWORD_RESET' })
    const { calls, user, dialog } = await openDialog(participant(), { json: { ok: true, account: restored } })
    expect(within(dialog).getAllByText(/college ID card/).length).toBeGreaterThan(0)
    await user.type(within(dialog).getByLabelText('New email address'), ' back@nmims.in ')
    await user.type(within(dialog).getByLabelText('Reason'), 'Came to the desk')
    await user.click(within(dialog).getByRole('button', { name: 'Restore account' }))
    expect(within(dialog).getByRole('alert')).toHaveTextContent('Confirm that you checked')
    expect(posts(calls)).toHaveLength(0)
    await user.click(within(dialog).getByRole('checkbox'))
    await user.click(within(dialog).getByRole('button', { name: 'Restore account' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(posts(calls)).toHaveLength(1)
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({
      email: 'back@nmims.in',
      identity_document: 'NMIMS_ID_CARD',
      reason: 'Came to the desk',
    })
    expect(await screen.findByText('Account restored. A reset code has been emailed to the new address.')).toBeInTheDocument()
  })

  it('names a government photo ID for an external participant and shows the server field error inline', async () => {
    const taken = 'An account with this email already exists.'
    const { calls, user, dialog } = await openDialog(
      participant({ participant_type: 'EXTERNAL' }),
      { status: 400, json: envelope('VALIDATION_FAILED', taken, { email: taken }) },
    )
    expect(within(dialog).getAllByText(/government photo ID/).length).toBeGreaterThan(0)
    await user.type(within(dialog).getByLabelText('New email address'), 'used@example.invalid')
    await user.type(within(dialog).getByLabelText('Reason'), 'Desk')
    await user.click(within(dialog).getByRole('checkbox'))
    await user.click(within(dialog).getByRole('button', { name: 'Restore account' }))
    await waitFor(() => expect(within(dialog).getByLabelText('New email address')).toHaveAccessibleDescription(taken))
    expect((calls.find((c) => c.method === 'POST')?.body as { identity_document: string }).identity_document).toBe(
      'GOVERNMENT_PHOTO_ID',
    )
  })
})
