import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { Role } from '../../api/types'
import { installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler, Reply } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'

// Test helpers shared by the accommodation tests.

export const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })

export const list = (rows: unknown[], extra: Record<string, unknown> = {}): Reply => ({
  json: { ok: true, count: rows.length, next: null, previous: null, results: rows, ...extra },
})

export const SETTINGS = 'GET /api/admin/accommodation/settings'
export const PAGE1 = 'GET /api/admin/accommodation/applications?page=1&page_size=25'
export const CAPACITY = { capacity: 100, booked: 30, held: 12, free: 58 }

export async function open(path: string, routes: Record<string, Handler>, heading: string, role: Role = 'ADMIN') {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': meAs(role), ...routes })
  const user = userEvent.setup()
  renderApp(path)
  await screen.findByRole('heading', { level: 1, name: heading })
  return { ...fetch, user }
}
