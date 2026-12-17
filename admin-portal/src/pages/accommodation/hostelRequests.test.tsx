import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { envelope } from '../../test/fetchMock'
import { list, open } from './testkit'

// Hardening of Jay Naik's HostelRequests page (owner audit CADO-05): welfare data only on an explicit, logged,
// uncached action; a decision needs a note.

const STAY = {
  id: 5,
  room_type: 'AC',
  check_in: '2027-02-05',
  check_out: '2027-02-08',
  nights: 3,
  arrival: 'MORNING',
  travel_mode: 'TRAIN',
  food: 'VEG',
  roommates: '',
  status: 'PENDING',
  decision_note: '',
  created_at: '2027-01-20T10:00:00+05:30',
  updated_at: '2027-01-20T10:00:00+05:30',
  decided_at: null,
  decided_by: null,
  participant: { id: 9, unique_user_id: 'TF26-ASHA-0001', name: 'Asha Rao', email: 'asha@example.invalid', mobile: '9000000001', sap_id: null, participant_type: 'EXTERNAL', campus: '', institution: 'Example College', city: 'Pune', programme: 'BSc', year_of_study: '2' },
}
const SUMMARY = { ok: true, total: 1, by_status: { PENDING: 1, APPROVED: 0, WAITLISTED: 0, REJECTED: 0 }, by_gender: { MALE: 0, FEMALE: 1 }, by_room_type: { AC: 1, NON_AC: 0 } }
const ROUTES = {
  'GET /api/admin/accommodation/summary': { json: SUMMARY },
  'GET /api/admin/accommodation/requests?page=1&page_size=25': list([STAY]),
}
const HEAD = 'Hostel requests'

describe('hostel requests (hardened)', () => {
  it('shows no gender, medical, accessibility or emergency contact in the list or the review dialog by default', async () => {
    const { user } = await open('/accommodation/requests', ROUTES, HEAD)
    const table = await screen.findByRole('table')
    expect(within(table).getByText('Asha Rao')).toBeInTheDocument()
    expect(within(table).queryByText(/male|female/i)).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Review: Asha Rao' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).queryByText('Medical')).not.toBeInTheDocument()
    expect(within(dialog).queryByText('Emergency contact')).not.toBeInTheDocument()
    expect(within(dialog).queryByText(/Nashik|Travelling from/)).not.toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Show welfare information' })).toBeInTheDocument()
  })

  it('has no gender filter, and sends no gender parameter', async () => {
    const { calls } = await open('/accommodation/requests', ROUTES, HEAD)
    await screen.findByRole('table')
    expect(screen.queryByLabelText('Hostel')).not.toBeInTheDocument()
    expect(calls.some((c) => c.path.includes('gender'))).toBe(false)
  })

  it('limits the welfare note to 120 characters with a counter and the health-details hint', async () => {
    const { user } = await open('/accommodation/requests', ROUTES, HEAD)
    await user.click(await screen.findByRole('button', { name: 'Review: Asha Rao' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Show welfare information' }))
    const note = within(dialog).getByLabelText('Note (optional)')
    expect(note).toHaveAttribute('maxlength', '120')
    expect(note).toHaveAccessibleDescription(/Do not enter health details in this note\./)
    await user.type(note, 'abc')
    expect(within(dialog).getByText('3 of 120 characters')).toBeInTheDocument()
  })

  it('reads the welfare data only after a purpose, with a no-store POST, and drops it on hide', async () => {
    const WELFARE = 'POST /api/admin/accommodation/requests/5/welfare'
    const { user, calls, fetchStub } = await open(
      '/accommodation/requests',
      { ...ROUTES, [WELFARE]: { json: { ok: true, request: { id: 5, gender: 'FEMALE', medical: 'Asthma', accessibility: 'None given', emergency_name: 'Meera Rao', emergency_relation: 'Mother', emergency_phone: '9000000002', travelling_from: 'Nashik' } } } },
      HEAD,
    )
    await user.click(await screen.findByRole('button', { name: 'Review: Asha Rao' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Show welfare information' }))
    expect(within(dialog).getByText(/recorded in the audit log: who looked/)).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Show' }))
    expect(within(dialog).getByLabelText('Purpose')).toHaveAccessibleDescription(/Choose why you are looking/)
    expect(calls.some((c) => c.path.endsWith('/welfare'))).toBe(false)
    await user.selectOptions(within(dialog).getByLabelText('Purpose'), 'EMERGENCY')
    await user.type(within(dialog).getByLabelText('Note (optional)'), 'Called by the warden')
    await user.click(within(dialog).getByRole('button', { name: 'Show' }))
    expect(await within(dialog).findByText('Asthma')).toBeInTheDocument()
    expect(within(dialog).getByText('Nashik')).toBeInTheDocument()
    expect(within(dialog).getByText('Meera Rao (Mother) · 9000000002')).toBeInTheDocument()
    const post = calls.find((c) => c.path.endsWith('/welfare'))
    expect(post?.body).toEqual({ purpose: 'EMERGENCY', note: 'Called by the warden' })
    expect(post?.headers.get('X-CSRFToken')).toBe('tok')
    const init = fetchStub.mock.calls.find(([u]) => String(u).endsWith('/welfare'))?.[1] as RequestInit
    expect(init.cache).toBe('no-store')
    expect(JSON.stringify({ ...window.localStorage, ...window.sessionStorage })).not.toMatch(/Asthma|9000000002/)
    await user.click(within(dialog).getByRole('button', { name: 'Hide welfare information' }))
    expect(within(dialog).queryByText('Asthma')).not.toBeInTheDocument()
  })

  it('requires a note for a decision, and sends it', async () => {
    const PATCH = 'PATCH /api/admin/accommodation/requests/5'
    const { user, calls } = await open('/accommodation/requests', { ...ROUTES, [PATCH]: { json: { ok: true, request: { ...STAY, status: 'APPROVED' } } } }, HEAD)
    await user.click(await screen.findByRole('button', { name: 'Review: Asha Rao' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Save decision' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('A note is required')
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
    await user.type(within(dialog).getByLabelText(/Note for the participant/), '  Block B, room 12 ')
    await user.click(within(dialog).getByRole('button', { name: 'Save decision' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ status: 'APPROVED', note: 'Block B, room 12' })
  })

  it('shows a server refusal of the welfare read', async () => {
    const { user } = await open(
      '/accommodation/requests',
      { ...ROUTES, 'POST /api/admin/accommodation/requests/5/welfare': { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { purpose: 'Choose a valid purpose.' }) } },
      HEAD,
    )
    await user.click(await screen.findByRole('button', { name: 'Review: Asha Rao' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Show welfare information' }))
    await user.selectOptions(within(dialog).getByLabelText('Purpose'), 'EMERGENCY')
    await user.click(within(dialog).getByRole('button', { name: 'Show' }))
    await waitFor(() => expect(within(dialog).getByLabelText('Purpose')).toHaveAccessibleDescription(/Choose a valid purpose\./))
  })
})
