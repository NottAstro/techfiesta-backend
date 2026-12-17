import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { DELTA_OVERLAP_MINUTES, exportBody, exportFilename, suggestedSince } from '../../api/accommodation'
import { installBlobSpies } from '../../test/blobs'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { WardenExport } from './WardenExport'

const AUDIT = 'GET /api/admin/audit?action=accommodation.warden_exported&page=1&page_size=10'
const EXPORT = 'POST /api/admin/accommodation/exports'
const XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'

const none: Handler = { json: { ok: true, count: 0, next: null, previous: null, results: [] } }
const last = (snapshot: string): Handler => ({
  json: {
    ok: true,
    count: 1,
    next: null,
    previous: null,
    results: [
      {
        audit_id: 'a',
        created_at: '2026-12-11T10:00:00+05:30',
        actor: { id: 1, role: 'ADMIN', permission: null },
        action: 'accommodation.warden_exported',
        metadata: { scope: 'FULL', rows: 7, snapshot_at: snapshot },
      },
    ],
  },
})
const file: Handler = { text: 'PKfake', headers: { 'Content-Type': XLSX } }

let spies: ReturnType<typeof installBlobSpies>
beforeEach(() => {
  spies = installBlobSpies()
  setCsrfCookie('tok')
})
afterEach(() => spies.restore())

describe('the request body', () => {
  it('sends since for a DELTA only', () => {
    expect(exportBody({ scope: 'FULL', reason: 'Warden, Hostel B' })).toEqual({ scope: 'FULL', reason: 'Warden, Hostel B' })
    expect(exportBody({ scope: 'DELTA', since: '2026-12-11T04:30:00.000Z', reason: 'Second list' })).toEqual({
      scope: 'DELTA',
      since: '2026-12-11T04:30:00.000Z',
      reason: 'Second list',
    })
  })

  it('pre-fills the date with the last snapshot minus ten minutes', () => {
    expect(DELTA_OVERLAP_MINUTES).toBe(10)
    const snapshot = '2026-12-11T10:30:00+00:00'
    const expected = new Date(new Date(snapshot).getTime() - 10 * 60_000)
    const text = suggestedSince({ at: '', actor: '', scope: 'FULL', rows: 1, snapshotAt: snapshot })
    expect(new Date(text).getTime()).toBe(expected.getTime())
    expect(suggestedSince(undefined)).toBe('')
  })

  it('names the file without any personal data', () => {
    expect(exportFilename('DELTA', new Date(2026, 11, 11, 9, 5))).toBe('warden-export-delta-20261211-0905.xlsx')
  })
})

describe('the Export for warden panel', () => {
  it('posts the exact FULL body and downloads the file', async () => {
    const { calls } = installFetch({ [AUDIT]: none, [EXPORT]: file })
    const user = userEvent.setup()
    render(<WardenExport />)
    await user.type(screen.getByLabelText('Reason'), '  Warden, Hostel B, first list ')
    await user.click(screen.getByRole('button', { name: 'Download' }))
    await waitFor(() => expect(spies.downloads).toHaveLength(1))
    const post = calls.find((c) => c.method === 'POST')!
    expect(post.path).toBe('/api/admin/accommodation/exports')
    expect(post.body).toEqual({ scope: 'FULL', reason: 'Warden, Hostel B, first list' })
    expect(post.headers.get('X-CSRFToken')).toBe('tok')
    expect(spies.downloads[0]!.filename).toMatch(/^warden-export-full-\d{8}-\d{4}\.xlsx$/)
    // saved as an opaque binary, never rendered
    expect(spies.created.at(-1)!.blob.type).toBe('application/octet-stream')
    expect(await screen.findByRole('status')).toHaveTextContent('recorded')
  })

  it('pre-fills a DELTA from the last export and sends since with an offset', async () => {
    const { calls } = installFetch({ [AUDIT]: last('2026-12-11T10:30:00+05:30'), [EXPORT]: file })
    const user = userEvent.setup()
    render(<WardenExport />)
    await screen.findByText(/7 people/)
    await user.selectOptions(screen.getByLabelText('What to export'), 'DELTA')
    const since = screen.getByLabelText('Confirmed since') as HTMLInputElement
    await waitFor(() => expect(since.value).not.toBe(''))
    await user.type(screen.getByLabelText('Reason'), 'Second list for the warden')
    await user.click(screen.getByRole('button', { name: 'Download' }))
    await waitFor(() => expect(spies.downloads).toHaveLength(1))
    const body = calls.find((c) => c.method === 'POST')!.body as { scope: string; since: string; reason: string }
    expect(body.scope).toBe('DELTA')
    expect(body.since).toMatch(/Z$|[+-]\d\d:\d\d$/)
    expect(new Date(body.since).getTime()).toBe(new Date('2026-12-11T10:30:00+05:30').getTime() - 10 * 60_000)
  })

  it('refuses a short reason before sending anything', async () => {
    const { calls } = installFetch({ [AUDIT]: none })
    const user = userEvent.setup()
    render(<WardenExport />)
    await user.type(screen.getByLabelText('Reason'), 'abc')
    await user.click(screen.getByRole('button', { name: 'Download' }))
    expect(await screen.findByText('Give a reason of at least 5 characters.')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('shows a JSON error on its field and downloads nothing', async () => {
    installFetch({
      [AUDIT]: none,
      [EXPORT]: { status: 400, json: envelope('VALIDATION_FAILED', 'The request is invalid.', { reason: 'Must not contain control characters.' }) },
    })
    const user = userEvent.setup()
    render(<WardenExport />)
    await user.type(screen.getByLabelText('Reason'), 'Valid reason here')
    await user.click(screen.getByRole('button', { name: 'Download' }))
    expect(await screen.findByText('Must not contain control characters.')).toBeInTheDocument()
    expect(spies.downloads).toHaveLength(0)
  })

  it('shows the payment-defect message and a 503 without a file', async () => {
    installFetch({
      [AUDIT]: none,
      [EXPORT]: { status: 409, json: envelope('VALIDATION_FAILED', 'The request is invalid.', { export: 'Application AC-X has no matching payment.' }) },
    })
    const user = userEvent.setup()
    render(<WardenExport />)
    await user.type(screen.getByLabelText('Reason'), 'Valid reason here')
    await user.click(screen.getByRole('button', { name: 'Download' }))
    expect(await screen.findByRole('status')).toHaveTextContent('has no matching payment')
    expect(spies.downloads).toHaveLength(0)
  })

  it('says the other Admin is notified and makes no welfare promise', async () => {
    const { fetchStub } = installFetch({ [AUDIT]: none })
    render(<WardenExport />)
    await waitFor(() => expect(fetchStub).toHaveBeenCalled())
    const text = screen.getByRole('region', { name: 'Export for warden' }).textContent ?? ''
    expect(text).toMatch(/other Admin is notified/)
    expect(text).toMatch(/no medical, accessibility or emergency-contact columns/)
    expect(text).not.toMatch(/safe|secure|protect|guarantee|welfare/i)
  })

  it('has no link, share or email control for the file', async () => {
    const { fetchStub } = installFetch({ [AUDIT]: none })
    render(<WardenExport />)
    await waitFor(() => expect(fetchStub).toHaveBeenCalled())
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
    expect(screen.queryByText(/email the file|share|send to warden/i)).not.toBeInTheDocument()
  })

  it('marks festival complete with a reason and displays counts', async () => {
    const { calls } = installFetch({
      [AUDIT]: none,
      'POST /api/admin/accommodation/complete': { json: { ok: true, completed: 4, left_paid: 1 } },
    })
    const user = userEvent.setup()
    render(<WardenExport />)
    await user.click(screen.getByRole('button', { name: 'Mark festival complete' }))
    const dialog = screen.getByRole('dialog', { name: 'Mark festival complete' })
    await user.type(within(dialog).getByLabelText('Reason'), 'Festival closed after day three')
    await user.click(within(dialog).getByRole('button', { name: 'Mark festival complete' }))
    expect(await screen.findByRole('status')).toHaveTextContent('4 completed, 1 awaiting review left unchanged')
    const post = calls.find((c) => c.path === '/api/admin/accommodation/complete')!
    expect(post.body).toEqual({ reason: 'Festival closed after day three' })
    expect(post.headers.get('X-CSRFToken')).toBe('tok')
  })

  it('shows festival end error inline when marking complete too early', async () => {
    installFetch({
      [AUDIT]: none,
      'POST /api/admin/accommodation/complete': {
        status: 409,
        json: envelope('VALIDATION_FAILED', 'The request is invalid.', { festival: 'Accommodation bookings can be completed only after the festival ends.' }),
      },
    })
    const user = userEvent.setup()
    render(<WardenExport />)
    await user.click(screen.getByRole('button', { name: 'Mark festival complete' }))
    const dialog = screen.getByRole('dialog', { name: 'Mark festival complete' })
    await user.type(within(dialog).getByLabelText('Reason'), 'Attempt before end date')
    await user.click(within(dialog).getByRole('button', { name: 'Mark festival complete' }))
    expect(await screen.findByText('Accommodation bookings can be completed only after the festival ends.')).toBeInTheDocument()
  })
})
