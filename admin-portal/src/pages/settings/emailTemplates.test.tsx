import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { TemplateDetail, TemplateSummary, TemplateVersion } from '../../api/emailTemplates'
import type { Role } from '../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler, Reply } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const page = (rows: unknown[]): Reply => ({ json: { ok: true, count: rows.length, next: null, previous: null, results: rows } })

const summary = (over: Partial<TemplateSummary> = {}): TemplateSummary => ({
  key: 'signup_otp',
  label: 'Signup code',
  trigger: 'Participant signup',
  kind: 'CREDENTIAL',
  version: 0,
  source: 'BUILT_IN',
  valid: true,
  changed_at: null,
  changed_by: null,
  ...over,
})

function detail(over: Partial<TemplateDetail> = {}, current: Partial<TemplateDetail['current']> = {}): TemplateDetail {
  return {
    key: 'signup_otp',
    label: 'Signup code',
    trigger: 'Participant signup',
    kind: 'CREDENTIAL',
    placeholders: [
      { name: 'greeting', description: 'Hello line.', required: false, in_subject: false },
      { name: 'name', description: 'Applicant name.', required: false, in_subject: true },
      { name: 'code', description: 'The one-time code.', required: true, in_subject: false },
    ],
    rules: ['The code appears exactly once, in the body.', 'No links are allowed.'],
    built_in: { subject: 'Built-in subject', body: 'Built-in body {{ code }}' },
    current: { version: 2, source: 'ADMIN', subject: 'Subject {{ name }}', body: 'Body {{ code }}', valid: true, problems: {}, changed_at: '2026-12-08T10:00:00+05:30', changed_by: { id: 1, full_name: 'Test Admin' }, reason: 'earlier', ...current },
    ...over,
  }
}
const one = (d: TemplateDetail): Reply => ({ json: { ok: true, template: d } })

const version = (n: number, over: Partial<TemplateVersion> = {}): TemplateVersion => ({
  version: n,
  uses_default: false,
  subject: `Old subject ${n}`,
  body: `Old body ${n}`,
  reason: `reason ${n}`,
  changed_by: { id: 1, full_name: 'Test Admin' },
  created_at: '2026-12-08T10:00:00+05:30',
  ...over,
})

const DETAIL = 'GET /api/admin/email-templates/signup_otp'
const VERSIONS = 'GET /api/admin/email-templates/signup_otp/versions?page=1&page_size=10'

async function openEditor(routes: Record<string, Handler>, d = detail()) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': meAs('ADMIN'), [DETAIL]: one(d), [VERSIONS]: page([version(2), version(1)]), ...routes })
  const user = userEvent.setup()
  renderApp('/settings/email-templates/signup_otp')
  await screen.findByRole('button', { name: 'Save template' })
  return { ...fetch, user }
}

// user-event treats "{{" as an escape, so text with placeholders is set with a change event.
const retype = (_user: ReturnType<typeof userEvent.setup>, label: string, text: string) => {
  fireEvent.change(screen.getByLabelText(label), { target: { value: text } })
}

describe('access', () => {
  it.each(['EVENT_COORDINATOR', 'COIN_MANAGER', 'VOLUNTEER'] as Role[])('%s sees "No access" on the list and the editor, and no request is made', async (role) => {
    const fetch = installFetch({ 'GET /api/auth/me': meAs(role) })
    renderApp('/settings/email-templates')
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    expect(fetch.calls.filter((c) => c.path.includes('email-templates'))).toHaveLength(0)
    const second = installFetch({ 'GET /api/auth/me': meAs(role) })
    renderApp('/settings/email-templates/signup_otp')
    await waitFor(() => expect(screen.getAllByRole('heading', { name: 'No access' }).length).toBeGreaterThan(0))
    expect(second.calls.filter((c) => c.path.includes('email-templates'))).toHaveLength(0)
  })
})

describe('list', () => {
  it('shows badges, versions and the invalid badge, and links to the editor', async () => {
    setCsrfCookie('tok')
    installFetch({
      'GET /api/auth/me': meAs('ADMIN'),
      'GET /api/admin/email-templates?page=1&page_size=25': page([
        summary(),
        summary({ key: 'password_changed', label: 'Password changed', kind: 'SECURITY', version: 3, source: 'ADMIN', valid: false, changed_at: '2026-12-08T10:00:00+05:30', changed_by: { id: 1, full_name: 'Test Admin' } }),
        summary({ key: 'external_approved', label: 'Approved', kind: 'NOTICE' }),
      ]),
    })
    renderApp('/settings/email-templates')
    const table = await screen.findByRole('table', { name: 'Email templates' })
    expect(within(table).getByText('Credential')).toBeInTheDocument()
    expect(within(table).getByText('Security')).toBeInTheDocument()
    expect(within(table).getByText('Version 3')).toBeInTheDocument()
    expect(within(table).getAllByText('Built-in')).toHaveLength(2)
    expect(within(table).getByText('Invalid: built-in in use')).toBeInTheDocument()
    expect(within(table).getByRole('link', { name: 'Signup code' })).toHaveAttribute('href', '/settings/email-templates/signup_otp')
    expect(screen.getByRole('link', { name: 'Email templates' })).toBeInTheDocument()
  })
})

describe('editor', () => {
  it('shows the kind badge, the rules, the placeholder marks and the queued-emails note', async () => {
    await openEditor({})
    expect(screen.getByText('Credential')).toBeInTheDocument()
    expect(screen.getByText('The code appears exactly once, in the body.')).toBeInTheDocument()
    expect(screen.getByText('No links are allowed.')).toBeInTheDocument()
    expect(screen.getByText(/Required in the body\./)).toBeInTheDocument()
    expect(screen.getByText(/Allowed in the subject\./)).toBeInTheDocument()
    expect(screen.getByText('Applies to every email sent from now on, including queued ones.')).toBeInTheDocument()
    expect(screen.getByLabelText('Reason')).toHaveAccessibleDescription(/No personal data or credentials/)
  })

  it('shows the Security badge and its own rules', async () => {
    await openEditor({}, detail({ kind: 'SECURITY', rules: ['The time must stay in the body.', 'No links, domains or addresses.'] }))
    expect(screen.getByText('Security')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: /Rules for security emails/ })).toBeInTheDocument()
    expect(screen.getByText('No links, domains or addresses.')).toBeInTheDocument()
  })

  it('shows the invalid badge and the problems when the saved text fails the checks', async () => {
    // The API sends `problems` keyed by field (`template_versions.problems_of`), as `errors` are.
    await openEditor({}, detail({}, { valid: false, problems: { body: 'A placeholder is unknown.' } }))
    expect(screen.getByText('Invalid: built-in in use')).toBeInTheDocument()
    expect(screen.getByText('Body: A placeholder is unknown.')).toBeInTheDocument()
  })

  it('sends the exact PUT body with the loaded version, and shows the new version', async () => {
    const saved = detail({}, { version: 3, subject: 'New subject', body: 'New body {{ code }}' })
    const { user, calls } = await openEditor({ 'PUT /api/admin/email-templates/signup_otp': one(saved) })
    retype(user, 'Subject', 'New subject')
    retype(user, 'Body', 'New body {{ code }}')
    await user.type(screen.getByLabelText('Reason'), '  fix wording  ')
    await user.click(screen.getByRole('button', { name: 'Save template' }))
    expect(await screen.findByText('Template saved. Now at version 3.')).toBeInTheDocument()
    const put = calls.find((c) => c.method === 'PUT')
    expect(put?.body).toEqual({ version: 2, subject: 'New subject', body: 'New body {{ code }}', reason: 'fix wording' })
    expect(Object.keys(put?.body as object).sort()).toEqual(['body', 'reason', 'subject', 'version'])
    expect(put?.headers.get('X-CSRFToken')).toBe('tok')
    expect(put?.credentials).toBe('same-origin')
    expect(screen.getByText(/Saving creates version 4/)).toBeInTheDocument()
  })

  it('requires a reason before any save request', async () => {
    const { user, calls } = await openEditor({})
    await user.click(screen.getByRole('button', { name: 'Save template' }))
    expect(screen.getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
    expect(calls.some((c) => c.method === 'PUT')).toBe(false)
  })

  it('maps field errors from a save to the subject, body and reason fields', async () => {
    const { user } = await openEditor({
      'PUT /api/admin/email-templates/signup_otp': { status: 400, json: envelope('VALIDATION_FAILED', 'Check the fields.', { subject: 'Subject is too long.', body: 'The code must appear once.', reason: 'Reason is too long.' }) },
    })
    await user.type(screen.getByLabelText('Reason'), 'why')
    await user.click(screen.getByRole('button', { name: 'Save template' }))
    await waitFor(() => expect(screen.getByLabelText('Subject')).toHaveAccessibleDescription(/Subject is too long\./))
    expect(screen.getByLabelText('Body')).toHaveAccessibleDescription(/The code must appear once\./)
    expect(screen.getByLabelText('Reason')).toHaveAccessibleDescription(/Reason is too long\./)
    expect(screen.getByLabelText('Subject')).toHaveAttribute('aria-invalid', 'true')
  })

  it('on 409 reloads the current text, keeps the edits and shows the conflict notice', async () => {
    let gets = 0
    const fresh = detail({}, { version: 3, subject: 'Their subject', body: 'Their body {{ code }}' })
    const { user, calls } = await openEditor({
      [DETAIL]: (): Reply => (++gets === 1 ? one(detail()) : one(fresh)),
      'PUT /api/admin/email-templates/signup_otp': { status: 409, json: envelope('VALIDATION_FAILED', 'Changed by someone else.', { version: 'The template changed.' }) },
    })
    retype(user, 'Subject', 'My subject')
    await user.type(screen.getByLabelText('Reason'), 'mine')
    await user.click(screen.getByRole('button', { name: 'Save template' }))
    const alert = await screen.findByText(/Changed by someone else\. The current values were reloaded and your edits are kept/)
    expect(alert).toHaveTextContent('Fields that differ: Subject, Body.')
    expect(screen.getByLabelText('Subject')).toHaveValue('My subject') // edited: kept
    expect(screen.getByLabelText('Body')).toHaveValue('Their body {{ code }}') // untouched: adopts the fresh text
    expect(screen.getByText(/Saving creates version 4/)).toBeInTheDocument()
    // The next save carries the reloaded version.
    calls.length = 0
    await user.click(screen.getByRole('button', { name: 'Save template' }))
    await waitFor(() => expect(calls.find((c) => c.method === 'PUT')?.body).toMatchObject({ version: 3, subject: 'My subject' }))
  })

  it('on a reset 409 rebases like a save: edits kept, fresh text adopted, notice shown, next save current', async () => {
    // Implementation review H L-3: a reset's 409 must not leave stale text that the next save would write
    // over the other Admin's newer version.
    let gets = 0
    const fresh = detail({}, { version: 3, subject: 'Their subject', body: 'Their body {{ code }}' })
    const { user, calls } = await openEditor({
      [DETAIL]: (): Reply => (++gets === 1 ? one(detail()) : one(fresh)),
      'POST /api/admin/email-templates/signup_otp/reset': { status: 409, json: envelope('VALIDATION_FAILED', 'Changed by someone else.', { version: 'The template changed.' }) },
      'PUT /api/admin/email-templates/signup_otp': one(detail({}, { version: 4, subject: 'My subject', body: 'Their body {{ code }}' })),
    })
    retype(user, 'Subject', 'My subject')
    await user.click(screen.getByRole('button', { name: 'Reset to built-in' }))
    const dialog = await screen.findByRole('dialog', { name: 'Reset to built-in' })
    await user.type(within(dialog).getByLabelText('Reason'), 'back')
    await user.click(within(dialog).getByRole('button', { name: 'Reset' }))
    await screen.findByText(/Fields that differ: Subject, Body\./)
    expect(screen.getByLabelText('Subject')).toHaveValue('My subject') // edited: kept
    expect(screen.getByLabelText('Body')).toHaveValue('Their body {{ code }}') // untouched: adopts the fresh text
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await user.type(screen.getByLabelText('Reason'), 'mine')
    calls.length = 0
    await user.click(screen.getByRole('button', { name: 'Save template' }))
    await waitFor(() => expect(calls.find((c) => c.method === 'PUT')?.body).toMatchObject({ version: 3, subject: 'My subject' }))
  })

  it('previews as plain text: <b>x</b> shows literally', async () => {
    const { user, calls } = await openEditor({
      'POST /api/admin/email-templates/signup_otp/preview': { json: { ok: true, preview: { subject: 'Hi <b>x</b>', body: 'Code 000000 <b>x</b>' } } },
    })
    await user.click(screen.getByRole('button', { name: 'Preview' }))
    const body = await screen.findByTestId('preview-body')
    expect(body.tagName).toBe('PRE')
    expect(body.textContent).toBe('Code 000000 <b>x</b>')
    expect(body.querySelector('b')).toBeNull()
    expect(screen.getByTestId('preview-subject').textContent).toBe('Hi <b>x</b>')
    expect(calls.find((c) => c.path.endsWith('/preview'))?.body).toEqual({ subject: 'Subject {{ name }}', body: 'Body {{ code }}' })
  })

  it('maps preview field errors to the subject and body fields', async () => {
    const { user } = await openEditor({
      'POST /api/admin/email-templates/signup_otp/preview': { status: 400, json: envelope('VALIDATION_FAILED', 'Check the fields.', { subject: 'Only name is allowed here.', body: 'Link found.' }) },
    })
    await user.click(screen.getByRole('button', { name: 'Preview' }))
    await waitFor(() => expect(screen.getByLabelText('Subject')).toHaveAccessibleDescription(/Only name is allowed here\./))
    expect(screen.getByLabelText('Body')).toHaveAccessibleDescription(/Link found\./)
    expect(screen.queryByTestId('preview-body')).not.toBeInTheDocument()
  })

  it('reset requires a reason, then posts version and reason and loads the built-in text', async () => {
    const reset = detail({}, { version: 3, source: 'RESET', subject: 'Built-in subject', body: 'Built-in body {{ code }}' })
    const { user, calls } = await openEditor({ 'POST /api/admin/email-templates/signup_otp/reset': one(reset) })
    await user.click(screen.getByRole('button', { name: 'Reset to built-in' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Reset' }))
    expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    await user.type(within(dialog).getByLabelText('Reason'), 'back to default')
    await user.click(within(dialog).getByRole('button', { name: 'Reset' }))
    expect(await screen.findByText('Reset to the built-in text.')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ version: 2, reason: 'back to default' })
    expect(screen.getByLabelText('Subject')).toHaveValue('Built-in subject')
  })

  it('loads a history version into the editor without saving', async () => {
    const { user, calls } = await openEditor({})
    await user.click(await screen.findByRole('button', { name: 'Load version 1 into editor' }))
    expect(screen.getByLabelText('Subject')).toHaveValue('Old subject 1')
    expect(screen.getByLabelText('Body')).toHaveValue('Old body 1')
    expect(calls.some((c) => c.method === 'PUT')).toBe(false)
  })
})
