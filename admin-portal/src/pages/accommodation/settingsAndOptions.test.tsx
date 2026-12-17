import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { envelope } from '../../test/fetchMock'
import type { Reply } from '../../test/fetchMock'
import { fakeOption, fakeSettings } from './fixtures'
import { list, open, SETTINGS } from './testkit'

describe('settings', () => {
  const PATH = '/accommodation/settings'
  const PATCH = 'PATCH /api/admin/accommodation/settings'
  const wrap = (s = fakeSettings()): Reply => ({ json: { ok: true, settings: s } })
  const HEAD = 'Accommodation settings'

  it('loads the values, with no charge and no total capacity field', async () => {
    await open(PATH, { [SETTINGS]: wrap() }, HEAD)
    expect(await screen.findByLabelText('First covered night')).toHaveValue('2027-02-05')
    expect(screen.queryByLabelText(/charge/i)).not.toBeInTheDocument()
    expect(screen.queryByLabelText(/capacity/i)).not.toBeInTheDocument()
    expect(screen.getByLabelText('Eligibility')).toHaveValue('external')
    expect(screen.getByLabelText('Other campus')).toBeChecked()
    expect(screen.getByLabelText('Host campus')).not.toBeChecked()
    expect(screen.getByText('12 places are held right now.')).toBeInTheDocument()
  })

  it('requires a reason and at least one change before any request', async () => {
    const { user, calls } = await open(PATH, { [SETTINGS]: wrap() }, HEAD)
    await user.click(await screen.findByRole('button', { name: 'Save settings' }))
    expect(screen.getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
    await user.type(screen.getByLabelText('Reason'), 'why')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Change at least one setting before saving.')
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
  })

  it('sends only the changed keys with version, reason, campuses and an IST instant', async () => {
    const { user, calls } = await open(PATH, { [SETTINGS]: wrap(), [PATCH]: wrap(fakeSettings({ version: 4 })) }, HEAD)
    await user.selectOptions(await screen.findByLabelText('Eligibility'), 'everyone')
    await user.click(screen.getByLabelText('Host campus'))
    await user.click(screen.getByLabelText('Other campus'))
    await user.type(screen.getByLabelText('Applications open at'), '2027-01-10T09:30')
    await user.type(screen.getByLabelText('Reason'), 'Campuses set by the hostel office')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    expect(await screen.findByText('Accommodation settings saved.')).toBeInTheDocument()
    const patch = calls.find((c) => c.method === 'PATCH')
    expect(patch?.body).toEqual({
      version: 3,
      reason: 'Campuses set by the hostel office',
      nmims_eligible: true,
      eligible_campus_ids: [1],
      opens_at: '2027-01-10T09:30:00+05:30',
    })
    expect(patch?.headers.get('X-CSRFToken')).toBe('tok')
    expect(patch?.credentials).toBe('same-origin')
  })

  it('maps a server field error onto its input and focuses it', async () => {
    const { user } = await open(
      PATH,
      { [SETTINGS]: wrap(), [PATCH]: { status: 409, json: envelope('VALIDATION_FAILED', 'Invalid.', { welfare_retention_days: 'The server refused this period.' }) } },
      HEAD,
    )
    const retention = await screen.findByLabelText('Welfare retention (days)')
    await user.clear(retention)
    await user.type(retention, '200')
    await user.type(screen.getByLabelText('Reason'), 'r')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    await waitFor(() => expect(retention).toHaveAccessibleDescription(/server refused this period/))
    await waitFor(() => expect(retention).toHaveFocus())
  })

  it('refuses a welfare retention under 180 days without sending it', async () => {
    const { user, calls } = await open(PATH, { [SETTINGS]: wrap() }, HEAD)
    const retention = await screen.findByLabelText('Welfare retention (days)')
    await user.clear(retention)
    await user.type(retention, '179')
    await user.type(screen.getByLabelText('Reason'), 'r')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    await waitFor(() => expect(retention).toHaveAccessibleDescription(/at least 180/))
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
  })

  it('on a version conflict reloads the current values, keeps the edits and uses the new version next', async () => {
    let reads = 0
    const { user, calls } = await open(
      PATH,
      {
        [SETTINGS]: (): Reply => {
          reads += 1
          return wrap(reads === 1 ? fakeSettings() : fakeSettings({ version: 9, welfare_retention_days: 200 }))
        },
        [PATCH]: { status: 409, json: envelope('VALIDATION_FAILED', 'Invalid.', { version: 'Someone else changed these settings.' }) },
      },
      HEAD,
    )
    const hold = await screen.findByLabelText('Welfare retention (days)')
    await user.clear(hold)
    await user.type(hold, '210')
    await user.type(screen.getByLabelText('Reason'), 'r')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    expect(await screen.findByText(/Changed by someone else/)).toBeInTheDocument()
    expect(hold).toHaveValue('210')
    expect(screen.queryByText('Someone else changed these settings.')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    await waitFor(() => expect(calls.filter((c) => c.method === 'PATCH')).toHaveLength(2))
    expect((calls.filter((c) => c.method === 'PATCH')[1]?.body as { version: number }).version).toBe(9)
  })

  it('keeps the conflict message and adds the network error when the reload after a 409 fails', async () => {
    let reads = 0
    const { user } = await open(
      PATH,
      {
        [SETTINGS]: (): Reply => {
          reads += 1
          return reads === 1 ? wrap() : { networkError: true }
        },
        [PATCH]: { status: 409, json: envelope('VALIDATION_FAILED', 'Invalid.', { version: 'Someone else changed these settings.' }) },
      },
      HEAD,
    )
    const retention = await screen.findByLabelText('Welfare retention (days)')
    await user.clear(retention)
    await user.type(retention, '190')
    await user.type(screen.getByLabelText('Reason'), 'r')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    const alert = await screen.findByText(/Changed by someone else\. Your edits are kept, but the current values could not be loaded/)
    expect(alert).toHaveTextContent('Could not reach the server')
    expect(retention).toHaveValue('190')
  })

  it('says who pays whom, and points the capacity requirement at the gender options', async () => {
    await open(PATH, { [SETTINGS]: wrap(fakeSettings({ booking_blockers: ['CAPACITY_UNSET'] })) }, HEAD)
    expect(await screen.findByText(/takes no accommodation payment/)).toBeInTheDocument()
    expect(screen.getByText(/for each gender on the Gender options page/)).toBeInTheDocument()
  })

  it('shows the intake mode, the privacy approval and the retention days', async () => {
    await open(PATH, { [SETTINGS]: wrap(fakeSettings({ intake_mode: 'REQUESTS' })) }, HEAD)
    expect(await screen.findByLabelText('Participant intake')).toHaveValue('REQUESTS')
    expect(screen.getByLabelText('Privacy approval reference')).toHaveValue('MEMO-2027-14')
    expect(screen.getByLabelText('Welfare retention (days)')).toHaveValue('180')
  })

  it('lists what is missing for booking and what is ready', async () => {
    await open(PATH, { [SETTINGS]: wrap(fakeSettings({ privacy_approval_ref: '', welfare_retention_days: null, booking_blockers: ['NO_GENDER_OPTIONS', 'PRIVACY_APPROVAL_UNSET', 'RETENTION_UNSET'] })) }, HEAD)
    const section = await screen.findByRole('region', { name: 'Launch readiness for booking' })
    const items = within(section).getAllByRole('listitem').map((li) => li.textContent)
    expect(items).toHaveLength(6)
    expect(items[0]).toBe('Not ready: Add at least one gender option: the values come from the hostel office.')
    expect(items[1]).toMatch(/^Not ready: Record the institution/)
    expect(items[2]).toBe('Not ready: Set how many days welfare information is kept.')
    expect(items.slice(3).every((x) => x?.startsWith('Ready: '))).toBe(true)
  })

  it('shows every item ready when nothing is missing', async () => {
    await open(PATH, { [SETTINGS]: wrap() }, HEAD)
    const section = await screen.findByRole('region', { name: 'Launch readiness for booking' })
    expect(within(section).getAllByRole('listitem').every((li) => li.textContent?.startsWith('Ready: '))).toBe(true)
  })

  it('sends intake_mode with the reason, and the privacy reference and retention when changed', async () => {
    const { user, calls } = await open(PATH, { [SETTINGS]: wrap(), [PATCH]: wrap(fakeSettings({ version: 4, intake_mode: 'BOOKING' })) }, HEAD)
    await user.selectOptions(await screen.findByLabelText('Participant intake'), 'BOOKING')
    const privacy = screen.getByLabelText('Privacy approval reference')
    await user.clear(privacy)
    await user.type(privacy, 'MEMO-9')
    const retention = screen.getByLabelText('Welfare retention (days)')
    await user.clear(retention)
    await user.type(retention, '365')
    await user.type(screen.getByLabelText('Reason'), 'owner approved')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    await screen.findByText('Accommodation settings saved.')
    expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ version: 3, reason: 'owner approved', intake_mode: 'BOOKING', privacy_approval_ref: 'MEMO-9', welfare_retention_days: 365 })
  })

  it('needs a reason to change the intake mode, and sends nothing without one', async () => {
    const { user, calls } = await open(PATH, { [SETTINGS]: wrap() }, HEAD)
    await user.selectOptions(await screen.findByLabelText('Participant intake'), 'REQUESTS')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    expect(screen.getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
  })

  it('hints when booking is chosen while something is missing, and shows a server refusal on the field', async () => {
    const { user } = await open(
      PATH,
      {
        [SETTINGS]: wrap(fakeSettings({ booking_blockers: ['NO_GENDER_OPTIONS'] })),
        [PATCH]: { status: 409, json: envelope('VALIDATION_FAILED', 'Invalid.', { intake_mode: 'Booking cannot open: gender options are missing.' }) },
      },
      HEAD,
    )
    await user.selectOptions(await screen.findByLabelText('Participant intake'), 'BOOKING')
    expect(screen.getByText(/Booking cannot open until every item/)).toBeInTheDocument()
    await user.type(screen.getByLabelText('Reason'), 'go')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    await waitFor(() => expect(screen.getByLabelText('Participant intake')).toHaveAccessibleDescription(/gender options are missing/))
  })

  it('has no hold-time field (the registration hold applies)', async () => {
    await open(PATH, { [SETTINGS]: wrap() }, HEAD)
    await screen.findByLabelText('Participant intake')
    expect(screen.queryByLabelText(/hold time/i)).not.toBeInTheDocument()
  })
})

describe('gender options', () => {
  const PATH = '/accommodation/gender-options'
  const URL = 'GET /api/admin/accommodation/gender-options'
  const HEAD = 'Gender options'
  const BANNER = 'Applications cannot open until gender options are set'
  const options = [
    fakeOption('TEST_G2', 'Test two', { display_order: 2 }),
    fakeOption('TEST_G1', 'Test one', { display_order: 1 }),
    fakeOption('TEST_G3', 'Test three', { active: false, display_order: 3 }),
  ]

  it('shows the banner when the list is empty', async () => {
    await open(PATH, { [URL]: list([]) }, HEAD)
    expect(await screen.findByRole('alert')).toHaveTextContent(BANNER)
    expect(screen.getByText('No gender options yet.')).toBeInTheDocument()
  })

  it('shows the banner when every option is deactivated', async () => {
    await open(PATH, { [URL]: list([fakeOption('TEST_G1', 'One', { active: false })]) }, HEAD)
    expect(await screen.findByRole('alert')).toHaveTextContent(BANNER)
  })

  it('lists in display order with no banner while one is active, and offers no delete', async () => {
    await open(PATH, { [URL]: list(options) }, HEAD)
    const table = await screen.findByRole('table', { name: 'Gender options' })
    expect(within(table).getAllByRole('row').slice(1).map((r) => within(r).getAllByRole('cell')[0]?.textContent)).toEqual(['TEST_G1', 'TEST_G2', 'TEST_G3'])
    expect(screen.queryByText(BANNER)).not.toBeInTheDocument()
    expect(within(table).getByText('No (deactivated)')).toBeInTheDocument()
    expect(within(table).queryByRole('button', { name: /delete/i })).not.toBeInTheDocument()
  })

  it('adds an option with the exact body and reloads', async () => {
    let posted = false
    const { user, calls } = await open(
      PATH,
      {
        [URL]: (): Reply => list(posted ? options : []),
        'POST /api/admin/accommodation/gender-options': (): Reply => {
          posted = true
          return { status: 201, json: { ok: true, option: options[1] } }
        },
      },
      HEAD,
    )
    await user.click(await screen.findByRole('button', { name: 'Add gender option' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Add' }))
    expect(within(dialog).getByLabelText('Code')).toHaveAccessibleDescription(/capital letters/i)
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    await user.type(within(dialog).getByLabelText('Code'), 'TEST_G1')
    await user.type(within(dialog).getByLabelText('Label'), 'Test one')
    await user.clear(within(dialog).getByLabelText('Display order'))
    await user.type(within(dialog).getByLabelText('Display order'), '1')
    await user.click(within(dialog).getByRole('button', { name: 'Add' }))
    expect(await screen.findByText('Added Test one.')).toBeInTheDocument()
    const post = calls.find((c) => c.method === 'POST')
    expect(post?.body).toEqual({ code: 'TEST_G1', label: 'Test one', display_order: 1 })
    expect(post?.headers.get('X-CSRFToken')).toBe('tok')
    expect(await screen.findByRole('table')).toBeInTheDocument()
    expect(screen.queryByText(BANNER)).not.toBeInTheDocument()
  })

  it('maps a duplicate code to the code input', async () => {
    const { user } = await open(
      PATH,
      { [URL]: list(options), 'POST /api/admin/accommodation/gender-options': { status: 409, json: envelope('VALIDATION_FAILED', 'Invalid.', { code: 'This code already exists.' }) } },
      HEAD,
    )
    await user.click(await screen.findByRole('button', { name: 'Add gender option' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Code'), 'TEST_G1')
    await user.type(within(dialog).getByLabelText('Label'), 'x')
    await user.click(within(dialog).getByRole('button', { name: 'Add' }))
    await waitFor(() => expect(within(dialog).getByLabelText('Code')).toHaveAccessibleDescription(/already exists/))
  })

  it('edits only the changed keys with the version, addressed by code', async () => {
    const { user, calls } = await open(PATH, { [URL]: list(options), 'PATCH /api/admin/accommodation/gender-options/TEST_G1': { json: { ok: true, option: options[1] } } }, HEAD)
    await user.click(await screen.findByRole('button', { name: 'Edit Test one' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Change the label, the order or the capacity.')
    await user.clear(within(dialog).getByLabelText('Label'))
    await user.type(within(dialog).getByLabelText('Label'), 'Renamed')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    await screen.findByText('Saved Renamed.')
    expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ version: 1, label: 'Renamed' })
  })

  it('shows each gender limit and changes it only with a reason', async () => {
    const { user, calls } = await open(PATH, { [URL]: list(options), 'PATCH /api/admin/accommodation/gender-options/TEST_G1': { json: { ok: true, option: options[1] } } }, HEAD)
    const table = await screen.findByRole('table', { name: 'Gender options' })
    expect(within(table).getByRole('columnheader', { name: 'Capacity (people)' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Edit Test one' }))
    const dialog = await screen.findByRole('dialog')
    const capacity = within(dialog).getByLabelText('Capacity (people)')
    expect(capacity).toHaveValue('50')
    await user.clear(capacity)
    await user.type(capacity, '60')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/reason is required to change the capacity/)
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
    await user.type(within(dialog).getByLabelText('Reason'), 'Rooms added')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    await screen.findByText('Saved Test one.')
    expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ version: 1, capacity: 60, reason: 'Rooms added' })
  })

  it('deactivates (never deletes) and shows the last-active-option conflict inline', async () => {
    const { user, calls } = await open(
      PATH,
      {
        [URL]: list([options[1]]),
        'PATCH /api/admin/accommodation/gender-options/TEST_G1': { status: 409, json: envelope('VALIDATION_FAILED', 'Invalid.', { active: 'The last active option cannot be deactivated while applications are open.' }) },
      },
      HEAD,
    )
    await user.click(await screen.findByRole('button', { name: 'Deactivate Test one' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Deactivate' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('The last active option cannot be deactivated')
    expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ version: 1, active: false })
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false)
  })

  it('reactivates', async () => {
    const { user, calls } = await open(PATH, { [URL]: list(options), 'PATCH /api/admin/accommodation/gender-options/TEST_G3': { json: { ok: true, option: options[2] } } }, HEAD)
    await user.click(await screen.findByRole('button', { name: 'Reactivate Test three' }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Reactivate' }))
    await screen.findByText('Test three reactivated.')
    expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ version: 1, active: true })
  })
})
