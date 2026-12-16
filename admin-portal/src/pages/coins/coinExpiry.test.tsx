import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Role } from '../../api/types'
import { installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// Slice 4.11b2 (CONVENTIONS 9r; FR-TOP-20, 20a, 20b; ED-C6, ED-C25): the coin expiry cohort screen. Fake values only.

const BASE = '/api/admin/coins/expiry'
const AT = '2027-02-20T10:00:00+05:30'
const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const page = (results: unknown[], count = results.length): Handler => ({ json: { ok: true, count, next: null, previous: null, results } })
const cohort = { id: 'XC-AAAAAAAA', name: 'Campus one', participant_type: 'NMIMS', campus_id: 3, created_at: AT }
const run = (over: Record<string, unknown> = {}) => ({
  id: 'XR-AAAAAAAA', kind: 'COHORT', state: 'DONE', expiry_at: null, cohort_id: cohort.id, reason: 'fake run reason',
  dry_run_count: 4, dry_run_total: 90, affected_count: 4, total_expired: 90, created_at: AT, completed_at: AT, ...over,
})
const dry = (count: number, total: number): Handler => ({ json: { ok: true, cohort, dry_run: { count, total } } })
const DRY = `GET ${BASE}/cohorts/${cohort.id}/dry-run`
const APPLY = `POST ${BASE}/cohorts/${cohort.id}/apply`
const base = (over: Record<string, Handler> = {}): Record<string, Handler> => ({
  'GET /api/auth/me': meAs('ADMIN'),
  'GET /api/admin/campuses?page_size=200': page([{ id: 3, name: 'Fake Campus' }]),
  [`GET ${BASE}/cohorts?page=1&page_size=25`]: page([cohort]),
  [`GET ${BASE}/runs?page=1&page_size=25`]: page([]),
  [`GET ${BASE}/runs?page=1&page_size=100`]: page([]),
  ...over,
})
async function open(routes: Record<string, Handler>) {
  setCsrfCookie('tok')
  const fetch = installFetch(routes)
  const user = userEvent.setup()
  renderApp('/coins/expiry')
  await screen.findByRole('heading', { level: 1, name: 'Coin expiry' })
  return { ...fetch, user }
}
const dryRunButton = () => screen.findByRole('button', { name: 'Dry run: Campus one' })
async function confirm(user: ReturnType<typeof userEvent.setup>, reason: string) {
  await user.click(await screen.findByRole('button', { name: 'Apply expiry' }))
  const dialog = within(screen.getByRole('dialog', { name: 'Apply expiry to Campus one' }))
  if (reason !== '') await user.type(dialog.getByLabelText('Reason'), reason)
  await user.click(dialog.getByRole('button', { name: 'Expire these coins' }))
  return dialog
}
const posts = (calls: { method: string; path: string }[]) => calls.filter((c) => c.method === 'POST')

describe('gating (FR-TOP-20a: Admin only)', () => {
  it.each<Role>(['COIN_MANAGER', 'EVENT_COORDINATOR', 'VOLUNTEER', 'VENDOR', 'SIDEQUEST_MANAGER'])('%s sees "No access", no link and no request', async (role) => {
    setCsrfCookie('tok')
    const { calls } = installFetch({ 'GET /api/auth/me': meAs(role) })
    renderApp('/coins/expiry')
    await screen.findByRole('heading', { level: 1, name: 'No access' })
    expect(screen.queryByRole('link', { name: 'Coin expiry' })).not.toBeInTheDocument()
    expect(calls.filter((c) => c.path.includes('/admin/'))).toHaveLength(0)
  })
  it("shows the server's refusal when the backend answers 403", async () => {
    const no: Handler = { status: 403, json: { ok: false, code: 'FORBIDDEN', message: 'Only an Admin may do this.' } }
    await open(base({ [`GET ${BASE}/cohorts?page=1&page_size=25`]: no, [`GET ${BASE}/runs?page=1&page_size=25`]: no }))
    expect(await screen.findAllByText('Only an Admin may do this.')).toHaveLength(2)
    expect(screen.queryByRole('button', { name: /^Dry run/ })).not.toBeInTheDocument()
  })
})

describe('cohorts', () => {
  it('lists a cohort by its stored attributes, with the campus name', async () => {
    await open(base())
    expect(await screen.findByRole('cell', { name: 'NMIMS, Fake Campus' })).toBeInTheDocument()
  })
  it('creates an NMIMS campus cohort with exactly those fields and CSRF', async () => {
    const { user, calls } = await open(base({ [`POST ${BASE}/cohorts`]: { status: 201, json: { ok: true, cohort } } }))
    await user.type(screen.getByLabelText('Name'), '  Campus one ')
    await user.selectOptions(screen.getByLabelText('Participant type'), 'NMIMS')
    await user.selectOptions(screen.getByLabelText('Campus'), '3')
    await user.click(screen.getByRole('button', { name: 'Create cohort' }))
    await waitFor(() => expect(posts(calls)).toHaveLength(1))
    const post = calls.find((c) => c.method === 'POST')
    expect(post?.body).toEqual({ name: 'Campus one', participant_type: 'NMIMS', campus_id: 3 })
    expect(post?.headers.get('X-CSRFToken')).toBe('tok')
    expect(await screen.findByText('Cohort Campus one created.')).toBeInTheDocument()
  })
  it('offers no campus for external participants and shows the server field error', async () => {
    const refusal: Handler = { status: 409, json: { ok: false, code: 'VALIDATION_FAILED', message: 'x', errors: { name: 'A cohort with that name already exists.' } } }
    const { user, calls } = await open(base({ [`POST ${BASE}/cohorts`]: refusal }))
    await user.type(screen.getByLabelText('Name'), 'Outside')
    await user.selectOptions(screen.getByLabelText('Participant type'), 'EXTERNAL')
    expect(screen.queryByLabelText('Campus')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Create cohort' }))
    expect(await screen.findByText('A cohort with that name already exists.')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ name: 'Outside', participant_type: 'EXTERNAL' })
    expect(screen.getByLabelText('Name')).toHaveValue('Outside')
  })
})

describe('dry run and apply', () => {
  it('a dry run posts nothing; a cohort of one is shown and may be applied (ED-C25: no minimum)', async () => {
    const { user, calls } = await open(base({ [DRY]: dry(1, 5) }))
    await user.click(await dryRunButton())
    const section = within(await screen.findByRole('region', { name: 'Dry run: Campus one' }))
    expect(section.getByRole('status')).toHaveTextContent('Participants affected: 1. Coins that would expire: 5.')
    expect(section.getByRole('button', { name: 'Apply expiry' })).toBeEnabled()
    expect(posts(calls)).toHaveLength(0)
  })
  it('warns when a run is still running for this cohort, and only for this cohort', async () => {
    const other = run({ id: 'XR-CCCCCCCC', state: 'RUNNING', cohort_id: 'XC-BBBBBBBB' })
    let mine = false
    const { user } = await open(
      base({ [DRY]: dry(4, 90), [`GET ${BASE}/runs?page=1&page_size=100`]: () => page(mine ? [other, run({ state: 'RUNNING' })] : [other]) as object }),
    )
    await user.click(await dryRunButton())
    const section = await screen.findByRole('region', { name: 'Dry run: Campus one' })
    expect(within(section).queryByRole('alert')).not.toBeInTheDocument()
    mine = true
    await user.click(await dryRunButton())
    expect(await screen.findByText(/Expiry XR-AAAAAAAA is still running for this cohort\. These figures/)).toBeInTheDocument()
  })
  it('offers no apply when nothing would expire', async () => {
    const { user } = await open(base({ [DRY]: dry(0, 0) }))
    await user.click(await dryRunButton())
    expect(await screen.findByText('Nothing would expire for this cohort.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Apply expiry' })).not.toBeInTheDocument()
  })
  it('requires a reason before it sends anything', async () => {
    const { user, calls } = await open(base({ [DRY]: dry(4, 90) }))
    await user.click(await dryRunButton())
    const dialog = await confirm(user, '')
    expect(dialog.getByText('A reason is required.')).toBeInTheDocument()
    expect(posts(calls)).toHaveLength(0)
  })
  it("applies with the reason, the dry run's figures and an Idempotency-Key, then reloads the runs", async () => {
    let applied = false
    const { user, calls } = await open(
      base({
        [DRY]: dry(4, 90),
        [APPLY]: () => {
          applied = true
          return { status: 202, json: { ok: true, run: run({ state: 'RUNNING' }) } }
        },
        [`GET ${BASE}/runs?page=1&page_size=25`]: () => page(applied ? [run({ state: 'RUNNING', affected_count: null, total_expired: null, completed_at: null })] : []) as object,
      }),
    )
    await user.click(await dryRunButton())
    await confirm(user, 'fake reason')
    expect(await screen.findByText('Expiry XR-AAAAAAAA started for Campus one.')).toBeInTheDocument()
    const post = calls.find((c) => c.method === 'POST')
    expect(post?.body).toEqual({ reason: 'fake reason', confirm_count: 4, confirm_total: 90 })
    expect(post?.headers.get('Idempotency-Key')).toMatch(/^[A-Za-z0-9_-]{8,64}$/)
    expect(post?.headers.get('X-CSRFToken')).toBe('tok')
    expect(await screen.findByRole('cell', { name: 'Not finished' })).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: /^Dry run/ })).not.toBeInTheDocument()
  })
  it('reuses the key when the same request is retried after a network failure', async () => {
    let attempts = 0
    const { user, calls } = await open(
      base({ [DRY]: dry(4, 90), [APPLY]: () => (++attempts === 1 ? { networkError: true } : { json: { ok: true, run: run() } }) }),
    )
    await user.click(await dryRunButton())
    const dialog = await confirm(user, 'fake reason')
    expect(await dialog.findByText(/Could not reach the server/)).toBeInTheDocument()
    await user.click(dialog.getByRole('button', { name: 'Expire these coins' }))
    await waitFor(() => expect(posts(calls)).toHaveLength(2))
    const [first, second] = calls.filter((c) => c.method === 'POST')
    expect(second?.headers.get('Idempotency-Key')).toBe(first?.headers.get('Idempotency-Key'))
  })
  it('on stale figures (409) applies nothing, runs the dry run again and asks for a new confirmation', async () => {
    let reads = 0
    const stale: Handler = { status: 409, json: { ok: false, code: 'VALIDATION_FAILED', message: 'The dry run no longer matches; repeat it and confirm the new figures.', errors: { confirm_total: 'x' } } }
    const { user, calls } = await open(base({ [DRY]: () => (++reads === 1 ? dry(4, 90) : dry(5, 120)) as object, [APPLY]: stale }))
    await user.click(await dryRunButton())
    await confirm(user, 'fake reason')
    expect(await screen.findByText(/Nothing was expired/)).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    const section = await screen.findByRole('region', { name: 'Dry run: Campus one' })
    expect(within(section).getByRole('status')).toHaveTextContent('Participants affected: 5. Coins that would expire: 120.')
    expect(posts(calls)).toHaveLength(1)
  })
})

describe('runs', () => {
  it('shows the scheduled sweep and a finished cohort run with their totals', async () => {
    const global = run({ id: 'XR-BBBBBBBB', kind: 'GLOBAL', cohort_id: null, expiry_at: AT, dry_run_count: null, dry_run_total: null, state: 'SUPERSEDED', affected_count: 2, total_expired: 7 })
    await open(base({ [`GET ${BASE}/runs?page=1&page_size=25`]: page([run(), global]) }))
    expect(await screen.findByRole('cell', { name: 'Everyone (scheduled)' })).toBeInTheDocument()
    expect(screen.getByRole('cell', { name: 'Superseded' })).toBeInTheDocument()
    expect(screen.getByRole('cell', { name: '2 participants, 7 coins' })).toBeInTheDocument()
    expect(screen.getAllByRole('cell', { name: '4 participants, 90 coins' })).toHaveLength(2)
  })
})
