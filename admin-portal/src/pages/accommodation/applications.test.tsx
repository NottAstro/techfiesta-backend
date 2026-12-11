import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Role } from '../../api/types'
import { envelope, installFetch } from '../../test/fetchMock'
import type { Reply } from '../../test/fetchMock'
import { renderApp } from '../../test/render'
import { fakeDetail, fakeRow, fakeSettings } from './fixtures'
import { CAPACITY, list, meAs, open, PAGE1, SETTINGS } from './testkit'

describe('navigation', () => {
  it('shows the Accommodation link to the Admin', async () => {
    await open('/accommodation', { [PAGE1]: list([], { capacity: CAPACITY }) }, 'Accommodation')
    const nav = await screen.findByRole('navigation', { name: 'Main' })
    expect(within(nav).getByRole('link', { name: 'Accommodation' })).toHaveAttribute('href', '/accommodation')
  })

  it.each(['COIN_MANAGER', 'SIDEQUEST_MANAGER', 'EVENT_COORDINATOR', 'VOLUNTEER', 'VENDOR'] as Role[])('%s has no link and gets no access, and no request is made', async (role) => {
    const { calls } = installFetch({ 'GET /api/auth/me': meAs(role) })
    renderApp('/accommodation')
    await screen.findByRole('heading', { level: 1, name: 'No access' })
    expect(screen.queryByRole('link', { name: 'Accommodation' })).not.toBeInTheDocument()
    expect(calls.filter((c) => c.path.includes('/admin/accommodation'))).toEqual([])
  })

  it.each(['/accommodation/settings', '/accommodation/gender-options', '/accommodation/applications/AC-ABCDEFGH'])('the sub-page %s is gated too', async (path) => {
    const { calls } = installFetch({ 'GET /api/auth/me': meAs('EVENT_COORDINATOR') })
    renderApp(path)
    await screen.findByRole('heading', { level: 1, name: 'No access' })
    expect(calls.filter((c) => c.path.includes('/admin/accommodation'))).toEqual([])
  })
})

describe('applications list', () => {
  const rows = [fakeRow('AC-AAAAAAAA'), fakeRow('AC-BBBBBBBB', { state: 'EXPIRED', applicant: { id: 9, full_name: 'Ravi Das', unique_user_id: null } })]

  it('renders rows and the capacity summary, with no gender column', async () => {
    await open('/accommodation', { [PAGE1]: list(rows, { capacity: CAPACITY }) }, 'Accommodation')
    const table = await screen.findByRole('table', { name: 'Accommodation applications' })
    expect(within(table).getByRole('link', { name: 'AC-AAAAAAAA' })).toHaveAttribute('href', '/accommodation/applications/AC-AAAAAAAA')
    expect(within(table).getByText('Asha Rao (TF26-ASHA-0001)')).toBeInTheDocument()
    expect(within(table).getByText('Expired')).toBeInTheDocument()
    expect(within(table).queryByRole('columnheader', { name: /gender/i })).not.toBeInTheDocument()
    const capacity = screen.getByRole('region', { name: 'Capacity' })
    expect(within(capacity).getByText('Booked').nextElementSibling).toHaveTextContent('30')
    expect(within(capacity).getByText('Held').nextElementSibling).toHaveTextContent('12')
    expect(within(capacity).getByText('Free').nextElementSibling).toHaveTextContent('58')
  })

  it('falls back to the settings route for held and free places when the list has no summary', async () => {
    await open('/accommodation', { [PAGE1]: list(rows), [SETTINGS]: { json: { ok: true, settings: fakeSettings() } } }, 'Accommodation')
    const capacity = await screen.findByRole('region', { name: 'Capacity' })
    expect(await within(capacity).findByText('Held or booked')).toBeInTheDocument()
    expect(within(capacity).getByText('Free').nextElementSibling).toHaveTextContent('88')
  })

  it('searches and filters with exact query parameters', async () => {
    const url = `${PAGE1}&q=TF26-ASHA-0001&state=PAID&payment_state=SUCCESS`
    const { user, calls } = await open('/accommodation', { [PAGE1]: list(rows, { capacity: CAPACITY }), [url]: list([rows[0]], { capacity: CAPACITY }) }, 'Accommodation')
    await screen.findByRole('table')
    await user.type(screen.getByLabelText('Search'), '  TF26-ASHA-0001 ')
    await user.selectOptions(screen.getByLabelText('Application state'), 'PAID')
    await user.selectOptions(screen.getByLabelText('Payment state'), 'SUCCESS')
    await user.click(screen.getByRole('button', { name: 'Search' }))
    await waitFor(() => expect(calls.map((c) => c.path)).toContain(url.slice(4)))
    await waitFor(() => expect(within(screen.getByRole('table')).getAllByRole('row')).toHaveLength(2))
    expect(calls.every((c) => c.method === 'GET')).toBe(true)
  })

  it('pages with Next', async () => {
    const many = Array.from({ length: 3 }, (_, i) => fakeRow(`AC-AAAAAAA${i}`))
    const { user, calls } = await open(
      '/accommodation',
      {
        [PAGE1]: { json: { ok: true, count: 40, next: 'x', previous: null, results: many, capacity: CAPACITY } },
        'GET /api/admin/accommodation/applications?page=2&page_size=25': list([rows[0]], { capacity: CAPACITY }),
      },
      'Accommodation',
    )
    await screen.findByRole('table')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await waitFor(() => expect(calls.some((c) => c.path.includes('page=2'))).toBe(true))
  })

  it('has an empty state', async () => {
    await open('/accommodation', { [PAGE1]: list([], { capacity: CAPACITY }) }, 'Accommodation')
    expect(await screen.findByText('No applications match.')).toBeInTheDocument()
  })

  it('shows a 403 from the server without a retry button', async () => {
    await open(
      '/accommodation',
      { [PAGE1]: { status: 403, json: envelope('FORBIDDEN', 'You do not have access to this.') }, [SETTINGS]: { status: 403, json: envelope('FORBIDDEN', 'No.') } },
      'Accommodation',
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

  it('offers reject but not confirm for a CONFIRMED application', async () => {
    await open(PATH, { [URL]: detail({ state: 'CONFIRMED', confirmed_at: '2027-01-21T09:00:00+05:30' }) }, HEAD)
    expect(await screen.findByRole('button', { name: 'Reject application' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Confirm application' })).not.toBeInTheDocument()
  })

  it('shows a 404 as an error', async () => {
    await open(PATH, { [URL]: { status: 404, json: envelope('NOT_FOUND', 'Not found.') } }, HEAD)
    expect(await screen.findByRole('alert')).toBeInTheDocument()
  })
})
