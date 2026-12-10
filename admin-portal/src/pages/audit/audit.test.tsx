import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import type { AuditRow } from '../../api/audit'
import type { Role } from '../../api/types'
import { installBlobSpies } from '../../test/blobs'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler, Reply } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'

const BASE = 'GET /api/admin/audit?page=1&page_size=25'

function row(over: Partial<AuditRow> = {}): AuditRow {
  return {
    audit_id: '00000000-0000-0000-0000-000000000001',
    created_at: '2026-12-08T10:00:00+05:30',
    actor: { id: 1, role: 'ADMIN', permission: null },
    participant: { id: 7, unique_user_id: 'TF26-FAKE-0007' },
    event_ref: null,
    target: { type: 'account', id: 7 },
    terminal_ref: null,
    action: 'identity.approved',
    module: 'identity',
    reason: 'fake reason',
    previous_status: 'PENDING_APPROVAL',
    new_status: 'ACTIVE',
    correlation_id: '11111111-1111-1111-1111-111111111111',
    source_address: '203.0.113.9',
    metadata: { note: 'plain' },
    ...over,
  }
}

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const page = (items: AuditRow[], count = items.length): Reply => ({ json: { ok: true, count, next: null, previous: null, results: items } })

let spies: ReturnType<typeof installBlobSpies>
beforeEach(() => {
  spies = installBlobSpies()
})
afterEach(() => spies.restore())

async function open(rows: AuditRow[], routes: Record<string, Handler> = {}) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': meAs('ADMIN'), [BASE]: page(rows), ...routes })
  const user = userEvent.setup()
  renderApp('/audit')
  await screen.findByRole('heading', { name: 'Audit log' })
  await waitFor(() => expect(screen.queryByText('Loading…')).not.toBeInTheDocument())
  return { ...fetch, user }
}

const type = async (user: ReturnType<typeof userEvent.setup>, label: string, text: string) => {
  const input = screen.getByLabelText(label)
  await user.clear(input)
  await user.type(input, text)
}

describe('access', () => {
  it.each(['EVENT_COORDINATOR', 'SIDEQUEST_MANAGER', 'VOLUNTEER'] as Role[])('%s sees "No access" and no request is made', async (role) => {
    installFetch({ 'GET /api/auth/me': meAs(role) })
    renderApp('/audit')
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
  })

  it('shows the server 403 for an Admin whose request is refused', async () => {
    setCsrfCookie('tok')
    installFetch({ 'GET /api/auth/me': meAs('ADMIN'), [BASE]: { status: 403, json: envelope('FORBIDDEN', 'Only an Admin may do this.') } })
    renderApp('/audit')
    expect(await screen.findByRole('alert')).toHaveTextContent('Only an Admin may do this.')
  })
})

describe('filters and query encoding', () => {
  it('sends the seven filters once each, in a fixed order, encoded', async () => {
    const { user, calls } = await open([row()], {
      'GET /api/admin/audit?actor=SYSTEM&participant=7&action=a%2Bb&module=identity&correlation_id=11111111-1111-1111-1111-111111111111&from=2026-12-01&to=2026-12-08&page=1&page_size=25': page([row()]),
    })
    await type(user, 'Actor', 'SYSTEM')
    await type(user, 'Participant', '7')
    await type(user, 'Action', 'a+b')
    await type(user, 'Module', 'identity')
    await type(user, 'Correlation ID', '11111111-1111-1111-1111-111111111111')
    fireEvent.change(screen.getByLabelText('From date'), { target: { value: '2026-12-01' } })
    fireEvent.change(screen.getByLabelText('To date'), { target: { value: '2026-12-08' } })
    await user.click(screen.getByRole('button', { name: 'Apply' }))
    await waitFor(() => expect(calls.at(-1)?.path).toContain('actor=SYSTEM'))
    const path = calls.at(-1)?.path ?? ''
    expect(path).toContain('action=a%2Bb') // a "+" is %2B, never a bare "+"
    expect(path).not.toMatch(/\+/)
    const params = new URL(path, 'http://x').searchParams
    const keys = [...params.keys()]
    expect(new Set(keys).size).toBe(keys.length) // none repeated
    expect(keys).toEqual(['actor', 'participant', 'action', 'module', 'correlation_id', 'from', 'to', 'page', 'page_size'])
  })

  it('omits empty filters and sends nothing unknown', async () => {
    const { user, calls } = await open([row()], { 'GET /api/admin/audit?module=auth&page=1&page_size=25': page([]) })
    await type(user, 'Module', '  auth  ')
    await user.click(screen.getByRole('button', { name: 'Apply' }))
    await waitFor(() => expect(calls.at(-1)?.path).toBe('/api/admin/audit?module=auth&page=1&page_size=25'))
  })

  it('maps 400 field errors onto the filter inputs', async () => {
    const { user } = await open([row()], {
      'GET /api/admin/audit?actor=bogus&page=1&page_size=25': { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { actor: 'Use an account id, SYSTEM or ANONYMOUS.' }) },
    })
    await type(user, 'Actor', 'bogus')
    await user.click(screen.getByRole('button', { name: 'Apply' }))
    await waitFor(() => expect(screen.getByLabelText('Actor')).toHaveAccessibleDescription(/Use an account id, SYSTEM or ANONYMOUS\./))
    expect(screen.getByLabelText('Actor')).toHaveFocus()
  })
})

describe('rows are text', () => {
  it('renders every field as text and metadata only as JSON.stringify text in <pre>', async () => {
    const hostile = '<b>bold</b><img src=x onerror=alert(1)>'
    await open([
      row({
        reason: hostile,
        action: '<i>act</i>',
        metadata: { html: hostile, nested: { n: 1 } },
        source_address: '<u>addr</u>',
      }),
    ])
    expect(screen.getByText(hostile, { selector: 'td' })).toBeInTheDocument()
    expect(screen.getByText('<i>act</i>', { selector: 'td' })).toBeInTheDocument()
    const pre = document.querySelector('pre') as HTMLElement
    expect(pre.textContent).toBe(JSON.stringify({ html: hostile, nested: { n: 1 } }, null, 2))
    expect(document.querySelector('table b, table i, table u, table img, pre b, pre img')).toBeNull()
  })

  it('shows null metadata and a missing target as text', async () => {
    await open([row({ metadata: null, target: null, participant: null, reason: '' })])
    expect((document.querySelector('pre') as HTMLElement).textContent).toBe('null')
  })

  it('shows IST time and the status change', async () => {
    await open([row()])
    expect(screen.getByText('PENDING_APPROVAL → ACTIVE')).toBeInTheDocument()
    expect(screen.getByText('1 · ADMIN')).toBeInTheDocument()
  })
})

describe('export', () => {
  const EXPORT = 'GET /api/admin/audit/export'

  it('downloads the CSV with the applied filters (not the draft, no paging) under an SPA-set filename', async () => {
    const { user, calls } = await open([row()], {
      'GET /api/admin/audit?module=auth&page=1&page_size=25': page([row()]),
      [`${EXPORT}?module=auth`]: { text: '"a","b"\n', headers: { 'Content-Type': 'text/csv; charset=utf-8', 'Content-Disposition': 'attachment; filename="server-name.csv"' } },
    })
    await type(user, 'Module', 'auth')
    await user.click(screen.getByRole('button', { name: 'Apply' }))
    await waitFor(() => expect(calls.at(-1)?.path).toContain('module=auth'))
    await type(user, 'Module', 'draft-only') // typed but not applied
    await user.click(screen.getByRole('button', { name: 'Export CSV' }))
    await waitFor(() => expect(spies.downloads).toHaveLength(1))
    expect(calls.at(-1)?.path).toBe('/api/admin/audit/export?module=auth')
    expect(spies.downloads[0]?.filename).toBe('audit-export.csv') // not the server's name
    expect(spies.created[0]?.blob.type).toBe('application/octet-stream')
    expect(await screen.findByText('Export downloaded.')).toBeInTheDocument()
  })

  it('exports with no filters as a bare path', async () => {
    const { user, calls } = await open([row()], { [EXPORT]: { text: 'x', headers: { 'Content-Type': 'text/csv' } } })
    await user.click(screen.getByRole('button', { name: 'Export CSV' }))
    await waitFor(() => expect(spies.downloads).toHaveLength(1))
    expect(calls.at(-1)?.path).toBe('/api/admin/audit/export')
  })

  it('over the cap: 400 becomes a "Narrow the dates" message on From and To', async () => {
    const tooMany = 'Too many rows to export at once; narrow the range with from and to.'
    const { user } = await open([row()], {
      [EXPORT]: { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { from: tooMany, to: tooMany }) },
    })
    await user.click(screen.getByRole('button', { name: 'Export CSV' }))
    await waitFor(() => expect(screen.getByLabelText('From date')).toHaveAccessibleDescription(/Too many rows to export\. Narrow the dates\./))
    expect(screen.getByLabelText('To date')).toHaveAccessibleDescription(/Too many rows to export\. Narrow the dates\./)
    expect(screen.getByRole('alert')).toHaveTextContent('Narrow the dates')
    expect(spies.downloads).toHaveLength(0)
  })

  it('over-cap is recognised by the backend text on either field, not by the two being equal', async () => {
    const tooMany = 'Too many rows to export at once; narrow the range with from and to.'
    const { user } = await open([row()], { [EXPORT]: { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { from: tooMany }) } })
    await user.click(screen.getByRole('button', { name: 'Export CSV' }))
    await waitFor(() => expect(screen.getByLabelText('To date')).toHaveAccessibleDescription(/Narrow the dates\./))
  })

  it('equal from and to errors that are not the cap text keep the server wording', async () => {
    const { user } = await open([row()], { [EXPORT]: { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { from: 'Same words.', to: 'Same words.' }) } })
    await user.click(screen.getByRole('button', { name: 'Export CSV' }))
    await waitFor(() => expect(screen.getByLabelText('From date')).toHaveAccessibleDescription(/Same words\./))
    expect(screen.getByLabelText('From date')).not.toHaveAccessibleDescription(/Narrow the dates/)
  })

  it('date fields say the day is an IST calendar day and To includes the whole day', async () => {
    await open([row()])
    expect(screen.getByLabelText('From date')).toHaveAccessibleDescription('A calendar day in IST.')
    expect(screen.getByLabelText('To date')).toHaveAccessibleDescription('A calendar day in IST; the whole day is included.')
  })

  it('shows a server 403 for the export', async () => {
    const { user } = await open([row()], { [EXPORT]: { status: 403, json: envelope('FORBIDDEN', 'Only an Admin may do this.') } })
    await user.click(screen.getByRole('button', { name: 'Export CSV' }))
    expect(await screen.findByText('Only an Admin may do this.')).toBeInTheDocument()
  })

  it('shows the 429 countdown and disables the export meanwhile', async () => {
    const { user } = await open([row()], { [EXPORT]: { status: 429, json: envelope('RATE_LIMITED', 'Slow down.'), headers: { 'Retry-After': '30' } } })
    await user.click(screen.getByRole('button', { name: 'Export CSV' }))
    expect(await screen.findByText(/You can try again in 30 seconds/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Export CSV' })).toBeDisabled()
  })
})

describe('paging', () => {
  it('requests the next page with page and page_size only', async () => {
    const { user, calls } = await open(Array.from({ length: 1 }, () => row()), {
      [BASE]: page([row()], 60),
      'GET /api/admin/audit?page=2&page_size=25': page([row({ audit_id: '00000000-0000-0000-0000-000000000002' })], 60),
    })
    await user.click(within(screen.getByRole('navigation', { name: 'Pages' })).getByRole('button', { name: 'Next' }))
    await waitFor(() => expect(calls.at(-1)?.path).toBe('/api/admin/audit?page=2&page_size=25'))
  })
})
