import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { meAs, rows } from '../../test/events'
import { renderApp } from '../../test/render'

// Plan 4.3 section 13 "Exhibits" (Admin): list, editor, archive and restore with a required reason.

const LIST = 'GET /api/admin/exhibits?archived=false&page=1&page_size=25'
const exhibit = (id: number, title: string, over: Record<string, unknown> = {}) => ({ id, title, slug: title.toLowerCase().replace(/ /g, '-'), description: '', display_order: id, version: 3, archived_at: null, ...over })

async function open(routes: Record<string, Handler> = {}) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': meAs('ADMIN'), [LIST]: rows([exhibit(1, 'Tech Arena'), exhibit(2, 'Old Gallery', { archived_at: '2027-01-01T00:00:00+05:30' })]), ...routes })
  const user = userEvent.setup()
  renderApp('/events/exhibits')
  await screen.findByRole('heading', { name: 'Exhibits' })
  await screen.findByRole('table', { name: 'Exhibits' })
  return { ...fetch, user }
}
const posts = (calls: Array<{ method: string }>) => calls.filter((c) => c.method === 'POST')

describe('Exhibits', () => {
  it('lists exhibits with Edit and Archive on active ones and Restore on archived ones', async () => {
    await open()
    expect(screen.getByRole('button', { name: 'Edit Tech Arena' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Archive Tech Arena' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Restore Old Gallery' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Edit Old Gallery' })).not.toBeInTheDocument()
  })

  it('adds an exhibit: slug from the title, posts the fields, reloads', async () => {
    const { user, calls } = await open({ 'POST /api/admin/exhibits': { status: 201, json: { ok: true, exhibit: exhibit(5, 'New Hall') } } })
    await user.click(screen.getByRole('button', { name: 'Add exhibit' }))
    const dialog = await screen.findByRole('dialog', { name: 'Add exhibit' })
    await user.type(within(dialog).getByLabelText('Title'), 'New Hall')
    expect(within(dialog).getByLabelText('Slug')).toHaveValue('new-hall')
    await user.click(within(dialog).getByRole('button', { name: 'Add' }))
    expect(await screen.findByText('Added New Hall.')).toBeInTheDocument()
    expect(posts(calls)[0]).toMatchObject({ path: '/api/admin/exhibits', body: { title: 'New Hall', slug: 'new-hall', description: '', display_order: 0 } })
  })

  it('edits with version and only the changed fields', async () => {
    const { user, calls } = await open({ 'PATCH /api/admin/exhibits/1': { json: { ok: true, exhibit: exhibit(1, 'Tech Arena 2', { version: 4 }) } } })
    await user.click(screen.getByRole('button', { name: 'Edit Tech Arena' }))
    const dialog = await screen.findByRole('dialog', { name: 'Edit Tech Arena' })
    await user.clear(within(dialog).getByLabelText('Title'))
    await user.type(within(dialog).getByLabelText('Title'), 'Tech Arena 2')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ version: 3, title: 'Tech Arena 2' })
  })

  it('archive and restore need a reason and post {version, reason}', async () => {
    const { user, calls } = await open({
      'POST /api/admin/exhibits/1/archive': { json: { ok: true, exhibit: exhibit(1, 'Tech Arena', { archived_at: 'x', version: 4 }) } },
      'POST /api/admin/exhibits/2/restore': { json: { ok: true, exhibit: exhibit(2, 'Old Gallery', { version: 4 }) } },
    })
    await user.click(screen.getByRole('button', { name: 'Archive Tech Arena' }))
    let dialog = await screen.findByRole('dialog', { name: 'Archive Tech Arena' })
    await user.click(within(dialog).getByRole('button', { name: 'Archive' }))
    expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
    expect(posts(calls)).toHaveLength(0)
    await user.type(within(dialog).getByLabelText('Reason'), 'retired')
    await user.click(within(dialog).getByRole('button', { name: 'Archive' }))
    expect(await screen.findByText('Tech Arena archived.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Restore Old Gallery' }))
    dialog = await screen.findByRole('dialog', { name: 'Restore Old Gallery' })
    await user.type(within(dialog).getByLabelText('Reason'), 'back')
    await user.click(within(dialog).getByRole('button', { name: 'Restore' }))
    expect(await screen.findByText('Old Gallery restored.')).toBeInTheDocument()
    expect(posts(calls).map((c) => (c as unknown as { body: unknown }).body)).toEqual([{ version: 3, reason: 'retired' }, { version: 3, reason: 'back' }])
  })

  it('shows a refusal (live events under the exhibit) in the dialog', async () => {
    const { user } = await open({ 'POST /api/admin/exhibits/1/archive': { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { exhibit: 'This exhibit still has live events.' }) } })
    await user.click(screen.getByRole('button', { name: 'Archive Tech Arena' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Reason'), 'x')
    await user.click(within(dialog).getByRole('button', { name: 'Archive' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('This exhibit still has live events.')
  })

  it('a stale version (409) is shown in the dialog', async () => {
    const { user } = await open({ 'PATCH /api/admin/exhibits/1': { status: 409, json: envelope('VALIDATION_FAILED', 'Changed.', { version: 'Someone else changed this exhibit. Reload.' }) } })
    await user.click(screen.getByRole('button', { name: 'Edit Tech Arena' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Description'), 'text')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Someone else changed this exhibit. Reload.')
  })
})
