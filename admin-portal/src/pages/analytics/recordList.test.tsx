import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { RecordList } from '../../api/analytics'
import { installFetch } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { meAs } from '../../test/events'
import { renderApp } from '../../test/render'

// FR-ANL-3 / AT-ANL-06: the generic record list every other figure drills to. Fake references only.

const AT = '2027-02-18T10:00:00+05:30'
const BASE = 'GET /api/admin/analytics/records'

const answer = (over: Partial<RecordList>): Handler => ({
  json: {
    ok: true, dataset: 'payments', title: 'Payments', computed_at: AT, count: 1, next: null, previous: null,
    columns: [
      { key: 'ref', label: 'Payment', unit: 'text' },
      { key: 'amount_paise', label: 'Amount', unit: 'paise' },
      { key: 'created_at', label: 'Created', unit: 'time' },
    ],
    total: 10000, total_column: 'amount_paise', matched: null, matched_column: null,
    results: [{ ref: 'PY-AAAAAAAA', amount_paise: 10000, created_at: AT }],
    ...over,
  },
})

async function open(path: string, routes: Record<string, Handler>, heading: string) {
  const fetched = installFetch({ 'GET /api/auth/me': meAs('ADMIN'), ...routes })
  renderApp(path)
  await screen.findByRole('heading', { level: 1, name: heading })
  return fetched
}

describe('record lists', () => {
  it('asks with the drill filters and shows the server columns, count and total', async () => {
    await open('/reports/records/payments?status=success', { [`${BASE}/payments?status=success`]: answer({}) }, 'Payments')
    const table = await screen.findByRole('table', { name: 'Payments' })
    expect(within(table).getByText('PY-AAAAAAAA')).toBeInTheDocument()
    expect(within(table).getByText('\u20B9100')).toBeInTheDocument()
    expect(screen.getByText('1 records. Amount in total: \u20B9100.')).toBeInTheDocument()
    expect(screen.getByText('Filtered by status: success.')).toBeInTheDocument()
    expect(screen.getByText(/Computed at 10:00:00/)).toBeInTheDocument()
  })

  it('shows the matched count of a rate, flags and empty values, and pages keeping the filters', async () => {
    const rate = answer({
      dataset: 'registrations', title: 'Registrations', count: 51, total: null, total_column: null,
      matched: 3, matched_column: 'checked_in',
      columns: [
        { key: 'ref', label: 'Registration', unit: 'text' },
        { key: 'team', label: 'Team', unit: 'text' },
        { key: 'checked_in', label: 'Checked in', unit: 'flag' },
      ],
      results: [{ ref: 'RG-AAAAAAAA', team: null, checked_in: true }],
    })
    const { calls } = await open(
      '/reports/records/registrations?set=confirmed',
      { [`${BASE}/registrations?set=confirmed`]: rate, [`${BASE}/registrations?set=confirmed&page=2`]: rate },
      'Registrations',
    )
    expect(await screen.findByText('51 records. Checked in: 3.')).toBeInTheDocument()
    const table = screen.getByRole('table', { name: 'Registrations' })
    expect(within(table).getByText('Yes')).toBeInTheDocument()
    expect(within(table).getByText('\u2014')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Next' }))
    await waitFor(() => expect(calls.some((c) => c.path.endsWith('registrations?set=confirmed&page=2'))).toBe(true))
  })

  it('shows the server refusal with Retry', async () => {
    const refused: Handler = { status: 403, json: { ok: false, code: 'FORBIDDEN', message: 'You may not read these records.', errors: {} } }
    await open('/reports/records/accounts', { [`${BASE}/accounts`]: refused }, 'Records')
    expect(await screen.findByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })

  it('says when no record matches', async () => {
    await open('/reports/records/payments', { [`${BASE}/payments`]: answer({ count: 0, total: 0, results: [] }) }, 'Payments')
    expect(await screen.findByText('No records match.')).toBeInTheDocument()
  })
})
