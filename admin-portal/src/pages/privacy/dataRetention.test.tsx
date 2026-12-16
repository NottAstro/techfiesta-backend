import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Role } from '../../api/types'
import { installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// Slice 4.15b (CONVENTIONS 9af): export and purge. Fake values only (A-10).

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const run = (over: Record<string, unknown> = {}) => ({
  ref: 'PG-AAAAAAAA', state: 'EXPORTED', reason: 'Retention reached', created_at: '2027-06-01T10:00:00+05:30', created_by: { name: 'Fest Admin', id: 1 },
  export_rows: 3, export_expires_at: '2027-07-01T10:00:00+05:30', export_available: true, started_by: null, purge_not_before: null,
  purged_count: 0, batch_no: 0, halt_cause: '', halt_code: '', skipped: {}, ended_at: null, ...over,
})
const routes = (enabled: boolean, rows: unknown[] = [], over: Record<string, Handler> = {}): Record<string, Handler> => ({
  'GET /api/auth/me': meAs('ADMIN'),
  'GET /api/admin/privacy/purge-runs?page=1': { json: { ok: true, count: rows.length, page: 1, page_size: 50, next: null, previous: null, results: rows } },
  'GET /api/admin/privacy/attestations': { json: { ok: true, attestations: [], purge_enabled: enabled, held: [{ item: 'C-8', columns: ['sidequest.ResultRow.sap_id'], count: 0 }] } },
  ...over,
})
async function open(table: Record<string, Handler>, heading = 'Data retention') {
  setCsrfCookie('tok')
  const fetch = installFetch(table)
  const user = userEvent.setup()
  renderApp('/data-retention')
  await screen.findByRole('heading', { level: 1, name: heading })
  return { ...fetch, user }
}

describe('data retention', () => {
  it.each(['COIN_MANAGER', 'EVENT_COORDINATOR', 'VOLUNTEER', 'VENDOR', 'SIDEQUEST_MANAGER'] as Role[])('%s sees "No access" and sends no request', async (role) => {
    const { calls } = await open({ 'GET /api/auth/me': meAs(role) }, 'No access')
    expect(calls.filter((c) => c.path.includes('/admin/privacy'))).toHaveLength(0)
  })

  it('says the purge is off and does not offer the export', async () => {
    await open(routes(false))
    expect(await screen.findByText(/switched off on this deployment/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Create the export' })).toBeDisabled()
    expect(screen.getByText(/C-8/)).toBeInTheDocument()
  })

  it('offers the download only after the handling rule is ticked', async () => {
    const { user } = await open(routes(true, [run()]))
    const section = await screen.findByRole('region', { name: 'Run PG-AAAAAAAA' })
    const button = within(section).getByRole('button', { name: 'Download export' })
    expect(button).toBeDisabled()
    await user.click(within(section).getByRole('checkbox'))
    expect(button).toBeEnabled()
  })

  it('sends the typed confirmation, the count and the password, and clears the password', async () => {
    const { user, calls } = await open(
      routes(true, [run()], {
        'POST /api/admin/privacy/purge-runs/PG-AAAAAAAA/start': { status: 403, json: { ok: false, code: 'VALIDATION_FAILED', message: 'The password is wrong.', errors: { privacy: 'The password is wrong.' }, detail_code: 'PASSWORD_INVALID' } },
      }),
    )
    await user.click(await screen.findByRole('button', { name: 'Start the purge' }))
    const dialog = within(screen.getByRole('dialog', { name: 'Start the purge' }))
    await user.type(dialog.getByLabelText(/Type PURGE/), 'PURGE PG-AAAAAAAA')
    await user.type(dialog.getByLabelText(/Number of participants/), '3')
    await user.type(dialog.getByLabelText('Your password'), 'synthetic-password')
    await user.click(dialog.getByRole('button', { name: 'Start the purge' }))
    expect(await dialog.findByText('The password is wrong.')).toBeInTheDocument()
    const post = calls.find((c) => c.method === 'POST')
    expect(post?.body).toEqual({ confirmation: 'PURGE PG-AAAAAAAA', expected_participants: 3, password: 'synthetic-password' })
    await waitFor(() => expect(dialog.getByLabelText('Your password')).toHaveValue(''))
    expect(window.localStorage.length).toBe(0)
  })

  it('offers halt and cancel during the wait', async () => {
    await open(routes(true, [run({ state: 'COOLING_OFF', purge_not_before: '2027-06-02T10:00:00+05:30' })]))
    expect(await screen.findByRole('button', { name: 'Halt' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Cancel this run' })).toBeInTheDocument()
    expect(screen.getByText(/no earlier than/)).toBeInTheDocument()
  })

  it('asks for the password to resume and sends it with the reason', async () => {
    const { user, calls } = await open(
      routes(true, [run({ state: 'HALTED', halt_cause: 'ADMIN' })], {
        'POST /api/admin/privacy/purge-runs/PG-AAAAAAAA/resume': { json: { ok: true, run: run({ state: 'PURGING' }) } },
      }),
    )
    await user.click(await screen.findByRole('button', { name: 'Resume' }))
    const dialog = within(screen.getByRole('dialog', { name: 'Resume PG-AAAAAAAA' }))
    await user.type(dialog.getByLabelText(/Reason/), 'Checked and resuming')
    await user.type(dialog.getByLabelText('Your password'), 'synthetic-password')
    await user.click(dialog.getByRole('button', { name: 'Resume' }))
    await waitFor(() => expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ reason: 'Checked and resuming', password: 'synthetic-password' }))
  })

  it.each([
    ['State that no institutional hold applies', 'State that no institutional hold applies', { kind: 'SD92_NO_INSTITUTIONAL_HOLD' }],
    ['Withdraw the institutional approval', 'Withdraw the institutional approval', { kind: 'REVOCATION', revokes: 'INSTITUTIONAL_PURGE_APPROVAL' }],
  ])('records "%s" against the active run', async (button, title, sent) => {
    const { user, calls } = await open(
      routes(true, [run()], { 'POST /api/admin/privacy/attestations': { status: 201, json: { ok: true } } }),
    )
    await user.click(await screen.findByRole('button', { name: button }))
    const dialog = within(screen.getByRole('dialog', { name: title }))
    await user.type(dialog.getByLabelText(/Reason/), 'Recorded in this test')
    await user.click(dialog.getByRole('button', { name: 'Record statement' }))
    await waitFor(() => expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ ...sent, reason: 'Recorded in this test', run_ref: 'PG-AAAAAAAA' }))
  })
})
