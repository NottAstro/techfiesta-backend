import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { AccountSummary } from './api/accounts'
import type { Role } from './api/types'
import { installFetch, setCsrfCookie } from './test/fetchMock'
import type { Handler, Reply } from './test/fetchMock'
import { fakeAccount } from './test/fixtures'
import { renderApp } from './test/render'

// AUD-06 (WCAG 2.4.3 Focus Order): changing page must not drop keyboard focus onto <body>.
//  - While the next page loads, the table and the pager stay mounted (aria-busy), so the focused Next button
//    survives.
//  - Reaching the last page disables Next and reaching page 1 disables Previous. A disabled button cannot keep
//    focus, so focus moves to the "Page N of M" status text (jsdom has no focus fix-up, so the explicit move is
//    what is asserted).

type User = ReturnType<typeof userEvent.setup>

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const paged = (items: unknown[], count: number): Reply => ({ json: { ok: true, count, next: null, previous: null, results: items } })

const account = (id: number, name: string): AccountSummary => ({
  id,
  name,
  email: `${name.replace(/\s/g, '').toLowerCase()}@example.invalid`,
  phone: null,
  role: 'VOLUNTEER',
  participant_type: 'STAFF',
  state: 'ACTIVE',
  security_state: 'NONE',
  unique_user_id: null,
  created_at: '2026-12-01T00:00:00+00:00',
  is_self: false,
})

const audit = (marker: string) => ({
  audit_id: marker,
  created_at: '2026-12-08T10:00:00+05:30',
  actor: { id: 1, role: 'ADMIN', permission: null },
  participant: null,
  event_ref: null,
  target: null,
  terminal_ref: null,
  action: `audit.${marker}`,
  module: 'identity',
  reason: '',
  previous_status: '',
  new_status: '',
  correlation_id: '11111111-1111-1111-1111-111111111111',
  source_address: '',
  metadata: {},
})

const mine = (marker: string) => ({
  audit_id: marker,
  created_at: '2026-12-08T10:00:00+05:30',
  action: `mine.${marker}`,
  module: 'identity',
  reason: '',
  previous_status: '',
  new_status: '',
})

const applicant = (id: number, name: string) => ({
  id,
  name,
  email: 'ext@example.invalid',
  phone: '9000000000',
  institution: 'Fake Institute',
  city: 'Faketown',
  year: '2',
  program: null,
  state: 'PENDING_APPROVAL',
  submitted_at: '2026-12-01T10:00:00+00:00',
  id_document: null,
})

const grant = (id: number) => ({
  id,
  account_id: 11,
  permission: 'PROCTOR',
  scope: null,
  granted_by: 1,
  granted_at: '2026-12-02T10:00:00+05:30',
  expires_at: id === 90 ? null : '2027-01-01T10:00:00+05:30',
  revoked_by: null,
  revoked_at: null,
  status: 'ACTIVE',
})

interface Case {
  name: string
  path: string
  role: Role
  /** Routes for pages 1 and 2 with `count` rows in total; page 2 may be held back by `gate`. */
  routes: (count: number, gate: Promise<void> | undefined) => Record<string, Handler>
  /** Open the list and return the element that contains it. */
  open: (user: User) => Promise<HTMLElement | Document>
  first: string
  second: string
}

const cases: Case[] = [
  {
    name: 'Accounts',
    path: '/accounts',
    role: 'ADMIN',
    routes: (count, delay) => ({
      'GET /api/admin/accounts?page=1&page_size=25': paged([account(1, 'First Row')], count),
      'GET /api/admin/accounts?page=2&page_size=25': { ...paged([account(2, 'Second Row')], count), delay },
    }),
    open: async () => {
      await screen.findByText('First Row')
      return document
    },
    first: 'First Row',
    second: 'Second Row',
  },
  {
    name: 'Audit log',
    path: '/audit',
    role: 'ADMIN',
    routes: (count, delay) => ({
      'GET /api/admin/audit?page=1&page_size=25': paged([audit('one')], count),
      'GET /api/admin/audit?page=2&page_size=25': { ...paged([audit('two')], count), delay },
    }),
    open: async () => {
      await screen.findByText('audit.one')
      return document
    },
    first: 'audit.one',
    second: 'audit.two',
  },
  {
    name: 'My activity',
    path: '/my-activity',
    role: 'VOLUNTEER',
    routes: (count, delay) => ({
      'GET /api/audit/mine?page=1&page_size=25': paged([mine('one')], count),
      'GET /api/audit/mine?page=2&page_size=25': { ...paged([mine('two')], count), delay },
    }),
    open: async () => {
      await screen.findByText('mine.one')
      return document
    },
    first: 'mine.one',
    second: 'mine.two',
  },
  {
    name: 'External approvals',
    path: '/approvals',
    role: 'ADMIN',
    routes: (count, delay) => ({
      'GET /api/admin/accounts/external?page=1&page_size=25': paged([applicant(5, 'Applicant One')], count),
      'GET /api/admin/accounts/external?page=2&page_size=25': { ...paged([applicant(6, 'Applicant Two')], count), delay },
    }),
    open: async () => {
      await screen.findByText('Applicant One')
      return document
    },
    first: 'Applicant One',
    second: 'Applicant Two',
  },
  {
    name: 'Permission grants (inside the accounts dialog)',
    path: '/accounts',
    role: 'ADMIN',
    routes: (count, delay) => ({
      'GET /api/admin/accounts?page=1&page_size=25': paged([account(11, 'Vera Volunteer')], 1),
      // Page size 10 here, so the same total gives more pages; scale it down to keep 2 or 3 pages.
      'GET /api/admin/accounts/11/grants?page=1&page_size=10': paged([grant(90)], Math.ceil(count / 25) * 10),
      'GET /api/admin/accounts/11/grants?page=2&page_size=10': { ...paged([grant(91)], Math.ceil(count / 25) * 10), delay },
    }),
    open: async (user) => {
      await user.click(await screen.findByRole('button', { name: 'Permissions: Vera Volunteer' }))
      const dialog = await screen.findByRole('dialog', { name: 'Permissions: Vera Volunteer' })
      await within(dialog).findByText('Never')
      return dialog
    },
    first: 'Never',
    second: '1 Jan 2027',
  },
]

async function mount(c: Case, count: number, gate?: Promise<void>) {
  setCsrfCookie('tok')
  installFetch({ 'GET /api/auth/me': meAs(c.role), ...c.routes(count, gate) })
  const user = userEvent.setup()
  renderApp(c.path)
  const root = await c.open(user)
  const scope = within(root instanceof Document ? document.body : root)
  const nav = () => within(scope.getByRole('navigation', { name: 'Pages' }))
  const press = async (name: 'Next' | 'Previous') => {
    const button = nav().getByRole('button', { name })
    button.focus()
    expect(button).toHaveFocus()
    await user.keyboard('{Enter}')
    return button
  }
  return { user, scope, nav, press }
}

describe.each(cases)('$name: focus on a page change (AUD-06)', (c) => {
  it('keeps the table and pager mounted and focus on Next while the next page loads', async () => {
    let release: () => void = () => undefined
    const gate = new Promise<void>((resolve) => {
      release = resolve
    })
    const { scope, nav, press } = await mount(c, 75, gate) // 3 pages: Next stays enabled on page 2
    const next = await press('Next')
    // Page 2 is being held: the old table and pager are still there, marked busy, and focus has not moved.
    expect(scope.getByRole('table')).toHaveAttribute('aria-busy', 'true')
    expect(scope.getByRole('navigation', { name: 'Pages' })).toHaveAttribute('aria-busy', 'true')
    expect(nav().getByRole('status')).toHaveTextContent(/Page 2 of 3/) // role=status: the page change is announced
    expect(next).toBeInTheDocument()
    expect(next).toHaveFocus()
    release()
    await waitFor(() => expect(scope.getByRole('table')).toHaveAttribute('aria-busy', 'false'))
    expect(scope.queryByText(c.first)).not.toBeInTheDocument()
    expect(scope.getByText(/Page 2 of 3/)).toBeInTheDocument()
    expect(next).toHaveFocus()
    expect(document.activeElement).not.toBe(document.body)
  })

  it('moves focus to the "Page N of M" status when Next reaches the last page and Previous reaches page 1', async () => {
    const { scope, nav, press } = await mount(c, 50) // 2 pages
    const status = () => nav().getByRole('status')
    expect(status()).toHaveTextContent(/Page 1 of 2/)
    expect(status()).toHaveAttribute('tabindex', '-1')
    const next = await press('Next')
    await waitFor(() => expect(scope.getByText(/Page 2 of 2/)).toBeInTheDocument())
    expect(next).toBeDisabled()
    expect(document.activeElement).not.toBe(document.body)
    expect(document.activeElement).toBe(status())
    const previous = await press('Previous')
    await waitFor(() => expect(scope.getByText(/Page 1 of 2/)).toBeInTheDocument())
    expect(previous).toBeDisabled()
    expect(document.activeElement).not.toBe(document.body)
    expect(document.activeElement).toBe(status())
    await waitFor(() => expect(scope.getByText(c.first)).toBeInTheDocument())
  })
})
