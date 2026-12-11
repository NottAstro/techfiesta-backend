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

  it('loads the values, converting paise to rupees', async () => {
    await open(PATH, { [SETTINGS]: wrap() }, HEAD)
    expect(await screen.findByLabelText('Charge per person (rupees)')).toHaveValue('1500')
    expect(screen.getByLabelText('First covered night')).toHaveValue('2027-02-05')
    expect(screen.getByLabelText('Capacity (places)')).toHaveValue('100')
    expect(screen.getByLabelText('Eligibility')).toHaveValue('external')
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

  it('sends only the changed keys with version, reason, paise and an IST instant', async () => {
    const { user, calls } = await open(PATH, { [SETTINGS]: wrap(), [PATCH]: wrap(fakeSettings({ version: 4 })) }, HEAD)
    const charge = await screen.findByLabelText('Charge per person (rupees)')
    await user.clear(charge)
    await user.type(charge, '2000')
    await user.selectOptions(screen.getByLabelText('Eligibility'), 'everyone')
    await user.clear(screen.getByLabelText('Capacity (places)'))
    await user.type(screen.getByLabelText('Applications open at'), '2027-01-10T09:30')
    await user.type(screen.getByLabelText('Reason'), 'Prices set by the hostel office')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    expect(await screen.findByText('Accommodation settings saved.')).toBeInTheDocument()
    const patch = calls.find((c) => c.method === 'PATCH')
    expect(patch?.body).toEqual({
      version: 3,
      reason: 'Prices set by the hostel office',
      charge_per_person_paise: 200000,
      nmims_eligible: true,
      capacity: null,
      opens_at: '2027-01-10T09:30:00+05:30',
    })
    expect(patch?.headers.get('X-CSRFToken')).toBe('tok')
    expect(patch?.credentials).toBe('same-origin')
  })

  it('hints on a charge that is not whole rupees', async () => {
    const { user, calls } = await open(PATH, { [SETTINGS]: wrap() }, HEAD)
    const charge = await screen.findByLabelText('Charge per person (rupees)')
    await user.clear(charge)
    await user.type(charge, '12.50')
    await user.type(screen.getByLabelText('Reason'), 'r')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    expect(charge).toHaveAccessibleDescription(/whole number of rupees/)
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
  })

  it('maps a server field error onto its input and focuses it', async () => {
    const { user } = await open(
      PATH,
      { [SETTINGS]: wrap(), [PATCH]: { status: 409, json: envelope('VALIDATION_FAILED', 'Invalid.', { capacity: 'Capacity cannot be lower than the 12 places held.' }) } },
      HEAD,
    )
    const capacity = await screen.findByLabelText('Capacity (places)')
    await user.clear(capacity)
    await user.type(capacity, '5')
    await user.type(screen.getByLabelText('Reason'), 'r')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    await waitFor(() => expect(capacity).toHaveAccessibleDescription(/lower than the 12 places held/))
    await waitFor(() => expect(capacity).toHaveFocus())
  })

  it('on a version conflict reloads the current values, keeps the edits and uses the new version next', async () => {
    let reads = 0
    const { user, calls } = await open(
      PATH,
      {
        [SETTINGS]: (): Reply => {
          reads += 1
          return wrap(reads === 1 ? fakeSettings() : fakeSettings({ version: 9, capacity: 45 }))
        },
        [PATCH]: { status: 409, json: envelope('VALIDATION_FAILED', 'Invalid.', { version: 'Someone else changed these settings.' }) },
      },
      HEAD,
    )
    const hold = await screen.findByLabelText('Capacity (places)')
    await user.clear(hold)
    await user.type(hold, '30')
    await user.type(screen.getByLabelText('Reason'), 'r')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    expect(await screen.findByText(/Changed by someone else/)).toBeInTheDocument()
    expect(hold).toHaveValue('30')
    expect(screen.queryByText('Someone else changed these settings.')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    await waitFor(() => expect(calls.filter((c) => c.method === 'PATCH')).toHaveLength(2))
    expect((calls.filter((c) => c.method === 'PATCH')[1]?.body as { version: number }).version).toBe(9)
  })

  it('disables opening while blocked and shows what is missing', async () => {
    await open(PATH, { [SETTINGS]: wrap(fakeSettings({ active_gender_options: 0, open_blockers: ['NO_GENDER_OPTIONS'] })) }, HEAD)
    const toggle = await screen.findByLabelText('Applications are open')
    expect(toggle).toBeDisabled()
    expect(toggle).toHaveAccessibleDescription(/Add at least one gender option: the values come from the hostel office\./)
  })

  it('sends open: true when allowed', async () => {
    const { user, calls } = await open(PATH, { [SETTINGS]: wrap(), [PATCH]: wrap(fakeSettings({ open: true, version: 4 })) }, HEAD)
    await user.click(await screen.findByLabelText('Applications are open'))
    await user.type(screen.getByLabelText('Reason'), 'go live')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    await screen.findByText('Accommodation settings saved.')
    expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ version: 3, reason: 'go live', open: true })
  })

  it('shows a server refusal to open on the open field', async () => {
    const { user } = await open(
      PATH,
      { [SETTINGS]: wrap(), [PATCH]: { status: 409, json: envelope('VALIDATION_FAILED', 'Invalid.', { open: 'Add a gender option first.' }) } },
      HEAD,
    )
    await user.click(await screen.findByLabelText('Applications are open'))
    await user.type(screen.getByLabelText('Reason'), 'go')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    await waitFor(() => expect(screen.getByLabelText('Applications are open')).toHaveAccessibleDescription(/Add a gender option first\./))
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
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Change the label or the order.')
    await user.clear(within(dialog).getByLabelText('Label'))
    await user.type(within(dialog).getByLabelText('Label'), 'Renamed')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    await screen.findByText('Saved Renamed.')
    expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ version: 1, label: 'Renamed' })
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
