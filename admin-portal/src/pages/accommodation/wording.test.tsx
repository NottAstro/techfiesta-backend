import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Reply } from '../../test/fetchMock'
import { fakeDetail, fakeOption, fakeRow, fakeSettings } from './fixtures'
import { CAPACITY, list, open, PAGE1 } from './testkit'

// FR-ACM-18, 19, 19a: no text on an accommodation page promises, mentions or implies returning money.
// The words are assembled from pieces so this file does not itself hold them.
const FORBIDDEN = new RegExp(['re' + 'fund', 'money\\s+back', 'return\\s+the\\s+amount'].join('|'), 'i')

const sources = import.meta.glob(['./*.tsx', '!./*.test.tsx', '!./testkit.tsx'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>

const ALLOWED = { file: './ApplicationDetail.tsx', linePrefix: 'const PAYMENT_RETURN_WORDS = ' }

describe('no refund wording', () => {
  const REF = 'AC-ABCDEFGH'
  const detail = (over = {}): Reply => ({ json: { ok: true, application: fakeDetail(REF, over) } })

  it('the list page', async () => {
    await open('/accommodation/applications', { [PAGE1]: list([fakeRow('AC-AAAAAAAA')], { capacity: CAPACITY }) }, 'Booking applications')
    await screen.findByRole('table')
    expect(document.body.textContent).not.toMatch(FORBIDDEN)
  })

  it('the settings page', async () => {
    await open('/accommodation/settings', { 'GET /api/admin/accommodation/settings': { json: { ok: true, settings: fakeSettings({ booking_blockers: ['NO_GENDER_OPTIONS', 'RETENTION_UNSET'] }) } } }, 'Accommodation settings')
    await screen.findByLabelText('Participant intake')
    expect(document.body.textContent).not.toMatch(FORBIDDEN)
  })

  it('the landing page', async () => {
    // Slice 4.13b (integration): the landing page carries the warden export panel, which reads the last exports.
    await open('/accommodation', { 'GET /api/admin/audit?action=accommodation.warden_exported&page=1&page_size=10': { json: { ok: true, count: 0, next: null, previous: null, results: [] } } }, 'Accommodation')
    expect(document.body.textContent).not.toMatch(FORBIDDEN)
  })

  it('the gender options page, empty and filled', async () => {
    await open('/accommodation/gender-options', { 'GET /api/admin/accommodation/gender-options': list([fakeOption('TEST_G1', 'One')]) }, 'Gender options')
    await screen.findByRole('table')
    expect(document.body.textContent).not.toMatch(FORBIDDEN)
  })

  it('the detail page, the shown welfare information and the reject dialog', async () => {
    const { user } = await open(
      `/accommodation/applications/${REF}`,
      {
        [`GET /api/admin/accommodation/applications/${REF}`]: detail(),
        [`POST /api/admin/accommodation/applications/${REF}/welfare`]: { json: { ok: true, welfare: [{ account_id: 7, medical: { status: 'NONE', description: null }, accessibility: { status: 'DECLARED', description: 'Ground floor room' }, emergency_contact: { name: 'Parent', relationship: 'Mother', phone: '9000000002' } }] } },
      },
      `Application ${REF}`,
    )
    await user.click(await screen.findByRole('button', { name: 'Show welfare information' }))
    await user.selectOptions(screen.getByLabelText('Purpose'), 'EMERGENCY')
    await user.click(screen.getByRole('button', { name: 'Show' }))
    await screen.findByText('Ground floor room')
    await user.click(await screen.findByRole('button', { name: 'Reject application' }))
    await screen.findByRole('dialog')
    expect(document.body.textContent).not.toMatch(FORBIDDEN)
  })

  it('the detail page of a rejected application', async () => {
    await open(
      `/accommodation/applications/${REF}`,
      { [`GET /api/admin/accommodation/applications/${REF}`]: detail({ state: 'REJECTED', rejection: { reason: 'Grounds', by: 'Admin', at: '2027-01-21T09:00:00+05:30' } }) },
      `Application ${REF}`,
    )
    await screen.findByText('Bela Nair')
    expect(document.body.textContent).not.toMatch(FORBIDDEN)
  })

  it('no string in the accommodation page sources holds such wording', () => {
    const files = Object.entries(sources)
    expect(files.length).toBeGreaterThan(3)
    expect(files.find(([p]) => p === ALLOWED.file)?.[1]).toContain(ALLOWED.linePrefix)
    for (const [path, text] of files) {
      // The explicit allow-list: the one line that names such wording, to refuse it in a reason.
      const kept = text.split(/\r?\n/).filter((line) => !(path === ALLOWED.file && line.startsWith(ALLOWED.linePrefix)))
      expect(kept.join('\n'), path).not.toMatch(FORBIDDEN)
    }
  })
})
