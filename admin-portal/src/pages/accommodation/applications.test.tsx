import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useNavigate } from 'react-router'
import { App } from '../../App'
import { AuthProvider } from '../../auth/AuthProvider'
import { describe, expect, it } from 'vitest'
import type { Role } from '../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Reply } from '../../test/fetchMock'
import { renderApp } from '../../test/render'
import { fakeDetail, fakeRow, fakeSettings } from './fixtures'
import { CAPACITY, list, meAs, open, PAGE1, SETTINGS } from './testkit'

describe('navigation', () => {
  it('shows the Accommodation link to the Admin', async () => {
    await open('/accommodation/applications', { [PAGE1]: list([], { capacity: CAPACITY }) }, 'Booking applications')
    const nav = await screen.findByRole('navigation', { name: 'Main' })
    expect(within(nav).getByRole('link', { name: 'Accommodation' })).toHaveAttribute('href', '/accommodation')
  })

  it.each(['COIN_MANAGER', 'SIDEQUEST_MANAGER', 'EVENT_COORDINATOR', 'VOLUNTEER', 'VENDOR'] as Role[])('%s has no link and gets no access, and no request is made', async (role) => {
    const { calls } = installFetch({ 'GET /api/auth/me': meAs(role) })
    renderApp('/accommodation/applications')
    await screen.findByRole('heading', { level: 1, name: 'No access' })
    expect(screen.queryByRole('link', { name: 'Accommodation' })).not.toBeInTheDocument()
    expect(calls.filter((c) => c.path.includes('/admin/accommodation'))).toEqual([])
  })

  it.each(['/accommodation', '/accommodation/requests', '/accommodation/applications', '/accommodation/cash', '/accommodation/settings', '/accommodation/gender-options', '/accommodation/applications/AC-ABCDEFGH'])('the sub-page %s is gated too', async (path) => {
    const { calls } = installFetch({ 'GET /api/auth/me': meAs('EVENT_COORDINATOR') })
    renderApp(path)
    await screen.findByRole('heading', { level: 1, name: 'No access' })
    expect(calls.filter((c) => c.path.includes('/admin/accommodation'))).toEqual([])
  })
})

describe('section landing page and sub-navigation', () => {
  it('lists the sub-pages, with one Accommodation item in the main navigation', async () => {
    // Slice 4.13b (integration): the landing page carries the warden export panel, which reads the last exports.
    await open('/accommodation', { 'GET /api/admin/audit?action=accommodation.warden_exported&page=1&page_size=10': { json: { ok: true, count: 0, next: null, previous: null, results: [] } } }, 'Accommodation')
    const main = screen.getByRole('navigation', { name: 'Main' })
    expect(within(main).getAllByRole('link', { name: /Accommodation|Hostel requests/ }).map((a) => a.textContent)).toEqual(['Accommodation'])
    const sub = screen.getByRole('navigation', { name: 'Accommodation sections' })
    expect(within(sub).getAllByRole('link').map((a) => [a.textContent, a.getAttribute('href')])).toEqual([
      ['Overview', '/accommodation'],
      ['Hostel requests', '/accommodation/requests'],
      ['Booking applications', '/accommodation/applications'],
      ['Cash records', '/accommodation/cash'],
      ['Settings', '/accommodation/settings'],
      ['Gender options', '/accommodation/gender-options'],
      ['Emergency lookup', '/accommodation/welfare'],
    ])
  })

  it('serves the hostel requests page at /accommodation/requests with the section navigation', async () => {
    await open(
      '/accommodation/requests',
      {
        'GET /api/admin/accommodation/summary': { json: { ok: true, total: 0, by_status: { PENDING: 0, APPROVED: 0, WAITLISTED: 0, REJECTED: 0 }, by_gender: { MALE: 0, FEMALE: 0 }, by_room_type: { AC: 0, NON_AC: 0 } } },
        'GET /api/admin/accommodation/requests?page=1&page_size=25': list([]),
      },
      'Hostel requests',
    )
    expect(screen.getByRole('navigation', { name: 'Accommodation sections' })).toBeInTheDocument()
  })
})

describe('applications list', () => {
  const rows = [fakeRow('AC-AAAAAAAA'), fakeRow('AC-BBBBBBBB', { state: 'EXPIRED', applicant: { id: 9, full_name: 'Ravi Das', unique_user_id: null } })]

  it('renders rows and the capacity summary, with no gender column', async () => {
    await open('/accommodation/applications', { [PAGE1]: list(rows, { capacity: CAPACITY }) }, 'Booking applications')
    const table = await screen.findByRole('table', { name: 'Accommodation applications' })
    expect(within(table).getByRole('link', { name: 'AC-AAAAAAAA' })).toHaveAttribute('href', '/accommodation/applications/AC-AAAAAAAA')
    expect(within(table).getByText('Asha Rao (TF26-ASHA-0001)')).toBeInTheDocument()
    expect(within(table).getByText('Expired')).toBeInTheDocument()
    expect(within(table).queryByRole('columnheader', { name: /gender/i })).not.toBeInTheDocument()
    const capacity = screen.getByRole('region', { name: 'Capacity' })
    expect(within(capacity).getByText('Booked').nextElementSibling).toHaveTextContent('30')
    expect(within(capacity).getByText('Waiting').nextElementSibling).toHaveTextContent('12')
    expect(within(capacity).getByText('Free').nextElementSibling).toHaveTextContent('58')
  })

  it('falls back to the settings route for the summary when the list has none', async () => {
    await open('/accommodation/applications', { [PAGE1]: list(rows), [SETTINGS]: { json: { ok: true, settings: fakeSettings() } } }, 'Booking applications')
    const capacity = await screen.findByRole('region', { name: 'Capacity' })
    expect(await within(capacity).findByText('Waiting')).toBeInTheDocument()
    expect(within(capacity).getByText('Free').nextElementSibling).toHaveTextContent('88')
  })

  it('reads the settings fallback once, not on every page change', async () => {
    const many = Array.from({ length: 3 }, (_, i) => fakeRow(`AC-AAAAAAA${i}`))
    const { user, calls } = await open(
      '/accommodation/applications',
      {
        [PAGE1]: { json: { ok: true, count: 40, next: 'x', previous: null, results: many } },
        'GET /api/admin/accommodation/applications?page=2&page_size=25': list([rows[0]]),
        [SETTINGS]: { json: { ok: true, settings: fakeSettings() } },
      },
      'Booking applications',
    )
    await screen.findByRole('region', { name: 'Capacity' })
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await waitFor(() => expect(calls.some((c) => c.path.includes('page=2'))).toBe(true))
    await screen.findByText('AC-AAAAAAAA')
    expect(calls.filter((c) => c.path.endsWith('/admin/accommodation/settings'))).toHaveLength(1)
  })

  it('searches and filters with exact query parameters', async () => {
    const url = `${PAGE1}&q=TF26-ASHA-0001&state=PAID`
    const { user, calls } = await open('/accommodation/applications', { [PAGE1]: list(rows, { capacity: CAPACITY }), [url]: list([rows[0]], { capacity: CAPACITY }) }, 'Booking applications')
    await screen.findByRole('table')
    await user.type(screen.getByLabelText('Search'), '  TF26-ASHA-0001 ')
    await user.selectOptions(screen.getByLabelText('Application state'), 'PAID')
    await user.click(screen.getByRole('button', { name: 'Search' }))
    await waitFor(() => expect(calls.map((c) => c.path)).toContain(url.slice(4)))
    await waitFor(() => expect(within(screen.getByRole('table')).getAllByRole('row')).toHaveLength(2))
    expect(calls.every((c) => c.method === 'GET')).toBe(true)
  })

  it('pages with Next', async () => {
    const many = Array.from({ length: 3 }, (_, i) => fakeRow(`AC-AAAAAAA${i}`))
    const { user, calls } = await open(
      '/accommodation/applications',
      {
        [PAGE1]: { json: { ok: true, count: 40, next: 'x', previous: null, results: many, capacity: CAPACITY } },
        'GET /api/admin/accommodation/applications?page=2&page_size=25': list([rows[0]], { capacity: CAPACITY }),
      },
      'Booking applications',
    )
    await screen.findByRole('table')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await waitFor(() => expect(calls.some((c) => c.path.includes('page=2'))).toBe(true))
  })

  it('has an empty state', async () => {
    await open('/accommodation/applications', { [PAGE1]: list([], { capacity: CAPACITY }) }, 'Booking applications')
    expect(await screen.findByText('No applications match.')).toBeInTheDocument()
  })

  it('shows a 403 from the server without a retry button', async () => {
    await open(
      '/accommodation/applications',
      { [PAGE1]: { status: 403, json: envelope('FORBIDDEN', 'You do not have access to this.') }, [SETTINGS]: { status: 403, json: envelope('FORBIDDEN', 'No.') } },
      'Booking applications',
    )
    expect(await screen.findByText('You do not have access to this.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
  })
})

describe('application detail', () => {
  const REF = 'AC-ABCDEFGH'
  const URL = `GET /api/admin/accommodation/applications/${REF}`
  const REJECT = `POST /api/admin/accommodation/applications/${REF}/reject`
  const detail = (over = {}): Reply => ({ json: { ok: true, application: fakeDetail(REF, over) } })
  const HEAD = `Application ${REF}`
  const PATH = `/accommodation/applications/${REF}`

  it('shows every person, dates, amounts, payments, history and the gender', async () => {
    await open(PATH, { [URL]: detail() }, HEAD)
    expect(await screen.findByText('Bela Nair')).toBeInTheDocument()
    expect(screen.getAllByText('Test group one').length).toBeGreaterThan(0)
    expect(screen.getByText('70012345678')).toBeInTheDocument()
    expect(screen.getByText('2027-02-05 to 2027-02-08')).toBeInTheDocument()
    expect(screen.getByText(/PY-AAAA1111: SUCCESS/)).toBeInTheDocument()
    expect(screen.getAllByText('₹3,000').length).toBeGreaterThan(0)
    const history = screen.getByRole('heading', { name: 'State history' }).nextElementSibling as HTMLElement
    expect(within(history).getAllByRole('listitem').map((li) => li.textContent?.split(':')[0])).toEqual(['Submitted', 'Paid'])
    expect(screen.getByRole('button', { name: 'View ID document of Asha Rao' })).toBeInTheDocument()
  })

  it('says when the ID document is no longer available', async () => {
    const base = fakeDetail(REF)
    const people = [{ ...base.people[0]!, id_document: { available: false } }]
    await open(PATH, { [URL]: detail({ people }) }, HEAD)
    expect(await screen.findByText('Not available')).toBeInTheDocument()
  })

  it('rejects with a mandatory reason: nothing is sent without one, the request is exact, the page reloads', async () => {
    let rejected = false
    const { user, calls } = await open(
      PATH,
      {
        [URL]: (): Reply => (rejected ? detail({ state: 'REJECTED', rejection: { reason: 'Documents do not match', by: 'Test Admin', at: '2027-01-21T09:00:00+05:30' } }) : detail()),
        [REJECT]: (): Reply => {
          rejected = true
          return { json: { ok: true } }
        },
      },
      HEAD,
    )
    await user.click(await screen.findByRole('button', { name: 'Reject application' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(/Do not write a person.s gender in the reason/)).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Reject application' }))
    expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    await user.type(within(dialog).getByLabelText('Reason'), '  Documents do not match ')
    await user.click(within(dialog).getByRole('button', { name: 'Reject application' }))
    expect(await screen.findByText('Application rejected.')).toBeInTheDocument()
    const post = calls.find((c) => c.method === 'POST')
    expect(post?.body).toEqual({ reason: 'Documents do not match' })
    expect(post?.headers.get('X-CSRFToken')).toBe('tok')
    expect(post?.headers.get('Content-Type')).toBe('application/json')
    expect(post?.credentials).toBe('same-origin')
    expect(await screen.findByText(/Documents do not match \(by Test Admin/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Reject application' })).not.toBeInTheDocument()
  })

  it('hints against a reason that talks about payments, with no request', async () => {
    const { user, calls } = await open(PATH, { [URL]: detail() }, HEAD)
    await user.click(await screen.findByRole('button', { name: 'Reject application' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Reason'), 'will give the money back')
    await user.click(within(dialog).getByRole('button', { name: 'Reject application' }))
    expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/Do not discuss payments/)
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('shows a server field error on the reason', async () => {
    const { user } = await open(PATH, { [URL]: detail(), [REJECT]: { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { reason: 'This reason is not allowed.' }) } }, HEAD)
    await user.click(await screen.findByRole('button', { name: 'Reject application' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Reason'), 'x')
    await user.click(within(dialog).getByRole('button', { name: 'Reject application' }))
    await waitFor(() => expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/This reason is not allowed\./))
  })

  it('shows a 409 state conflict in the dialog', async () => {
    const { user } = await open(
      PATH,
      { [URL]: detail(), [REJECT]: { status: 409, json: envelope('VALIDATION_FAILED', 'Invalid.', { state: 'This application can no longer be rejected.' }) } },
      HEAD,
    )
    await user.click(await screen.findByRole('button', { name: 'Reject application' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Reason'), 'grounds')
    await user.click(within(dialog).getByRole('button', { name: 'Reject application' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('This application can no longer be rejected.')
  })

  it.each(['SUBMITTED', 'PENDING_PAYMENT', 'REJECTED', 'EXPIRED', 'COMPLETED'])('offers neither confirm nor reject in state %s', async (state) => {
    await open(PATH, { [URL]: detail({ state }) }, HEAD)
    await screen.findByText('Bela Nair')
    expect(screen.queryByRole('button', { name: /^(Reject|Confirm) application$/ })).not.toBeInTheDocument()
  })

  it('confirms a PAID application with an empty body', async () => {
    const { user, calls } = await open(PATH, { [URL]: detail(), [`POST /api/admin/accommodation/applications/${REF}/confirm`]: { json: { ok: true } } }, HEAD)
    await user.click(await screen.findByRole('button', { name: 'Confirm application' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Confirm application' }))
    await screen.findByText('Application confirmed.')
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({})
  })

  it('confirms or rejects an application with no amount while it awaits review, and shows no money', async () => {
    await open(PATH, { [URL]: detail({ state: 'SUBMITTED', total_paise: null, charge_per_person_paise: null, payments: [], paid_at: null }) }, HEAD)
    expect(await screen.findByRole('button', { name: 'Confirm application' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Reject application' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Payments' })).not.toBeInTheDocument()
    expect(screen.queryByText('Total amount')).not.toBeInTheDocument()
    expect(screen.queryByText(/\u20B9/)).not.toBeInTheDocument()
  })

  it('offers reject but not confirm for a CONFIRMED application', async () => {
    await open(PATH, { [URL]: detail({ state: 'CONFIRMED', confirmed_at: '2027-01-21T09:00:00+05:30' }) }, HEAD)
    expect(await screen.findByRole('button', { name: 'Reject application' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Confirm application' })).not.toBeInTheDocument()
  })

  // Asks for the welfare information the way the screen requires: a purpose, a note, then Show.
  async function reveal(user: ReturnType<typeof userEvent.setup>, purpose = 'EMERGENCY', note = 'Student unwell') {
    await user.click(await screen.findByRole('button', { name: 'Show welfare information' }))
    await user.selectOptions(screen.getByLabelText('Purpose'), purpose)
    if (note !== '') await user.type(screen.getByLabelText('Note (optional)'), note)
    await user.click(screen.getByRole('button', { name: 'Show' }))
  }

  describe('welfare information', () => {
    it('asks for a purpose before anything is requested, says the view is logged, and sends purpose and note', async () => {
      const { user, calls } = await open(PATH, { [URL]: detail(), [WELFARE]: { json: body } }, HEAD)
      await user.click(await screen.findByRole('button', { name: 'Show welfare information' }))
      expect(screen.getByText(/recorded in the audit log: who looked/)).toBeInTheDocument()
      await user.click(screen.getByRole('button', { name: 'Show' }))
      expect(screen.getByLabelText('Purpose')).toHaveAccessibleDescription(/Choose why you are looking/)
      expect(calls.some((c) => c.path.endsWith('/welfare'))).toBe(false)
      await user.selectOptions(screen.getByLabelText('Purpose'), 'ACCOMMODATION_OPERATIONS')
      await user.type(screen.getByLabelText('Note (optional)'), '  room allocation ')
      await user.click(screen.getByRole('button', { name: 'Show' }))
      await screen.findByText('Asthma, carries an inhaler')
      const post = calls.find((c) => c.path.endsWith('/welfare'))
      expect(post?.body).toEqual({ purpose: 'ACCOMMODATION_OPERATIONS', note: 'room allocation' })
      expect(post?.headers.get('X-CSRFToken')).toBe('tok')
    })

    it('shows a server error on the purpose field', async () => {
      const { user } = await open(PATH, { [URL]: detail(), [WELFARE]: { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { purpose: 'Choose a valid purpose.' }) } }, HEAD)
      await reveal(user)
      await waitFor(() => expect(screen.getByLabelText('Purpose')).toHaveAccessibleDescription(/Choose a valid purpose\./))
    })

    const WELFARE = `POST /api/admin/accommodation/applications/${REF}/welfare`
    const body = { ok: true, welfare: [
      { account_id: 7, medical: { status: 'DECLARED', description: 'Asthma, carries an inhaler' }, accessibility: { status: 'NONE', description: null }, emergency_contact: { name: 'Meera Rao', relationship: 'Mother', phone: '9000000002' } },
      { account_id: 8, medical: { status: 'NONE', description: null }, accessibility: { status: 'DECLARED', description: 'Ground floor room' }, emergency_contact: { name: 'Dev Nair', relationship: 'Father', phone: '9000000003' } },
    ] }

    it('is hidden by default: nothing is requested and nothing is shown', async () => {
      const { calls } = await open(PATH, { [URL]: detail() }, HEAD)
      await screen.findByText('Bela Nair')
      expect(screen.getByRole('button', { name: 'Show welfare information' })).toBeInTheDocument()
      expect(screen.getByText(/every time is recorded in the audit log/)).toBeInTheDocument()
      expect(calls.some((c) => c.path.endsWith('/welfare'))).toBe(false)
      expect(screen.queryByText('Asthma, carries an inhaler')).not.toBeInTheDocument()
    })

    it('shows the data only after the action, then hides and drops it; each show calls the audited endpoint again', async () => {
      const { user, calls } = await open(PATH, { [URL]: detail(), [WELFARE]: { json: body } }, HEAD)
      await reveal(user)
      expect(await screen.findByText('Asthma, carries an inhaler')).toBeInTheDocument()
      expect(screen.getByText('Ground floor room')).toBeInTheDocument()
      expect(screen.getByText('Meera Rao (Mother), 9000000002')).toBeInTheDocument()
      expect(calls.filter((c) => c.path.endsWith('/welfare')).map((c) => c.method)).toEqual(['POST'])
      await user.click(screen.getByRole('button', { name: 'Hide welfare information' }))
      expect(screen.queryByText('Asthma, carries an inhaler')).not.toBeInTheDocument()
      await reveal(user)
      await screen.findByText('Asthma, carries an inhaler')
      expect(calls.filter((c) => c.path.endsWith('/welfare'))).toHaveLength(2)
    })

    it('never writes the data to web storage', async () => {
      const { user } = await open(PATH, { [URL]: detail(), [WELFARE]: { json: body } }, HEAD)
      await reveal(user)
      await screen.findByText('Asthma, carries an inhaler')
      for (const store of [window.localStorage, window.sessionStorage]) {
        expect(JSON.stringify({ ...store })).not.toMatch(/Asthma|9000000002/)
      }
    })

    it('shows a server refusal and offers the action again', async () => {
      const { user } = await open(PATH, { [URL]: detail(), [WELFARE]: { status: 403, json: envelope('FORBIDDEN', 'You do not have access to this.') } }, HEAD)
      await reveal(user)
      expect(await screen.findByText('You do not have access to this.')).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Show' })).toBeInTheDocument()
    })
  })

  it('navigating from application A to B shows B, drops the welfare data of A and targets B', async () => {
    const A = 'AC-AAAAAAAA'
    const B = 'AC-BBBBBBBB'
    const people = [{ ...fakeDetail(B).people[0]!, full_name: 'Ravi Das' }]
    const routes = {
      'GET /api/auth/me': meAs('ADMIN'),
      [`GET /api/admin/accommodation/applications/${A}`]: { json: { ok: true, application: fakeDetail(A) } },
      [`GET /api/admin/accommodation/applications/${B}`]: { json: { ok: true, application: fakeDetail(B, { people, applicant: { id: 9, full_name: 'Ravi Das', unique_user_id: null } }) } },
      [`POST /api/admin/accommodation/applications/${A}/welfare`]: {
        json: { ok: true, welfare: [{ account_id: 7, medical: { status: 'DECLARED', description: 'Only A has this' }, accessibility: { status: 'NONE', description: null }, emergency_contact: { name: 'X', relationship: 'Y', phone: '9000000002' } }] },
      },
      [`POST /api/admin/accommodation/applications/${B}/reject`]: { json: { ok: true } },
    }
    setCsrfCookie('tok')
    const { calls } = installFetch(routes)
    const user = userEvent.setup()
    function Jump() {
      const navigate = useNavigate()
      return (
        <button type="button" onClick={() => navigate(`/accommodation/applications/${B}`)}>
          Jump to B
        </button>
      )
    }
    render(
      <MemoryRouter initialEntries={[`/accommodation/applications/${A}`]}>
        <AuthProvider>
          <App />
          <Jump />
        </AuthProvider>
      </MemoryRouter>,
    )
    await screen.findByRole('heading', { level: 1, name: `Application ${A}` })
    await reveal(user)
    await screen.findByText('Only A has this')
    await user.click(screen.getByRole('button', { name: 'Jump to B' }))
    await screen.findByRole('heading', { level: 1, name: `Application ${B}` })
    expect((await screen.findAllByText('Ravi Das')).length).toBeGreaterThan(0)
    expect(screen.queryByText('Asha Rao')).not.toBeInTheDocument()
    expect(screen.queryByText('Only A has this')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Show welfare information' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Reject application' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Reason'), 'grounds')
    await user.click(within(dialog).getByRole('button', { name: 'Reject application' }))
    await screen.findByText('Application rejected.')
    expect(calls.filter((c) => c.method === 'POST').map((c) => c.path)).toEqual([`/api/admin/accommodation/applications/${A}/welfare`, `/api/admin/accommodation/applications/${B}/reject`])
  })

  it('requests the audited welfare data with cache: no-store, and other reads without a cache setting', async () => {
    const { user, fetchStub } = await open(
      PATH,
      { [URL]: detail(), [`POST /api/admin/accommodation/applications/${REF}/welfare`]: { json: { ok: true, welfare: [] } } },
      HEAD,
    )
    await reveal(user)
    await waitFor(() => expect(fetchStub.mock.calls.some(([u]) => String(u).endsWith('/welfare'))).toBe(true))
    expect((fetchStub.mock.calls.find(([u]) => String(u).endsWith('/welfare'))?.[1] as RequestInit).method).toBe('POST')
    const init = (suffix: string) => fetchStub.mock.calls.find(([u]) => String(u).endsWith(suffix))?.[1] as RequestInit
    expect(init('/welfare').cache).toBe('no-store')
    expect(init(`/applications/${REF}`).cache).toBeUndefined()
  })

  it('shows a 404 as an error', async () => {
    await open(PATH, { [URL]: { status: 404, json: envelope('NOT_FOUND', 'Not found.') } }, HEAD)
    expect(await screen.findByRole('alert')).toBeInTheDocument()
  })
})
