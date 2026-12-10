import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { AccountSummary } from '../../api/accounts'
import { installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Reply } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// AUD-05 / AUD-22: an account-action dialog cannot be dismissed while its request is in flight, and a shown
// temporary password (FR-RBAC-14h, one-time) is not discarded by Esc or a backdrop click, only by Close.

const FAKE_TEMP = 'fake-temp-pw-9Zk'
const LIST = 'GET /api/admin/accounts?page=1&page_size=25'

const staff = (over: Partial<AccountSummary> = {}): AccountSummary => ({
  id: 3,
  name: 'Temp Target',
  email: 'temp@example.invalid',
  phone: null,
  role: 'VOLUNTEER',
  participant_type: 'STAFF',
  state: 'ACTIVE',
  security_state: 'NONE',
  unique_user_id: null,
  created_at: '2026-12-01T00:00:00+00:00',
  is_self: false,
  ...over,
})
const page = (rows: AccountSummary[]): Reply => ({ json: { ok: true, count: rows.length, next: null, previous: null, results: rows } })

function hold() {
  let release: () => void = () => undefined
  const delay = new Promise<void>((resolve) => {
    release = resolve
  })
  return { delay, release }
}

const esc = (dialog: HTMLElement) => fireEvent(dialog, new Event('cancel', { cancelable: true }))
function backdrop(dialog: HTMLElement) {
  dialog.getBoundingClientRect = () => ({ left: 100, right: 300, top: 100, bottom: 300, width: 200, height: 200, x: 100, y: 100, toJSON: () => ({}) })
  fireEvent.click(dialog, { clientX: 5, clientY: 5 })
}

async function openDialog(routes: Record<string, Reply>, buttonName: string, title: string) {
  setCsrfCookie('tok')
  installFetch({ 'GET /api/auth/me': { json: { ok: true, account: fakeAccount({ role: 'ADMIN' }) } }, [LIST]: page([staff()]), ...routes })
  const user = userEvent.setup()
  renderApp('/accounts')
  await user.click(await screen.findByRole('button', { name: buttonName }))
  const dialog = await screen.findByRole('dialog', { name: title })
  return { user, dialog }
}

describe('in-flight credential issue (AUD-05)', () => {
  it('Esc, backdrop and Cancel do not close the dialog; the password appears when the request resolves', async () => {
    const gate = hold()
    const { user, dialog } = await openDialog(
      { 'POST /api/admin/accounts/3/credential-setup': { delay: gate.delay, json: { ok: true, mechanism: 'TEMPORARY_PASSWORD', expires_at: '2026-12-10T10:00:00+00:00', temporary_password: FAKE_TEMP } } },
      'Credential setup: Temp Target',
      'Credential setup: Temp Target',
    )
    await user.click(within(dialog).getByLabelText('Issue a temporary password'))
    await user.click(within(dialog).getByRole('button', { name: 'Issue' }))
    const cancel = within(dialog).getByRole('button', { name: 'Cancel' })
    await waitFor(() => expect(cancel).toBeDisabled())
    esc(dialog)
    backdrop(dialog)
    await user.click(cancel)
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Issue' })).toBeInTheDocument()
    await act(async () => gate.release())
    expect(await within(dialog).findByText(FAKE_TEMP)).toBeInTheDocument()
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })
})

describe('shown temporary password (AUD-22)', () => {
  it('Esc and backdrop do nothing (Esc is announced); only Close discards it', async () => {
    const { user, dialog } = await openDialog(
      { 'POST /api/admin/accounts/3/credential-setup': { json: { ok: true, mechanism: 'TEMPORARY_PASSWORD', expires_at: null, temporary_password: FAKE_TEMP } } },
      'Credential setup: Temp Target',
      'Credential setup: Temp Target',
    )
    await user.click(within(dialog).getByLabelText('Issue a temporary password'))
    await user.click(within(dialog).getByRole('button', { name: 'Issue' }))
    await within(dialog).findByText(FAKE_TEMP)
    esc(dialog)
    backdrop(dialog)
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(within(dialog).getByText(FAKE_TEMP)).toBeInTheDocument()
    expect(within(dialog).getAllByRole('status').some((r) => r.textContent === 'Use Close when you have recorded the password.')).toBe(true)
    const close = within(dialog).getByRole('button', { name: 'Close' })
    close.focus()
    expect(close).toHaveFocus()
    await user.keyboard('{Enter}')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(document.body.textContent).not.toContain(FAKE_TEMP)
  })
})

describe('other account dialogs hold while in flight (AUD-05)', () => {
  it('suspend', async () => {
    const gate = hold()
    const { user, dialog } = await openDialog(
      { 'POST /api/admin/accounts/3/suspend': { delay: gate.delay, json: { ok: true, account: staff({ state: 'SUSPENDED' }) } } },
      'Suspend: Temp Target',
      'Suspend Temp Target',
    )
    await user.type(within(dialog).getByLabelText('Reason'), 'fake reason')
    await user.click(within(dialog).getByRole('button', { name: 'Suspend' }))
    const cancel = within(dialog).getByRole('button', { name: 'Cancel' })
    await waitFor(() => expect(cancel).toBeDisabled())
    esc(dialog)
    backdrop(dialog)
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    await act(async () => gate.release())
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('role change', async () => {
    const gate = hold()
    const { user, dialog } = await openDialog(
      { 'POST /api/admin/accounts/3/role': { delay: gate.delay, json: { ok: true, account: staff({ role: 'EVENT_COORDINATOR' }) } } },
      'Change role: Temp Target',
      'Change role: Temp Target',
    )
    await user.selectOptions(within(dialog).getByLabelText('New role'), 'EVENT_COORDINATOR')
    await user.type(within(dialog).getByLabelText('Reason'), 'fake reason')
    await user.click(within(dialog).getByRole('button', { name: 'Change role' }))
    const cancel = within(dialog).getByRole('button', { name: 'Cancel' })
    await waitFor(() => expect(cancel).toBeDisabled())
    esc(dialog)
    backdrop(dialog)
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    await act(async () => gate.release())
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('Esc closes again once the request has failed (the guard is released)', async () => {
    const gate = hold()
    const { user, dialog } = await openDialog(
      { 'POST /api/admin/accounts/3/suspend': { delay: gate.delay, status: 500, json: { ok: false, code: 'INTERNAL_ERROR', message: 'Error.', errors: {} } } },
      'Suspend: Temp Target',
      'Suspend Temp Target',
    )
    await user.type(within(dialog).getByLabelText('Reason'), 'fake reason')
    await user.click(within(dialog).getByRole('button', { name: 'Suspend' }))
    await waitFor(() => expect(within(dialog).getByRole('button', { name: 'Cancel' })).toBeDisabled())
    await act(async () => gate.release())
    await waitFor(() => expect(within(dialog).getByRole('button', { name: 'Cancel' })).toBeEnabled())
    esc(dialog)
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })
})

// SR-1 / RV-1. Chromium (close-watcher rules) fires a NON-cancelable `cancel` on a second Esc without a user
// activation and closes the native dialog regardless of preventDefault. A manual Chrome check is still required.
describe('native close behind the page\'s back (SR-1)', () => {
  const issueSecret = async () => {
    const ctx = await openDialog(
      { 'POST /api/admin/accounts/3/credential-setup': { json: { ok: true, mechanism: 'TEMPORARY_PASSWORD', expires_at: null, temporary_password: FAKE_TEMP } } },
      'Credential setup: Temp Target',
      'Credential setup: Temp Target',
    )
    await ctx.user.click(within(ctx.dialog).getByLabelText('Issue a temporary password'))
    await ctx.user.click(within(ctx.dialog).getByRole('button', { name: 'Issue' }))
    await within(ctx.dialog).findByText(FAKE_TEMP)
    return ctx
  }

  it('a non-cancelable cancel followed by a native close re-opens the dialog with the password still shown', async () => {
    const { dialog } = await issueSecret()
    fireEvent(dialog, new Event('cancel', { cancelable: false })) // the browser will now close it itself
    ;(dialog as HTMLDialogElement).close()
    expect(dialog).toHaveAttribute('open')
    expect(within(dialog).getByText(FAKE_TEMP)).toBeInTheDocument()
    // Still usable: Close discards the secret as before.
    await userEvent.click(within(dialog).getByRole('button', { name: 'Close' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(document.body.textContent).not.toContain(FAKE_TEMP)
  })

  it('a native close does not re-open a dialog the page has closed', async () => {
    const { user, dialog } = await issueSecret()
    await user.click(within(dialog).getByRole('button', { name: 'Close' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(dialog).not.toHaveAttribute('open')
  })

  it('an Escape keydown is default-prevented while a secret is shown, and the page says why', async () => {
    const { dialog } = await issueSecret()
    expect(fireEvent.keyDown(dialog, { key: 'Escape' })).toBe(false) // false = defaultPrevented
    await waitFor(() => expect(within(dialog).getAllByRole('status').some((r) => r.textContent === 'Use Close when you have recorded the password.')).toBe(true))
    expect(fireEvent.keyDown(dialog, { key: 'a' })).toBe(true)
  })

  it('an Escape keydown is default-prevented while a request is in flight, and not once it has finished', async () => {
    const gate = hold()
    const { user, dialog } = await openDialog(
      { 'POST /api/admin/accounts/3/suspend': { delay: gate.delay, status: 500, json: { ok: false, code: 'INTERNAL_ERROR', message: 'Error.', errors: {} } } },
      'Suspend: Temp Target',
      'Suspend Temp Target',
    )
    expect(fireEvent.keyDown(dialog, { key: 'Escape' })).toBe(true) // idle: Esc may close
    await user.type(within(dialog).getByLabelText('Reason'), 'fake reason')
    await user.click(within(dialog).getByRole('button', { name: 'Suspend' }))
    await waitFor(() => expect(within(dialog).getByRole('button', { name: 'Cancel' })).toBeDisabled())
    expect(fireEvent.keyDown(dialog, { key: 'Escape' })).toBe(false)
    await act(async () => gate.release())
    await waitFor(() => expect(within(dialog).getByRole('button', { name: 'Cancel' })).toBeEnabled())
    expect(fireEvent.keyDown(dialog, { key: 'Escape' })).toBe(true)
  })
})
