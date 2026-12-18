import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { rupeesToPaise } from '../../api/accommodation'
import type { CashEntry, CashPerson } from '../../api/accommodation'
import { envelope } from '../../test/fetchMock'
import type { Reply } from '../../test/fetchMock'
import { list, open } from './testkit'

// Slice 4.13e (ED-C49, ED-C51): the Admin records the warden's cash. The portal never calculates an amount, a record
// is never edited, a wrong one is cancelled with a reason.

const LIST = 'GET /api/admin/accommodation/cash?page=1&page_size=25'
const REF = 'AC-ABCDEFGH'
const APP = `/api/admin/accommodation/applications/${REF}/cash`

const entry = (over: Partial<CashEntry> = {}): CashEntry => ({
  ref: 'CS-AAAAAAAA',
  application: REF,
  kind: 'COLLECTION',
  status: 'COLLECTED',
  amount_paise: 150000,
  collection_date: '2026-12-18',
  warden_name: 'Mr Warden',
  responsible_name: null,
  reason: null,
  corrects: null,
  person: { full_name: 'Asha Rao', unique_user_id: 'TF-0001', category: 'External' },
  recorded_by: 'Test Admin',
  recorded_at: '2026-12-18T10:00:00+05:30',
  cancelled: null,
  ...over,
})
const person = (over: Partial<CashPerson> = {}): CashPerson => ({
  position: 1,
  full_name: 'Asha Rao',
  unique_user_id: 'TF-0001',
  category: 'External',
  charge_paise: null,
  held_paise: 0,
  entries: [],
  ...over,
})
const found = (people: CashPerson[]): Reply => ({ json: { ok: true, application: REF, state: 'CONFIRMED', people } })

describe('rupeesToPaise', () => {
  it('turns a typed amount into paise and refuses anything else', () => {
    expect(rupeesToPaise('1500')).toBe(150000)
    expect(rupeesToPaise(' 1500.5 ')).toBe(150050)
    expect(rupeesToPaise('0')).toBeNull()
    expect(rupeesToPaise('-5')).toBeNull()
    expect(rupeesToPaise('12.345')).toBeNull()
    expect(rupeesToPaise('ten')).toBeNull()
  })
})

describe('the cash records page', () => {
  it('lists the records with their amount, status, warden and who recorded them', async () => {
    await open('/accommodation/cash', { [LIST]: list([entry(), entry({ ref: 'CS-BBBBBBBB', status: 'NOT_COLLECTED', collection_date: null })]) }, 'Cash records')
    const table = await screen.findByRole('table', { name: 'Cash records' })
    expect(within(table).getByText('CS-AAAAAAAA')).toBeInTheDocument()
    expect(within(table).getAllByText('₹1,500')).toHaveLength(2)
    expect(within(table).getByText('Not collected')).toBeInTheDocument()
    expect(within(table).getAllByText(/Test Admin/).length).toBeGreaterThan(0)
  })

  it('records a collection with the warden confirmation: nothing is sent until the form is complete', async () => {
    const { user, calls } = await open(
      '/accommodation/cash',
      {
        [LIST]: list([]),
        [`GET ${APP}`]: found([person(), person({ position: 2, full_name: 'Uni Student', category: 'University campus', charge_paise: 0 })]),
        [`POST ${APP}`]: { status: 201, json: { ok: true, ref: 'CS-CCCCCCCC' } },
      },
      'Cash records',
    )
    await user.type(await screen.findByLabelText('Application reference'), REF)
    await user.click(screen.getByRole('button', { name: 'Find people' }))
    expect(await screen.findByText(/nothing to record/)).toBeInTheDocument()
    const people = screen.getByLabelText('Person')
    expect(within(people).queryByRole('option', { name: 'Uni Student' })).not.toBeInTheDocument() // ₹0: no record
    await user.selectOptions(people, '1')
    await user.click(screen.getByRole('button', { name: 'Record' }))
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    expect(await screen.findByText('Enter the amount the warden confirmed, for example 1500 or 1500.50.')).toBeInTheDocument()
    await user.type(screen.getByLabelText('Amount confirmed by the warden (rupees)'), '1500')
    await user.type(screen.getByLabelText("Warden's name"), 'Mr Warden')
    await user.click(screen.getByRole('button', { name: 'Record' }))
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    await user.click(screen.getByLabelText('The hostel warden stated this amount'))
    await user.click(screen.getByRole('button', { name: 'Record' }))
    expect(await screen.findByText('Recorded as CS-CCCCCCCC.')).toBeInTheDocument()
    const post = calls.find((c) => c.method === 'POST')
    expect(post?.body).toMatchObject({ occupant: 1, kind: 'COLLECTION', amount_paise: 150000, status: 'COLLECTED', warden_name: 'Mr Warden', warden_confirmed: true })
  })

  it('a refund needs the person who paid it out and a reason', async () => {
    const { user, calls } = await open(
      '/accommodation/cash',
      { [LIST]: list([]), [`GET ${APP}`]: found([person({ held_paise: 150000 })]), [`POST ${APP}`]: { status: 201, json: { ok: true, ref: 'CS-DDDDDDDD' } } },
      'Cash records',
    )
    await user.type(await screen.findByLabelText('Application reference'), REF)
    await user.click(screen.getByRole('button', { name: 'Find people' }))
    await user.selectOptions(await screen.findByLabelText('Person'), '1')
    await user.selectOptions(screen.getByLabelText('What happened'), 'REFUND')
    await user.type(screen.getByLabelText('Amount confirmed by the warden (rupees)'), '500')
    await user.type(screen.getByLabelText("Warden's name"), 'Mr Warden')
    await user.click(screen.getByLabelText('The hostel warden stated this amount'))
    await user.click(screen.getByRole('button', { name: 'Record' }))
    expect(await screen.findByText('Give the person who paid it out.')).toBeInTheDocument()
    expect(screen.getByText('Give a reason of at least 5 characters.')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    await user.type(screen.getByLabelText('Person who paid it out'), 'Mr Warden')
    await user.type(screen.getByLabelText('Reason'), 'Left a day early')
    await user.click(screen.getByRole('button', { name: 'Record' }))
    expect(await screen.findByText('Recorded as CS-DDDDDDDD.')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')?.body).toMatchObject({ kind: 'REFUND', amount_paise: 50000, responsible_name: 'Mr Warden', reason: 'Left a day early' })
  })

  it('shows a refusal from the server inline', async () => {
    const { user } = await open(
      '/accommodation/cash',
      {
        [LIST]: list([]),
        [`GET ${APP}`]: found([person()]),
        [`POST ${APP}`]: { status: 409, json: envelope('VALIDATION_FAILED', 'Invalid.', { occupant: 'This person already has a cash record.' }) },
      },
      'Cash records',
    )
    await user.type(await screen.findByLabelText('Application reference'), REF)
    await user.click(screen.getByRole('button', { name: 'Find people' }))
    await user.selectOptions(await screen.findByLabelText('Person'), '1')
    await user.type(screen.getByLabelText('Amount confirmed by the warden (rupees)'), '1500')
    await user.type(screen.getByLabelText("Warden's name"), 'Mr Warden')
    await user.click(screen.getByLabelText('The hostel warden stated this amount'))
    await user.click(screen.getByRole('button', { name: 'Record' }))
    expect(await screen.findByText('This person already has a cash record.')).toBeInTheDocument()
  })

  it('cancels a record only with a reason, and there is no way to edit or delete one', async () => {
    const CANCEL = 'POST /api/admin/accommodation/cash/CS-AAAAAAAA/cancel'
    const { user, calls } = await open('/accommodation/cash', { [LIST]: list([entry()]), [CANCEL]: { json: { ok: true } } }, 'Cash records')
    expect(screen.queryByRole('button', { name: /edit|delete/i })).not.toBeInTheDocument()
    await user.click(await screen.findByRole('button', { name: 'Cancel CS-AAAAAAAA' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Cancel this record' }))
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    await user.type(within(dialog).getByLabelText('Reason'), 'Typed the wrong amount')
    await user.click(within(dialog).getByRole('button', { name: 'Cancel this record' }))
    await screen.findByRole('table', { name: 'Cash records' })
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ reason: 'Typed the wrong amount' })
  })

  it('marks a promised amount collected with the warden receipt confirmed', async () => {
    const DONE = 'POST /api/admin/accommodation/cash/CS-BBBBBBBB/collected'
    const { user, calls } = await open('/accommodation/cash', { [LIST]: list([entry({ ref: 'CS-BBBBBBBB', status: 'NOT_COLLECTED', collection_date: null })]), [DONE]: { json: { ok: true } } }, 'Cash records')
    await user.click(await screen.findByRole('button', { name: 'Mark collected CS-BBBBBBBB' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Mark collected' }))
    expect(await within(dialog).findByText('Confirm that the hostel warden received this cash.')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    await user.click(within(dialog).getByLabelText('The hostel warden received this cash'))
    await user.click(within(dialog).getByRole('button', { name: 'Mark collected' }))
    await screen.findByRole('table', { name: 'Cash records' })
    expect(calls.find((c) => c.method === 'POST')?.body).toMatchObject({ warden_confirmed: true })
  })

  it('is for the Admin only', async () => {
    const { calls } = await open('/accommodation/cash', {}, 'No access', 'COIN_MANAGER')
    expect(calls.filter((c) => c.path.includes('/admin/accommodation'))).toEqual([])
  })
})
