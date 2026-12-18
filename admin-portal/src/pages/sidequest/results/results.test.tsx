import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { LabSession, ResultFile, ResultRow } from '../../../api/sidequest'
import type { Role } from '../../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../../test/fetchMock'
import type { Handler } from '../../../test/fetchMock'
import { fakeAccount } from '../../../test/fixtures'
import { renderApp } from '../../../test/render'
import { LIMITATION_NOTICE } from './shared'

// Slice 4.8b (plan B.8; CONVENTIONS 9x): the upload page, the stored files and the unmatched queue. Fake names
// only (A-10). No row shows a name or an identifier; the notice is the exact SRS sentence (FR-SQ-34).

const backendSource = import.meta.glob('../../../../../backend/apps/sidequest/results.py', {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const SESSION: LabSession = { ref: 'LS-ABCD2345', activity_id: 1, quest_type: 'TYPING', event_ref: 'EV-AAAAAAAA', day_number: 1, label: 'Day 1, Lab A', opened_at: null, closed_at: null, is_open: true }
const FILE: ResultFile = { ref: 'RF-ABCD2345', session_ref: SESSION.ref, source_kind: 'EXCEL', uploaded_at: '2027-02-01T10:05:00+05:30', original_filename_display: 'results.xlsx', row_count: 2, raw_retained: true, counts: { APPLIED: 1, REVIEW_REQUIRED: 0, REJECTED_ROW: 0, UNMATCHED: 1, DUPLICATE: 0 } }
const ROWS: ResultRow[] = [
  { id: 1, row_number: 2, outcome: 'APPLIED', check_failed: '', message: '', attempt_ref: 'AT-ABCD2345', bound: false },
  { id: 2, row_number: 3, outcome: 'UNMATCHED', check_failed: 'NO_MATCH', message: 'No open attempt of this session has this external handle.', attempt_ref: null, bound: false },
]
const ok = (extra: Record<string, unknown>) => ({ json: { ok: true, ...extra } })

async function openAt(path: string, role: Role, routes: Record<string, Handler>, heading: string | RegExp) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': meAs(role), ...routes })
  const user = userEvent.setup()
  renderApp(path)
  await screen.findByRole('heading', { level: 1, name: heading })
  return { ...fetch, user }
}

describe('the integrity limitation (FR-SQ-34)', () => {
  it('is the SRS sentence, and the backend carries the same text', () => {
    const text = (Object.values(backendSource)[0] ?? '').replace(/\r\n/g, '\n')
    const joined = text.split('LIMITATION_NOTICE = (')[1]?.split('\n)')[0] ?? ''
    const backend = [...joined.matchAll(/"([^"]*)"/g)].map((m) => m[1]).join('')
    expect(backend).toBe(LIMITATION_NOTICE)
    expect(LIMITATION_NOTICE).toContain('cannot cryptographically verify that the file was not altered')
  })
})

describe('upload results', () => {
  it('uploads the workbook as multipart with a key and shows the per-row report without any name', async () => {
    const report = { ok: true, result_file: FILE, replayed: false, rows: ROWS, limitation_notice: LIMITATION_NOTICE }
    const { user, calls } = await openAt('/sidequest/results/upload', 'VOLUNTEER', {
      'GET /api/staff/sidequest/sessions': ok({ results: [SESSION] }),
      'POST /api/staff/sidequest/results/import': { status: 201, json: report },
    }, 'Upload results')
    expect(screen.getByRole('note')).toHaveTextContent(LIMITATION_NOTICE)
    const select = await screen.findByLabelText('Lab session')
    // The select renders before the sessions arrive: wait for the option, or a slow runner selects too early.
    await waitFor(() => expect(within(select).getByRole('option', { name: new RegExp(SESSION.label) })).toBeInTheDocument())
    await user.selectOptions(select, SESSION.ref)
    const file = new File(['PK'], 'results.xlsx', { type: 'application/octet-stream' })
    await user.upload(screen.getByLabelText(/Result workbook/), file)
    await user.click(screen.getByRole('button', { name: 'Upload' }))
    const table = await screen.findByRole('table', { name: 'Rows of the uploaded file' })
    expect(within(table).getByText('Applied')).toBeInTheDocument()
    expect(within(table).getByText('Unmatched')).toBeInTheDocument()
    expect(within(table).getByText('AT-ABCD2345')).toBeInTheDocument()
    const sent = calls.find((c) => c.path === '/api/staff/sidequest/results/import')
    expect(sent?.body).toBeInstanceOf(FormData)
    expect((sent?.body as FormData).get('session')).toBe(SESSION.ref)
    expect((sent?.body as FormData).get('file')).toBeInstanceOf(File)
    expect(sent?.headers.get('Idempotency-Key')).toMatch(/^sq-[0-9a-f]{24}$/)
    expect(sent?.headers.get('Content-Type')).toBeNull() // the browser sets the multipart boundary
    expect(screen.getByRole('link', { name: 'Bind the unmatched rows' })).toBeInTheDocument()
  })

  it('shows the server refusal naming the missing column', async () => {
    const { user } = await openAt('/sidequest/results/upload', 'SIDEQUEST_MANAGER', {
      'GET /api/staff/sidequest/sessions': ok({ results: [SESSION] }),
      'POST /api/staff/sidequest/results/import': { status: 400, json: { ...envelope('VALIDATION_FAILED', 'The file is missing required columns: External Handle.'), reason: 'MISSING_COLUMNS' } },
    }, 'Upload results')
    const select = await screen.findByLabelText('Lab session')
    // The select renders before the sessions arrive: wait for the option, or a slow runner selects too early.
    await waitFor(() => expect(within(select).getByRole('option', { name: new RegExp(SESSION.label) })).toBeInTheDocument())
    await user.selectOptions(select, SESSION.ref)
    await user.upload(screen.getByLabelText(/Result workbook/), new File(['PK'], 'r.xlsx'))
    await user.click(screen.getByRole('button', { name: 'Upload' }))
    expect(await screen.findByText(/missing required columns: External Handle/)).toBeInTheDocument()
  })

  it('keeps Upload disabled until a session and a file are chosen', async () => {
    await openAt('/sidequest/results/upload', 'VOLUNTEER', { 'GET /api/staff/sidequest/sessions': ok({ results: [SESSION] }) }, 'Upload results')
    expect(screen.getByRole('button', { name: 'Upload' })).toBeDisabled()
  })
})

describe('stored result files', () => {
  it('lists files with a download link and no inline rendering', async () => {
    await openAt('/sidequest/results', 'SIDEQUEST_MANAGER', {
      'GET /api/staff/sidequest/results': ok({ results: [FILE], limitation_notice: LIMITATION_NOTICE }),
    }, 'Result files')
    const link = await screen.findByRole('link', { name: 'Download RF-ABCD2345' })
    expect(link).toHaveAttribute('href', '/api/staff/sidequest/results/RF-ABCD2345/download')
    expect(link).toHaveAttribute('download')
    expect(screen.getByRole('link', { name: 'Unmatched rows' })).toBeInTheDocument()
  })

  it('a Volunteer is told they may upload but not read stored files', async () => {
    await openAt('/sidequest/results', 'VOLUNTEER', {}, 'Result files')
    expect(screen.getByText(/may upload results but not read stored files/)).toBeInTheDocument()
  })

  it('shows one file report', async () => {
    await openAt('/sidequest/results/file/RF-ABCD2345', 'ADMIN', {
      'GET /api/staff/sidequest/results/RF-ABCD2345': ok({ result_file: FILE, replayed: false, rows: ROWS, limitation_notice: LIMITATION_NOTICE }),
    }, 'Result file')
    expect(screen.getByRole('note')).toHaveTextContent(LIMITATION_NOTICE)
    expect(await screen.findByRole('table', { name: 'Rows of the uploaded file' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Download the raw file' })).toBeInTheDocument()
  })

  it('gates one file report on VIEW_RESULT_FILES before requesting it', async () => {
    const { calls } = await openAt('/sidequest/results/file/RF-ABCD2345', 'VOLUNTEER', {}, 'Result file')
    expect(screen.getByText(/may upload results but not read stored files/)).toBeInTheDocument()
    expect(calls.some((c) => c.path.startsWith('/api/staff/sidequest/results'))).toBe(false)
  })

  it('does not ask the server about a malformed reference', async () => {
    await openAt('/sidequest/results/file/not-a-ref', 'ADMIN', {}, 'Result file')
    expect(screen.getByText('There is no such result file.')).toBeInTheDocument()
  })
})

describe('unmatched rows', () => {
  const unmatched = { ...ROWS[1], handle: 'fake_handle', attempt_number: 1, tier: 'EASY', accuracy: '97.50', time_taken_ms: 61250, session_ref: SESSION.ref, result_file_ref: FILE.ref }
  const open = { ref: 'AT-ABCD2345', attempt_number: 1, tier: 'EASY', terminal: 'LAB-A-01', state: 'RESULT_PENDING', started_at: '2027-02-01T10:00:00+05:30' }

  it('binds a row to an open attempt with a reason', async () => {
    const { user, calls } = await openAt('/sidequest/results/unmatched', 'SIDEQUEST_MANAGER', {
      'GET /api/staff/sidequest/results/unmatched': ok({ results: [unmatched], open_attempts: { [SESSION.ref]: [open] } }),
      'POST /api/staff/sidequest/results/rows/2/bind': ok({ row: { ...ROWS[1], outcome: 'REVIEW_REQUIRED', bound: true }, attempt: { ref: open.ref, state: 'UNDER_REVIEW' } }),
    }, 'Unmatched rows')
    expect(await screen.findByText('fake_handle')).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('Attempt for row 3'), open.ref)
    await user.click(screen.getByRole('button', { name: 'Bind row 3' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByRole('textbox', { name: /reason/i }), 'Typed another handle')
    await user.click(within(dialog).getByRole('button', { name: 'Bind' }))
    await waitFor(() => expect(calls.some((c) => c.path === '/api/staff/sidequest/results/rows/2/bind')).toBe(true))
    expect(calls.find((c) => c.path === '/api/staff/sidequest/results/rows/2/bind')?.body).toEqual({ attempt: open.ref, reason: 'Typed another handle' })
  })

  it('an Event Coordinator may see the queue but not bind', async () => {
    await openAt('/sidequest/results/unmatched', 'EVENT_COORDINATOR', {
      'GET /api/staff/sidequest/results/unmatched': ok({ results: [unmatched], open_attempts: {} }),
    }, 'Unmatched rows')
    expect(await screen.findByText('A SideQuest Manager binds rows.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Bind row/ })).toBeNull()
  })

  it('shows an empty queue', async () => {
    await openAt('/sidequest/results/unmatched', 'ADMIN', { 'GET /api/staff/sidequest/results/unmatched': ok({ results: [], open_attempts: {} }) }, 'Unmatched rows')
    expect(await screen.findByText('No row waits to be matched.')).toBeInTheDocument()
  })
})

describe('the SideQuest home', () => {
  it('offers each role only the result screens it holds a capability for', async () => {
    await openAt('/sidequest', 'VOLUNTEER', {}, 'SideQuest')
    expect(screen.getByRole('link', { name: 'Upload results' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Result files' })).toBeNull()
    expect(screen.queryByRole('link', { name: 'Unmatched rows' })).toBeNull()
  })
})
