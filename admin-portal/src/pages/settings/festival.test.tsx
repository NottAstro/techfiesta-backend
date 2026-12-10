import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Role } from '../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler, Reply } from '../../test/fetchMock'
import { fakeAccount, fakeFestival } from '../../test/fixtures'
import { renderApp } from '../../test/render'

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const cfg = (body: unknown, status = 200): Reply => ({ status, json: body })

async function open(path: string, routes: Record<string, Handler> = {}, body: unknown = fakeFestival(), heading = 'Festival') {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': meAs('ADMIN'), 'GET /api/admin/config': cfg(body), ...routes })
  const user = userEvent.setup()
  renderApp(path)
  await screen.findByRole('heading', { name: heading })
  await screen.findByLabelText('Reason')
  return { ...fetch, user }
}
const save = (user: ReturnType<typeof userEvent.setup>) => user.click(screen.getByRole('button', { name: 'Save festival' }))
const patches = (calls: Array<{ method: string; body: unknown }>) => calls.filter((c) => c.method === 'PATCH')

describe('access', () => {
  it.each(['EVENT_COORDINATOR', 'VOLUNTEER'] as Role[])('%s sees No access and no config request for every festival page', async (role) => {
    for (const path of ['/settings/festival', '/settings/festival/days', '/settings/campuses', '/settings/categories']) {
      const { calls } = { calls: installFetch({ 'GET /api/auth/me': meAs(role) }).calls }
      const view = renderApp(path)
      expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
      expect(calls.filter((c) => c.path !== '/api/auth/me')).toEqual([])
      view.unmount()
    }
  })
  it('the Settings page links to the four sections', async () => {
    setCsrfCookie('tok')
    installFetch({ 'GET /api/auth/me': meAs('ADMIN'), 'GET /api/admin/config': cfg(fakeFestival()) })
    renderApp('/settings')
    const nav = await screen.findByRole('navigation', { name: 'Settings sections' })
    for (const name of ['Festival', 'Festival days', 'Campuses', 'Event categories']) expect(within(nav).getByRole('link', { name })).toBeInTheDocument()
  })
})

describe('Festival screen', () => {
  it('renders from the API shape', async () => {
    await open('/settings/festival')
    expect(screen.getByLabelText('Start date')).toHaveValue('2027-02-18')
    expect(screen.getByLabelText('End date')).toHaveValue('2027-02-21')
    expect(screen.getByLabelText(/Timings are provisional/)).toBeChecked()
    expect(screen.getByLabelText('Name')).toHaveValue('')
    expect(screen.getByLabelText('Link 1 label')).toHaveValue('Instagram')
    expect(screen.getByLabelText('Link 1 address')).toHaveValue('https://example.test/tf')
    expect(screen.getByText(/Version 7\./)).toBeInTheDocument()
    expect(screen.getByLabelText('Reason')).toHaveAccessibleDescription(/Never include passwords/)
  })

  it('shows the server 403 without retry', async () => {
    setCsrfCookie('tok')
    installFetch({ 'GET /api/auth/me': meAs('ADMIN'), 'GET /api/admin/config': { status: 403, json: envelope('FORBIDDEN', 'Only an Admin may do this.') } })
    renderApp('/settings/festival')
    expect(await screen.findByRole('alert')).toHaveTextContent('Only an Admin may do this.')
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
  })

  it('shows loading, then an error with retry', async () => {
    setCsrfCookie('tok')
    installFetch({ 'GET /api/auth/me': meAs('ADMIN'), 'GET /api/admin/config': { networkError: true } })
    renderApp('/settings/festival')
    expect(await screen.findByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })

  it('sends only changed keys with version and reason, then shows the new version', async () => {
    const { user, calls } = await open('/settings/festival', { 'PATCH /api/admin/config': cfg(fakeFestival({ theme: 'Neon' }, 4, 8)) })
    await user.type(screen.getByLabelText('Theme'), 'Neon')
    await user.type(screen.getByLabelText('Reason'), 'set theme')
    await save(user)
    expect(await screen.findByText('Festival saved. Now at version 8.')).toBeInTheDocument()
    expect(patches(calls)[0]?.body).toEqual({ version: 7, reason: 'set theme', theme: 'Neon' })
    expect(screen.getByLabelText('Reason')).toHaveValue('')
    expect(screen.getByText(/Version 8\./)).toBeInTheDocument()
  })

  it('sends empty text as null and the whole social_links list when it changes', async () => {
    const { user, calls } = await open('/settings/festival', { 'PATCH /api/admin/config': cfg(fakeFestival({}, 4, 8)) }, fakeFestival({ city: 'Mumbai' }))
    await user.clear(screen.getByLabelText('City'))
    await user.click(screen.getByRole('button', { name: 'Add link' }))
    await user.type(screen.getByLabelText('Link 2 label'), 'Web')
    await user.type(screen.getByLabelText('Link 2 address'), 'https://example.test/w')
    await user.click(screen.getByRole('button', { name: 'Move link 2 up' }))
    await user.type(screen.getByLabelText('Reason'), 'r')
    await save(user)
    await waitFor(() => expect(patches(calls)).toHaveLength(1))
    expect(patches(calls)[0]?.body).toEqual({
      version: 7,
      reason: 'r',
      city: null,
      social_links: [
        { label: 'Web', url: 'https://example.test/w' },
        { label: 'Instagram', url: 'https://example.test/tf' },
      ],
    })
  })

  it('removes a link and Clear dates sends both dates as null', async () => {
    const { user, calls } = await open('/settings/festival', { 'PATCH /api/admin/config': cfg(fakeFestival({ social_links: [] }, 0, 8)) })
    await user.click(screen.getByRole('button', { name: 'Remove link 1' }))
    await user.click(screen.getByRole('button', { name: 'Clear dates' }))
        expect(screen.getByText(/Saving removes days 1, 2, 3, 4/)).toBeInTheDocument()
    await user.type(screen.getByLabelText('Reason'), 'r')
    await save(user)
    await waitFor(() => expect(patches(calls)).toHaveLength(1))
    expect(patches(calls)[0]?.body).toEqual({ version: 7, reason: 'r', festival_start_date: null, festival_end_date: null, social_links: [] })
  })

  it('says scheduled slots move when the count is kept', async () => {
    const { user } = await open('/settings/festival')
    await user.clear(screen.getByLabelText('Start date'))
    await user.type(screen.getByLabelText('Start date'), '2027-03-01')
    await user.clear(screen.getByLabelText('End date'))
    await user.type(screen.getByLabelText('End date'), '2027-03-04')
    expect(screen.getByText('Scheduled slots move with their day numbers.')).toBeInTheDocument()
  })

  it('needs a reason and a change, and rejects non-https links, with no request', async () => {
    const { user, calls } = await open('/settings/festival')
    await save(user)
    expect(screen.getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
    await user.type(screen.getByLabelText('Reason'), 'r')
    await save(user)
    expect(await screen.findByRole('alert')).toHaveTextContent('Change at least one field.')
    await user.clear(screen.getByLabelText('Link 1 address'))
    await user.type(screen.getByLabelText('Link 1 address'), 'http://example.test')
    await save(user)
    const url = screen.getByLabelText('Link 1 address')
    expect(url).toHaveAccessibleDescription('Enter an https:// address.')
    expect(url).toHaveAttribute('aria-invalid', 'true')
    expect(patches(calls)).toHaveLength(0)
  })

  it('maps errors.<field> including list paths onto inputs and focuses the first invalid one', async () => {
    const errors = { 'social_links[0].url': 'Use an https URL.', 'social_links[0].label': 'Too long.', festival_end_date: 'End must not be before start.', reason: 'Too long.' }
    const { user } = await open('/settings/festival', { 'PATCH /api/admin/config': { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', errors) } })
    await user.type(screen.getByLabelText('Theme'), 'x')
    await user.type(screen.getByLabelText('Reason'), 'r')
    await save(user)
    expect(await screen.findByLabelText('Link 1 address')).toHaveAccessibleDescription('Use an https URL.')
    expect(screen.getByLabelText('Link 1 label')).toHaveAccessibleDescription('Too long.')
    expect(screen.getByLabelText('End date')).toHaveAccessibleDescription(/End must not be before start\./)
    expect(screen.getByLabelText('Reason')).toHaveAccessibleDescription(/Too long\./)
    await waitFor(() => expect(screen.getByLabelText('End date')).toHaveFocus())
  })

  it('shows a Clear dates refusal against the date input with the named events', async () => {
    const msg = 'Day 1 has schedule slots for: Opening Show. Move or remove them first.'
    const { user } = await open('/settings/festival', { 'PATCH /api/admin/config': { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { festival_end_date: msg }) } })
    await user.click(screen.getByRole('button', { name: 'Clear dates' }))
    await user.type(screen.getByLabelText('Reason'), 'r')
    await save(user)
    await waitFor(() => expect(screen.getByLabelText('End date')).toHaveAccessibleDescription(new RegExp('Opening Show')))
  })

  it('on 409 reloads, keeps the edits, names the differing fields and uses the new version next', async () => {
    let n = 0
    let gets = 0
    const { user, calls } = await open(
      '/settings/festival',
      {
        'GET /api/admin/config': (): Reply => {
          gets += 1
          return cfg(gets === 1 ? fakeFestival() : fakeFestival({ host: 'NMIMS' }, 4, 9))
        },
        'PATCH /api/admin/config': (): Reply => {
          n += 1
          return n === 1 ? { status: 409, json: envelope('VALIDATION_FAILED', 'Stale.', { version: 'Changed elsewhere.' }) } : cfg(fakeFestival({ host: 'NMIMS', theme: 'Neon' }, 4, 10))
        },
      },
    )
    await user.type(screen.getByLabelText('Theme'), 'Neon')
    await user.type(screen.getByLabelText('Reason'), 'r')
    await save(user)
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Changed by someone else')
    expect(alert).toHaveTextContent('Fields that differ: Host.')
    expect(screen.getByLabelText('Theme')).toHaveValue('Neon')
    expect(screen.getByText(/Version 9\./)).toBeInTheDocument()
    await waitFor(() => expect(within(alert).getByText(/Changed by someone else/)).toHaveFocus())
    await save(user)
    await screen.findByText('Festival saved. Now at version 10.')
    expect(patches(calls)[1]?.body).toEqual({ version: 9, reason: 'r', theme: 'Neon' }) // host adopted the fresh value, not overwritten
  })

  it('shows a 429 countdown', async () => {
    const { user } = await open('/settings/festival', { 'PATCH /api/admin/config': { status: 429, headers: { 'Retry-After': '30' }, json: envelope('RATE_LIMITED', 'Slow down.') } })
    await user.type(screen.getByLabelText('Theme'), 'x')
    await user.type(screen.getByLabelText('Reason'), 'r')
    await save(user)
    // The announcement is fixed when the 429 arrives; the visible "Wait Ns" ticks every second, so matching
    // the bare number was flaky under load (found during the slice 4.3 portal run).
    expect(await screen.findByText(/You can try again in 30 seconds/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save festival' })).toBeDisabled()
  })
})

describe('Festival days screen', () => {
  it('renders one labelled row per day with its date', async () => {
    await open('/settings/festival/days', {}, fakeFestival(), 'Festival days')
    expect(screen.getByLabelText('Day 1 label (2027-02-18)')).toHaveValue('Opening')
    expect(screen.getByLabelText('Day 2 label (2027-02-19)')).toHaveValue('')
    expect(screen.getAllByRole('listitem').length).toBeGreaterThanOrEqual(4)
  })

  it('explains Set the dates first when there are no days', async () => {
    setCsrfCookie('tok')
    installFetch({ 'GET /api/auth/me': meAs('ADMIN'), 'GET /api/admin/config': cfg(fakeFestival({}, 0)) })
    renderApp('/settings/festival/days')
    expect(await screen.findByText(/Set the dates first/)).toBeInTheDocument()
    expect(screen.queryByLabelText('Reason')).not.toBeInTheDocument()
  })

  it('sends the full day_labels list, length equal to the days, empties as null', async () => {
    const { user, calls } = await open('/settings/festival/days', { 'PATCH /api/admin/config': cfg(fakeFestival({ day_labels: ['Opening', 'Two', null, 'Finale'] }, 4, 8)) }, fakeFestival(), 'Festival days')
    await user.type(screen.getByLabelText(/Day 2 label/), 'Two')
    await user.type(screen.getByLabelText(/Day 4 label/), 'Finale')
    await user.type(screen.getByLabelText('Reason'), 'labels')
    await user.click(screen.getByRole('button', { name: 'Save day labels' }))
    expect(await screen.findByText('Day labels saved. Now at version 8.')).toBeInTheDocument()
    expect(patches(calls)[0]?.body).toEqual({ version: 7, reason: 'labels', day_labels: ['Opening', 'Two', null, 'Finale'] })
    expect(screen.getByLabelText(/Day 2 label/)).toHaveValue('Two')
  })

  it('requires a reason and a change; maps day_labels[i] errors to the row', async () => {
    const { user, calls } = await open('/settings/festival/days', { 'PATCH /api/admin/config': { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { 'day_labels[2]': 'At most 40 characters.' }) } }, fakeFestival(), 'Festival days')
    await user.click(screen.getByRole('button', { name: 'Save day labels' }))
    expect(screen.getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
    await user.type(screen.getByLabelText('Reason'), 'r')
    await user.click(screen.getByRole('button', { name: 'Save day labels' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Change at least one label.')
    expect(patches(calls)).toHaveLength(0)
    await user.type(screen.getByLabelText(/Day 3 label/), 'x')
    await user.click(screen.getByRole('button', { name: 'Save day labels' }))
    await waitFor(() => expect(screen.getByLabelText(/Day 3 label/)).toHaveAccessibleDescription(/At most 40 characters\./))
    await waitFor(() => expect(screen.getByLabelText(/Day 3 label/)).toHaveFocus())
  })

  it('on 409 reloads and keeps typed labels', async () => {
    let gets = 0
    const { user } = await open(
      '/settings/festival/days',
      {
        'GET /api/admin/config': (): Reply => cfg((gets += 1) === 1 ? fakeFestival() : fakeFestival({ day_labels: ['Opening', null, 'Mid', null] }, 4, 9)),
        'PATCH /api/admin/config': { status: 409, json: envelope('VALIDATION_FAILED', 'Stale.', { version: 'x' }) },
      },
      undefined,
      'Festival days',
    )
    await user.type(screen.getByLabelText(/Day 2 label/), 'Two')
    await user.type(screen.getByLabelText('Reason'), 'r')
    await user.click(screen.getByRole('button', { name: 'Save day labels' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Fields that differ: Day labels.')
    expect(screen.getByLabelText(/Day 2 label/)).toHaveValue('Two')
    expect(screen.getByText(/Version 9\./)).toBeInTheDocument()
  })
})
