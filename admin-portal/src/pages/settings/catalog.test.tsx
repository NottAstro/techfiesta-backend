import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Role } from '../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler, Reply } from '../../test/fetchMock'
import { fakeAccount, fakeCatalogItem } from '../../test/fixtures'
import { renderApp } from '../../test/render'

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const list = (rows: unknown[]): Reply => ({ json: { ok: true, count: rows.length, next: null, previous: null, results: rows } })

const KINDS = [
  { path: '/settings/campuses', api: '/api/admin/campuses', title: 'Campuses', key: 'campus', note: 'Not offered at signup', add: 'Add campus' },
  { path: '/settings/categories', api: '/api/admin/event-categories', title: 'Event categories', key: 'category', note: 'Not offered for new events', add: 'Add event category' },
] as const

async function open(path: string, routes: Record<string, Handler>, title: string) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': meAs('ADMIN'), ...routes })
  const user = userEvent.setup()
  renderApp(path)
  await screen.findByRole('heading', { name: title })
  return { ...fetch, user }
}

describe.each(KINDS)('$title', (k) => {
  const url = `GET ${k.api}?page=1&page_size=25`
  const rows = [fakeCatalogItem(1, 'North', { display_order: 0 }), fakeCatalogItem(2, 'South', { is_active: false })]

  it('renders rows from the API shape, with the note on inactive rows', async () => {
    await open(k.path, { [url]: list(rows) }, k.title)
    const table = await screen.findByRole('table', { name: k.title })
    expect(within(table).getByText('North')).toBeInTheDocument()
    expect(within(table).getByText(`(${k.note})`)).toBeInTheDocument()
    expect(within(table).getAllByRole('row')).toHaveLength(3)
    expect(screen.getByRole('button', { name: 'Reactivate South' })).toBeInTheDocument()
  })

  it('has an empty state and an error state with retry', async () => {
    await open(k.path, { [url]: list([]) }, k.title)
    expect(await screen.findByText(`No ${k.title.toLowerCase()} yet.`)).toBeInTheDocument()
  })

  it('shows an error with retry on a network failure', async () => {
    await open(k.path, { [url]: { networkError: true } }, k.title)
    expect(await screen.findByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })

  it('passes the active filter', async () => {
    const { user, calls } = await open(k.path, { [url]: list(rows), [`GET ${k.api}?page=1&page_size=25&active=false`]: list([rows[1]]) }, k.title)
    await screen.findByRole('table')
    await user.selectOptions(screen.getByLabelText('Show'), 'false')
    await waitFor(() => expect(calls.some((c) => c.path.endsWith('active=false'))).toBe(true))
  })

  it('adds with name, order and reason; reloads the list; announces', async () => {
    let posted = false
    const { user, calls } = await open(
      k.path,
      {
        [url]: (): Reply => list(posted ? [...rows, fakeCatalogItem(3, 'East')] : rows),
        [`POST ${k.api}`]: (): Reply => {
          posted = true
          return { status: 201, json: { ok: true, [k.key]: fakeCatalogItem(3, 'East') } }
        },
      },
      k.title,
    )
    await user.click(await screen.findByRole('button', { name: k.add }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Name'), 'East')
    await user.clear(within(dialog).getByLabelText('Display order'))
    await user.type(within(dialog).getByLabelText('Display order'), '5')
    expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/Never include passwords/)
    await user.type(within(dialog).getByLabelText('Reason'), 'new one')
    await user.click(within(dialog).getByRole('button', { name: 'Add' }))
    expect(await screen.findByText('Added East.')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ name: 'East', display_order: 5, reason: 'new one' })
    expect(await screen.findByText('East')).toBeInTheDocument()
  })

  it('requires a name and a reason before any request', async () => {
    const { user, calls } = await open(k.path, { [url]: list(rows) }, k.title)
    await user.click(await screen.findByRole('button', { name: k.add }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Add' }))
    expect(within(dialog).getByLabelText('Name')).toHaveAccessibleDescription(/Enter a name\./)
    expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('maps a duplicate-name error onto the name input and focuses it', async () => {
    const { user } = await open(k.path, { [url]: list(rows), [`POST ${k.api}`]: { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { name: 'Already exists.' }) } }, k.title)
    await user.click(await screen.findByRole('button', { name: k.add }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Name'), 'north')
    await user.type(within(dialog).getByLabelText('Reason'), 'r')
    await user.click(within(dialog).getByRole('button', { name: 'Add' }))
    await waitFor(() => expect(within(dialog).getByLabelText('Name')).toHaveAccessibleDescription(/Already exists\./))
    await waitFor(() => expect(within(dialog).getByLabelText('Name')).toHaveFocus())
  })

  it('edit sends only changed keys plus the reason, addressed by id', async () => {
    const { user, calls } = await open(k.path, { [url]: list(rows), [`PATCH ${k.api}/1`]: { json: { ok: true, [k.key]: fakeCatalogItem(1, 'Northern') } } }, k.title)
    await user.click(await screen.findByRole('button', { name: 'Edit North' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
    await user.type(within(dialog).getByLabelText('Reason'), 'r')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Change the name or the order.')
    await user.type(within(dialog).getByLabelText('Name'), 'ern')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    await screen.findByText('Saved Northern.')
    expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ reason: 'r', name: 'Northern' })
  })

  it('deactivates and reactivates with a reason', async () => {
    const { user, calls } = await open(
      k.path,
      { [url]: list(rows), [`PATCH ${k.api}/1`]: { json: { ok: true, [k.key]: fakeCatalogItem(1, 'North', { is_active: false }) } }, [`PATCH ${k.api}/2`]: { json: { ok: true, [k.key]: fakeCatalogItem(2, 'South') } } },
      k.title,
    )
    await user.click(await screen.findByRole('button', { name: 'Deactivate North' }))
    let dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Reason'), 'closed')
    await user.click(within(dialog).getByRole('button', { name: 'Deactivate' }))
    await screen.findByText('North deactivated.')
    await user.click(screen.getByRole('button', { name: 'Reactivate South' }))
    dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Reason'), 'open again')
    await user.click(within(dialog).getByRole('button', { name: 'Reactivate' }))
    await screen.findByText('South reactivated.')
    const bodies = calls.filter((c) => c.method === 'PATCH').map((c) => c.body)
    expect(bodies).toEqual([{ reason: 'closed', is_active: false }, { reason: 'open again', is_active: true }])
  })
})
