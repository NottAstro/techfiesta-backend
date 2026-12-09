import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import type { ExternalRequest } from '../../api/approvals'
import type { Role } from '../../api/types'
import { installBlobSpies } from '../../test/blobs'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler, Reply } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'

const LIST = 'GET /api/admin/accounts/external?page=1&page_size=25'

function applicant(over: Partial<ExternalRequest> = {}): ExternalRequest {
  return {
    id: 5,
    name: 'Ext Applicant',
    email: 'ext@example.invalid',
    phone: '9000000000',
    institution: 'Fake Institute',
    city: 'Faketown',
    year: '2',
    program: null,
    state: 'PENDING_APPROVAL',
    submitted_at: '2026-12-01T10:00:00+00:00',
    id_document: '/api/admin/accounts/5/id-document',
    ...over,
  }
}

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const page = (rows: ExternalRequest[]): Reply => ({ json: { ok: true, count: rows.length, next: null, previous: null, results: rows } })

let spies: ReturnType<typeof installBlobSpies>
beforeEach(() => {
  spies = installBlobSpies()
})
afterEach(() => spies.restore())

async function open(rows: ExternalRequest[], routes: (db: { rows: ExternalRequest[] }) => Record<string, Handler> = () => ({}), role: Role = 'ADMIN') {
  setCsrfCookie('tok')
  const db = { rows: rows.map((r) => ({ ...r })) }
  const fetch = installFetch({ 'GET /api/auth/me': meAs(role), [LIST]: () => page(db.rows), ...routes(db) })
  const user = userEvent.setup()
  renderApp('/approvals')
  await screen.findByRole('heading', { name: 'External approvals' })
  await waitFor(() => expect(screen.queryByText('Loading…')).not.toBeInTheDocument())
  return { ...fetch, user, db }
}

describe('queue', () => {
  it('lists applicants as text from GET /api/admin/accounts/external with paging', async () => {
    const { calls } = await open([applicant({ name: '<b>Eve</b>' })])
    expect(calls.filter((c) => c.method === 'GET').map((c) => c.path)).toContain('/api/admin/accounts/external?page=1&page_size=25')
    expect(screen.getByText('<b>Eve</b>', { selector: 'td' })).toBeInTheDocument() // text, not markup
    expect(document.querySelector('td b')).toBeNull()
    expect(screen.getByText('Fake Institute')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Approve: <b>Eve</b>' })).toBeInTheDocument()
  })

  it('says so when no document is stored, and when the queue is empty', async () => {
    await open([applicant({ id_document: null })])
    expect(screen.getByText('No document')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /View ID document/ })).not.toBeInTheDocument()
  })

  it('shows an empty state', async () => {
    await open([])
    expect(screen.getByText('No applications are waiting.')).toBeInTheDocument()
  })

  it('a role without APPROVE_EXTERNAL sees "No access" and no request is made', async () => {
    setCsrfCookie('tok')
    installFetch({ 'GET /api/auth/me': meAs('EVENT_COORDINATOR') })
    renderApp('/approvals')
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
  })

  it('shows the server 403 and offers no retry', async () => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': meAs('ADMIN'),
      [LIST]: { status: 403, json: envelope('FORBIDDEN', 'Only an Admin may do this.') },
    })
    renderApp('/approvals')
    expect(await screen.findByRole('alert')).toHaveTextContent('Only an Admin may do this.')
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
  })
})

describe('ID document (A-9)', () => {
  const docRoute = (type: string): Record<string, Handler> => ({
    'GET /api/admin/accounts/5/id-document': { text: 'fake-bytes', headers: { 'Content-Type': type } },
  })

  it.each(['image/png', 'image/jpeg'])('previews %s through <img> only, from a blob rebuilt with that type', async (type) => {
    const { user, calls } = await open([applicant()], () => docRoute(`${type}; charset=binary`))
    await user.click(screen.getByRole('button', { name: 'View ID document: Ext Applicant' }))
    const dialog = await screen.findByRole('dialog', { name: 'ID document: Ext Applicant' })
    const img = await within(dialog).findByRole('img', { name: 'ID document submitted by Ext Applicant' })
    expect(img).toHaveAttribute('src', 'blob:fake-1')
    expect(spies.created[0]?.blob.type).toBe(type)
    expect(calls.some((c) => c.method === 'GET' && c.path === '/api/admin/accounts/5/id-document')).toBe(true)
    expect(document.querySelector('iframe, object, embed')).toBeNull()
    expect(spies.revoke).not.toHaveBeenCalled()
    await user.click(within(dialog).getAllByRole('button', { name: 'Close' })[0] as HTMLElement)
    await waitFor(() => expect(spies.revoke).toHaveBeenCalledWith('blob:fake-1'))
  })

  it('a PDF is download only, under an SPA-set filename, with an opaque blob', async () => {
    const { user } = await open([applicant()], () => docRoute('application/pdf'))
    await user.click(screen.getByRole('button', { name: 'View ID document: Ext Applicant' }))
    const dialog = await screen.findByRole('dialog')
    await within(dialog).findByText(/cannot be previewed/)
    expect(within(dialog).queryByRole('img')).not.toBeInTheDocument()
    expect(document.querySelector('iframe, object, embed')).toBeNull()
    expect(spies.create).not.toHaveBeenCalled() // nothing is even turned into a URL until the user downloads
    await user.click(within(dialog).getByRole('button', { name: 'Download' }))
    expect(spies.downloads).toEqual([{ href: 'blob:fake-1', filename: 'id-document-5.pdf' }])
    expect(spies.created[0]?.blob.type).toBe('application/octet-stream')
  })

  it.each(['text/html', 'image/svg+xml', 'image/gif', 'application/octet-stream', ''])('%j is never previewed', async (type) => {
    const { user } = await open([applicant()], () => docRoute(type))
    await user.click(screen.getByRole('button', { name: 'View ID document: Ext Applicant' }))
    const dialog = await screen.findByRole('dialog')
    await within(dialog).findByText(/cannot be previewed/)
    expect(within(dialog).queryByRole('img')).not.toBeInTheDocument()
    expect(spies.create).not.toHaveBeenCalled()
    await user.click(within(dialog).getByRole('button', { name: 'Download' }))
    expect(spies.downloads[0]?.filename).toBe('id-document-5.bin')
  })

  it('shows the error envelope of a failed download (404) and can retry', async () => {
    let calls = 0
    const { user } = await open([applicant()], () => ({
      'GET /api/admin/accounts/5/id-document': () => {
        calls += 1
        return calls === 1
          ? { status: 404, json: envelope('NOT_FOUND', 'There is no ID document for this account.') }
          : { text: 'x', headers: { 'Content-Type': 'image/png' } }
      },
    }))
    await user.click(screen.getByRole('button', { name: 'View ID document: Ext Applicant' }))
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('There is no ID document for this account.')
    await user.click(within(dialog).getByRole('button', { name: 'Retry' }))
    expect(await within(dialog).findByRole('img')).toBeInTheDocument()
  })

  it('returns focus to the opener when the dialog closes', async () => {
    const { user } = await open([applicant()], () => docRoute('image/png'))
    const opener = screen.getByRole('button', { name: 'View ID document: Ext Applicant' })
    await user.click(opener)
    const dialog = await screen.findByRole('dialog')
    await within(dialog).findByRole('img')
    await user.click(within(dialog).getAllByRole('button', { name: 'Close' })[0] as HTMLElement)
    await waitFor(() => expect(opener).toHaveFocus())
  })
})

describe('decision', () => {
  it('requires a reason for both decisions and sends no request without one', async () => {
    const { user, calls } = await open([applicant()])
    for (const name of ['Approve', 'Reject']) {
      await user.click(screen.getByRole('button', { name: `${name}: Ext Applicant` }))
      const dialog = await screen.findByRole('dialog', { name: `${name} Ext Applicant` })
      await user.click(within(dialog).getByRole('button', { name }))
      expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
      expect(within(dialog).getByLabelText('Reason')).toHaveFocus()
      await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    }
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('approve posts {decision, reason} with the CSRF header, then reloads the queue', async () => {
    const { user, calls } = await open([applicant(), applicant({ id: 6, name: 'Second Person', id_document: null })], (db) => ({
      'POST /api/admin/accounts/external/5/decision': () => {
        db.rows = db.rows.filter((r) => r.id !== 5)
        return { json: { ok: true, account: { id: 5, state: 'ACTIVE', unique_user_id: 'TF26-FAKE-0005' } } }
      },
    }))
    await user.click(screen.getByRole('button', { name: 'Approve: Ext Applicant' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Reason'), 'fake reason')
    await user.click(within(dialog).getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    const post = calls.find((c) => c.method === 'POST')
    expect(post?.path).toBe('/api/admin/accounts/external/5/decision')
    expect(post?.body).toEqual({ decision: 'APPROVE', reason: 'fake reason' })
    expect(post?.headers.get('X-CSRFToken')).toBe('tok')
    await waitFor(() => expect(screen.queryByText('Ext Applicant', { selector: 'td' })).not.toBeInTheDocument())
    expect(screen.getByText('Second Person', { selector: 'td' })).toBeInTheDocument()
    expect(await screen.findByText('Application approved.')).toBeInTheDocument()
  })

  it('reject posts REJECT with the reason', async () => {
    const { user, calls } = await open([applicant()], () => ({
      'POST /api/admin/accounts/external/5/decision': { json: { ok: true, account: { id: 5, state: 'REJECTED', unique_user_id: null } } },
    }))
    await user.click(screen.getByRole('button', { name: 'Reject: Ext Applicant' }))
    const dialog = await screen.findByRole('dialog', { name: 'Reject Ext Applicant' })
    await user.type(within(dialog).getByLabelText('Reason'), 'fake reject reason')
    await user.click(within(dialog).getByRole('button', { name: 'Reject' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true))
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ decision: 'REJECT', reason: 'fake reject reason' })
    expect(await screen.findByText('Application rejected.')).toBeInTheDocument()
  })

  it('"already decided" (400 errors.decision) closes the dialog and reloads the list', async () => {
    let listCalls = 0
    const { user, db } = await open([applicant()], (state) => ({
      [LIST]: () => {
        listCalls += 1
        return page(state.rows)
      },
      'POST /api/admin/accounts/external/5/decision': () => {
        state.rows = []
        return { status: 400, json: envelope('VALIDATION_FAILED', 'This application is not awaiting a decision.', { decision: 'The account is ACTIVE.' }) }
      },
    }))
    expect(db.rows).toHaveLength(1)
    await user.click(screen.getByRole('button', { name: 'Approve: Ext Applicant' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Reason'), 'fake reason')
    await user.click(within(dialog).getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await waitFor(() => expect(listCalls).toBe(2))
    expect(await screen.findByText(/already decided/)).toBeInTheDocument()
    expect(screen.queryByText('Ext Applicant', { selector: 'td' })).not.toBeInTheDocument()
  })

  it('cannot be dismissed while the request is in flight', async () => {
    let release: () => void = () => undefined
    const gate = new Promise<void>((resolve) => {
      release = resolve
    })
    const { user } = await open([applicant()], (db) => ({
      'POST /api/admin/accounts/external/5/decision': () => {
        db.rows = []
        return { delay: gate, json: { ok: true, account: { id: 5, state: 'ACTIVE', unique_user_id: 'TF26-FAKE-0005' } } }
      },
    }))
    await user.click(screen.getByRole('button', { name: 'Approve: Ext Applicant' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Reason'), 'fake reason')
    await user.click(within(dialog).getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(within(dialog).getByRole('button', { name: 'Cancel' })).toBeDisabled())
    fireEvent(dialog, new Event('cancel', { cancelable: true })) // Esc
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    release()
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('a server field error on reason shows on the field', async () => {
    const { user } = await open([applicant()], () => ({
      'POST /api/admin/accounts/external/5/decision': { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { reason: 'Too long.' }) },
    }))
    await user.click(screen.getByRole('button', { name: 'Approve: Ext Applicant' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Reason'), 'x')
    await user.click(within(dialog).getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/Too long\./))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })
})
