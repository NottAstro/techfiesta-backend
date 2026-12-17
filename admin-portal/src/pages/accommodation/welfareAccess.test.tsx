import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { envelope } from '../../test/fetchMock'
import type { Reply } from '../../test/fetchMock'
import { fakeDetail, fakeOption, fakeRow, fakeSettings } from './fixtures'
import { CAPACITY, list, open, PAGE1, SETTINGS } from './testkit'

const WELFARE_ITEM = {
  application_ref: 'AC-ABCDEFGH',
  application_state: 'CONFIRMED',
  account_id: 7,
  medical: { status: 'DECLARED', description: 'Asthma, carries an inhaler' },
  accessibility: { status: 'NONE', description: null },
  emergency_contact: { name: 'Meera Rao', relationship: 'Mother', phone: '9000000002' },
  travelling_from: 'Nashik',
}

describe('emergency lookup', () => {
  const PATH = '/accommodation/welfare'
  const LOOKUP = 'POST /api/admin/accommodation/welfare/lookup'
  const HEAD = 'Emergency lookup'

  it('needs a Unique User ID and a purpose before any request, and says the view is logged', async () => {
    const { user, calls } = await open(PATH, {}, HEAD)
    expect(screen.getByText(/recorded in the audit log: who looked/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Look up' }))
    expect(screen.getByLabelText('Purpose', { selector: '#acm-lookup-purpose' })).toHaveAccessibleDescription(/Choose why you are looking/)
    expect(screen.getByLabelText('Unique User ID', { selector: '#acm-lookup-uid' })).toHaveAccessibleDescription(/Enter the Unique User ID of one person/)
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('sends one uid with purpose and note, shows the result, and clears it on request', async () => {
    const { user, calls } = await open(PATH, { [LOOKUP]: { json: { ok: true, welfare: [WELFARE_ITEM] } } }, HEAD)
    await user.type(screen.getByLabelText('Unique User ID', { selector: '#acm-lookup-uid' }), '  TF26-ASHA-0001 ')
    await user.selectOptions(screen.getByLabelText('Purpose', { selector: '#acm-lookup-purpose' }), 'EMERGENCY')
    await user.type(screen.getByLabelText('Note (optional)', { selector: '#acm-lookup-note' }), 'Taken ill at the venue')
    await user.click(screen.getByRole('button', { name: 'Look up' }))
    expect(await screen.findByText('Asthma, carries an inhaler')).toBeInTheDocument()
    expect(screen.getByText('Meera Rao (Mother), 9000000002')).toBeInTheDocument()
    expect(screen.getByText('Nashik')).toBeInTheDocument()
    const post = calls.find((c) => c.path.endsWith('/welfare/lookup'))
    expect(post?.body).toEqual({ uid: 'TF26-ASHA-0001', purpose: 'EMERGENCY', note: 'Taken ill at the venue' })
    expect(post?.headers.get('X-CSRFToken')).toBe('tok')
    await user.click(screen.getByRole('button', { name: 'Clear' }))
    expect(screen.queryByText('Asthma, carries an inhaler')).not.toBeInTheDocument()
    expect(JSON.stringify({ ...window.localStorage })).not.toMatch(/Asthma/)
  })

  it('says so when the person has no active application', async () => {
    const { user } = await open(PATH, { [LOOKUP]: { json: { ok: true, welfare: [] } } }, HEAD)
    await user.type(screen.getByLabelText('Unique User ID', { selector: '#acm-lookup-uid' }), 'TF26-X-0001')
    await user.selectOptions(screen.getByLabelText('Purpose', { selector: '#acm-lookup-purpose' }), 'ACCOMMODATION_OPERATIONS')
    await user.click(screen.getByRole('button', { name: 'Look up' }))
    expect(await screen.findByText(/no active application/)).toBeInTheDocument()
  })

  it('shows the 429 limit with its wait', async () => {
    const { user } = await open(PATH, { [LOOKUP]: { status: 429, json: envelope('RATE_LIMITED', 'Slow down.'), headers: { 'Retry-After': '90' } } }, HEAD)
    await user.type(screen.getByLabelText('Unique User ID', { selector: '#acm-lookup-uid' }), 'TF26-X-0001')
    await user.selectOptions(screen.getByLabelText('Purpose', { selector: '#acm-lookup-purpose' }), 'EMERGENCY')
    await user.click(screen.getByRole('button', { name: 'Look up' }))
    expect(await screen.findByText(/Try again in 90 seconds/)).toBeInTheDocument()
  })
})

describe('record a disclosure', () => {
  const PATH = '/accommodation/welfare'
  const URL = 'POST /api/admin/accommodation/welfare/disclosures'

  it('requires the person, the purpose and who it was shared with, before any request', async () => {
    const { user, calls } = await open(PATH, {}, 'Emergency lookup')
    await user.click(screen.getByRole('button', { name: 'Record disclosure' }))
    expect(screen.getByLabelText('Unique User ID of the person')).toHaveAccessibleDescription(/Enter the Unique User ID/)
    expect(screen.getByLabelText('Shared with')).toHaveAccessibleDescription(/Say who it was shared with/)
    expect(calls.some((c) => c.path.endsWith('/disclosures'))).toBe(false)
  })

  it('sends the exact body (the note only when given) and confirms', async () => {
    const { user, calls } = await open(PATH, { [URL]: { status: 201, json: { ok: true } } }, 'Emergency lookup')
    await user.type(screen.getByLabelText('Unique User ID of the person'), 'TF26-ASHA-0001')
    const section = screen.getByRole('region', { name: 'Record a disclosure' })
    await user.selectOptions(within(section).getByLabelText('Purpose'), 'EMERGENCY')
    await user.type(screen.getByLabelText('Shared with'), 'Hostel Warden, Block B')
    await user.click(screen.getByRole('button', { name: 'Record disclosure' }))
    expect(await screen.findByText('Disclosure recorded.')).toBeInTheDocument()
    const post = calls.find((c) => c.path.endsWith('/disclosures'))
    expect(post?.body).toEqual({ subject_uid: 'TF26-ASHA-0001', purpose: 'EMERGENCY', disclosed_to: 'Hostel Warden, Block B' })
    expect(post?.headers.get('X-CSRFToken')).toBe('tok')
    expect(screen.getByLabelText('Unique User ID of the person')).toHaveValue('')
  })

  it('maps a server field error onto its input', async () => {
    const { user } = await open(PATH, { [URL]: { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { subject_uid: 'No participant has this ID.' }) } }, 'Emergency lookup')
    await user.type(screen.getByLabelText('Unique User ID of the person'), 'TF26-NOPE-0001')
    const section = screen.getByRole('region', { name: 'Record a disclosure' })
    await user.selectOptions(within(section).getByLabelText('Purpose'), 'ACCOMMODATION_OPERATIONS')
    await user.type(screen.getByLabelText('Shared with'), 'Warden')
    await user.click(screen.getByRole('button', { name: 'Record disclosure' }))
    await waitFor(() => expect(screen.getByLabelText('Unique User ID of the person')).toHaveAccessibleDescription(/No participant has this ID/))
  })
})

describe('gender correction on the application detail', () => {
  const REF = 'AC-ABCDEFGH'
  const URL = `GET /api/admin/accommodation/applications/${REF}`
  const options = [fakeOption('TEST_G1', 'Test one'), fakeOption('TEST_G2', 'Test two'), fakeOption('TEST_G3', 'Gone', { active: false })]

  it('offers only active Admin-list values, needs a reason, and sends gender and reason', async () => {
    const { user, calls } = await open(
      `/accommodation/applications/${REF}`,
      {
        [URL]: { json: { ok: true, application: fakeDetail(REF) } },
        'GET /api/admin/accommodation/gender-options': list(options),
        'POST /api/admin/accommodation/participants/8/gender': { json: { ok: true } },
      },
      `Application ${REF}`,
    )
    await user.click(await screen.findByRole('button', { name: 'Correct the gender of Bela Nair' }))
    const dialog = await screen.findByRole('dialog')
    const select = await within(dialog).findByLabelText('Gender')
    expect(within(select).getAllByRole('option').map((o) => o.textContent)).toEqual(['Choose', 'Test one', 'Test two'])
    await user.click(within(dialog).getByRole('button', { name: 'Correct gender' }))
    expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    await user.selectOptions(select, 'TEST_G2')
    await user.type(within(dialog).getByLabelText('Reason'), 'Wrong option chosen at signup')
    await user.click(within(dialog).getByRole('button', { name: 'Correct gender' }))
    expect(await screen.findByText('Gender corrected.')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ gender: 'TEST_G2', reason: 'Wrong option chosen at signup' })
  })

  it('shows the active-application refusal in the dialog', async () => {
    const { user } = await open(
      `/accommodation/applications/${REF}`,
      {
        [URL]: { json: { ok: true, application: fakeDetail(REF) } },
        'GET /api/admin/accommodation/gender-options': list(options),
        'POST /api/admin/accommodation/participants/8/gender': { status: 409, json: envelope('VALIDATION_FAILED', 'Invalid.', { state: 'This person is on an active application.' }) },
      },
      `Application ${REF}`,
    )
    await user.click(await screen.findByRole('button', { name: 'Correct the gender of Bela Nair' }))
    const dialog = await screen.findByRole('dialog')
    await user.selectOptions(await within(dialog).findByLabelText('Gender'), 'TEST_G1')
    await user.type(within(dialog).getByLabelText('Reason'), 'r')
    await user.click(within(dialog).getByRole('button', { name: 'Correct gender' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('This person is on an active application.')
  })
})

describe('list filters and settings readiness', () => {
  it('offers the stored application states only, and the INITIATED payment state', async () => {
    await open('/accommodation/applications', { [PAGE1]: list([fakeRow('AC-AAAAAAAA', { payment_state: 'SUCCESS' })], { capacity: CAPACITY }) }, 'Booking applications')
    const state = await screen.findByLabelText('Application state')
    const labels = within(state).getAllByRole('option').map((o) => (o as HTMLOptionElement).value)
    expect(labels).toEqual(['', 'SUBMITTED', 'PAID', 'CONFIRMED', 'REJECTED', 'EXPIRED', 'COMPLETED'])
    expect(within(screen.getByLabelText('Payment state')).getAllByRole('option').map((o) => (o as HTMLOptionElement).value)).toContain('INITIATED')
    expect(within(screen.getByRole('table')).queryByText('Test one')).not.toBeInTheDocument()
  })

  it('shows the readiness of hostel requests mode too', async () => {
    await open(
      '/accommodation/settings',
      { [SETTINGS]: { json: { ok: true, settings: fakeSettings({ requests_blockers: ['PRIVACY_APPROVAL_UNSET'], booking_blockers: ['PRIVACY_APPROVAL_UNSET'] }) } as unknown as Reply['json'] } },
      'Accommodation settings',
    )
    const section = await screen.findByRole('region', { name: 'Launch readiness for hostel requests' })
    const items = within(section).getAllByRole('listitem').map((li) => li.textContent)
    expect(items).toEqual(['Not ready: Record the institution’s privacy approval reference.', 'Ready: The welfare retention period is set.'])
  })
})

describe('welfare notes: 120 characters, a counter and a hint', () => {
  const HINT = /Do not enter health details in this note\./
  const REF = 'AC-ABCDEFGH'

  async function checkNote(note: HTMLElement, user: { type: (el: HTMLElement, text: string) => Promise<void> }, counterId: string) {
    expect(note).toHaveAttribute('maxlength', '120')
    expect(note).toHaveAccessibleDescription(HINT)
    await user.type(note, 'x'.repeat(5))
    expect(document.getElementById(counterId)).toHaveTextContent('5 of 120 characters')
  }

  it('the application welfare read', async () => {
    const { user } = await open(`/accommodation/applications/${REF}`, { [`GET /api/admin/accommodation/applications/${REF}`]: { json: { ok: true, application: fakeDetail(REF) } } }, `Application ${REF}`)
    await user.click(await screen.findByRole('button', { name: 'Show welfare information' }))
    await checkNote(screen.getByLabelText('Note (optional)'), user, 'acm-welfare-note-count')
  })

  it('the emergency lookup and the disclosure record, and shared-with stays at 200', async () => {
    const { user } = await open('/accommodation/welfare', {}, 'Emergency lookup')
    await checkNote(screen.getByLabelText('Note (optional)', { selector: '#acm-lookup-note' }), user, 'acm-lookup-note-count')
    await checkNote(screen.getByLabelText('Note (optional)', { selector: '#acm-disclosure-note' }), user, 'acm-disclosure-note-count')
    expect(screen.getByLabelText('Shared with')).toHaveAttribute('maxlength', '200')
  })

  it('a server error on the note shows inline', async () => {
    const { user } = await open(
      `/accommodation/applications/${REF}`,
      {
        [`GET /api/admin/accommodation/applications/${REF}`]: { json: { ok: true, application: fakeDetail(REF) } },
        [`POST /api/admin/accommodation/applications/${REF}/welfare`]: { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { note: 'Use at most 120 characters.' }) },
      },
      `Application ${REF}`,
    )
    await user.click(await screen.findByRole('button', { name: 'Show welfare information' }))
    await user.selectOptions(screen.getByLabelText('Purpose'), 'EMERGENCY')
    await user.click(screen.getByRole('button', { name: 'Show' }))
    await waitFor(() => expect(screen.getByLabelText('Note (optional)')).toHaveAccessibleDescription(/Use at most 120 characters\./))
  })
})
