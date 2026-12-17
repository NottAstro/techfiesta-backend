import { screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { installBlobSpies } from '../../test/blobs'
import { envelope } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { open } from './testkit'

// 4.13d (owner decision D5): the offline emergency sheet is downloaded only after a confirmation with a reason.

const PATH = '/accommodation/welfare'
const POST = 'POST /api/admin/accommodation/emergency-sheet'
const file: Handler = { text: 'PKfake', headers: { 'Content-Type': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' } }

let spies: ReturnType<typeof installBlobSpies>
beforeEach(() => {
  spies = installBlobSpies()
})
afterEach(() => spies.restore())

describe('the offline emergency sheet', () => {
  it('asks for confirmation and a reason before any request, then downloads the file', async () => {
    const { user, calls } = await open(PATH, { [POST]: file }, 'Emergency lookup')
    await user.click(screen.getByRole('button', { name: 'Download emergency sheet' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(/delete it after 180 days/)).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Download' }))
    expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    await user.type(within(dialog).getByLabelText('Reason'), ' Control room offline copy ')
    await user.click(within(dialog).getByRole('button', { name: 'Download' }))
    await waitFor(() => expect(spies.downloads).toHaveLength(1))
    const post = calls.find((c) => c.method === 'POST')
    expect(post?.body).toEqual({ reason: 'Control room offline copy' })
    expect(post?.headers.get('X-CSRFToken')).toBe('tok')
    expect(await screen.findByText(/the download was recorded/)).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('sends nothing when cancelled, and shows a refusal in the dialog', async () => {
    const { user, calls } = await open(PATH, { [POST]: { status: 403, json: envelope('FORBIDDEN', 'Only an Admin downloads the emergency sheet.') } }, 'Emergency lookup')
    await user.click(screen.getByRole('button', { name: 'Download emergency sheet' }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Cancel' }))
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    await user.click(screen.getByRole('button', { name: 'Download emergency sheet' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Reason'), 'Control room copy')
    await user.click(within(dialog).getByRole('button', { name: 'Download' }))
    expect(await within(dialog).findByRole('alert')).toBeInTheDocument()
    expect(spies.downloads).toHaveLength(0)
  })
})
