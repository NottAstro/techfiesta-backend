import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { EmailLogRow } from '../../api/emailTemplates'
import type { Role } from '../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler, Reply } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'

const BASE = 'GET /api/admin/email-log?page=1&page_size=25'
const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const page = (rows: EmailLogRow[], count = rows.length): Reply => ({ json: { ok: true, count, next: null, previous: null, results: rows } })

const row = (id: number, over: Partial<EmailLogRow> = {}): EmailLogRow => ({
  id,
  recipient: `person${id}@example.invalid`,
  template: 'signup_otp',
  template_version: null,
  trigger: 'signup',
  purpose: '',
  state: 'SENT',
  attempts: 1,
  last_error: '',
  correlation_id: '11111111-1111-1111-1111-111111111111',
  account_id: 7,
  created_at: '2026-12-08T10:00:00+05:30',
  sent_at: '2026-12-08T10:00:05+05:30',
  next_attempt_at: null,
  ...over,
})

async function open(routes: Record<string, Handler> = {}, rows: EmailLogRow[] = [row(1), row(2, { template_version: 4 })]) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': meAs('ADMIN'), [BASE]: page(rows), ...routes })
  const user = userEvent.setup()
  renderApp('/audit/emails')
  await screen.findByRole('heading', { name: 'Email log' })
  await waitFor(() => expect(screen.queryByText('Loading…')).not.toBeInTheDocument())
  return { ...fetch, user }
}

describe('email log', () => {
  it.each(['EVENT_COORDINATOR', 'VOLUNTEER'] as Role[])('%s sees "No access" and no request is made', async (role) => {
    const fetch = installFetch({ 'GET /api/auth/me': meAs(role) })
    renderApp('/audit/emails')
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    expect(fetch.calls.filter((c) => c.path.includes('email-log'))).toHaveLength(0)
  })

  it('is linked from the audit log', async () => {
    setCsrfCookie('tok')
    installFetch({ 'GET /api/auth/me': meAs('ADMIN'), 'GET /api/admin/audit?page=1&page_size=25': page([]) })
    renderApp('/audit')
    expect(await screen.findByRole('link', { name: 'Email log' })).toHaveAttribute('href', '/audit/emails')
  })

  it('shows "Built-in" for a rendered null version, "vN" otherwise, and "—" when never rendered', async () => {
    // ET-14 / implementation review H L-8: a NULL version with no attempt means "not rendered yet".
    await open({}, [row(1), row(2, { template_version: 4 }), row(3, { attempts: 0, state: 'PENDING' })])
    const table = await screen.findByRole('table', { name: 'Emails, newest first' })
    const rows = within(table).getAllByRole('row')
    expect(within(rows[1]!).getByText('Built-in')).toBeInTheDocument()
    expect(within(rows[2]!).getByText('v4')).toBeInTheDocument()
    const column = within(rows[0]!).getAllByRole('columnheader').map((c) => c.textContent).indexOf('Version')
    expect(column).toBeGreaterThan(-1)
    expect(within(rows[3]!).getAllByRole('cell')[column]).toHaveTextContent(/^—$/)
    expect(within(rows[3]!).queryByText('Built-in')).toBeNull()
  })

  it('sends only the filled filters, trimmed, in order, and returns to page 1', async () => {
    const url = 'GET /api/admin/email-log?template=signup_otp&state=FAILED&recipient=a%2Bb%40example.invalid&from=2026-12-01&page=1&page_size=25'
    const { user, calls } = await open({ [url]: page([row(9, { state: 'FAILED', last_error: 'SMTPError' })]) })
    await user.type(screen.getByLabelText('Template'), ' signup_otp ')
    await user.selectOptions(screen.getByLabelText('State'), 'FAILED')
    await user.type(screen.getByLabelText('Recipient'), 'a+b@example.invalid')
    await user.type(screen.getByLabelText('From date'), '2026-12-01')
    await user.click(screen.getByRole('button', { name: 'Apply' }))
    expect(await screen.findByText('SMTPError')).toBeInTheDocument()
    expect(calls.some((c) => c.path === '/api/admin/email-log?template=signup_otp&state=FAILED&recipient=a%2Bb%40example.invalid&from=2026-12-01&page=1&page_size=25')).toBe(true)
  })

  it('maps a filter error to its field', async () => {
    const { user } = await open({
      'GET /api/admin/email-log?account=x&page=1&page_size=25': { status: 400, json: envelope('VALIDATION_FAILED', 'Check the filters.', { account: 'Enter an account id.' }) },
    })
    await user.type(screen.getByLabelText('Account'), 'x')
    await user.click(screen.getByRole('button', { name: 'Apply' }))
    await waitFor(() => expect(screen.getByLabelText('Account')).toHaveAccessibleDescription(/Enter an account id\./))
  })

  it('pages through results', async () => {
    const many = Array.from({ length: 25 }, (_, i) => row(100 + i))
    const { user } = await open(
      { [BASE]: page(many, 26), 'GET /api/admin/email-log?page=2&page_size=25': page([row(200, { recipient: 'last@example.invalid' })], 26) },
      many,
    )
    expect(screen.getByText('Page 1 of 2')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText('last@example.invalid')).toBeInTheDocument()
    expect(screen.getByText('Page 2 of 2')).toBeInTheDocument()
  })

  it('shows an empty state', async () => {
    await open({}, [])
    expect(await screen.findByText('No emails match.')).toBeInTheDocument()
  })
})
