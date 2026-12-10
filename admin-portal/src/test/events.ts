import type { EventRecord } from '../api/events'
import type { Role } from '../api/types'
import type { Handler, Reply } from './fetchMock'
import { fakeAccount, fakeCatalogItem, fakeEvent } from './fixtures'

// Shared helpers for the slice 4.3 portal tests.
export const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
export const rows = <T,>(items: T[]): Reply => ({ json: { ok: true, count: items.length, next: null, previous: null, results: items } })
export const evReply = (event: EventRecord, status = 200): Reply => ({ status, json: { ok: true, event } })

export const EVENT_URL = (id = 12) => `/api/admin/events/${id}`
/** The lists an Admin's Details page loads (campuses, categories, exhibits, events). */
export function supportRoutes(events: EventRecord[] = [fakeEvent()]): Record<string, Handler> {
  return {
    'GET /api/admin/campuses?page_size=200': rows([fakeCatalogItem(1, 'Test Campus A'), fakeCatalogItem(2, 'Test Campus B', { is_active: false })]),
    'GET /api/admin/event-categories?page_size=200': rows([fakeCatalogItem(2, 'Competition'), fakeCatalogItem(3, 'Workshop')]),
    'GET /api/admin/exhibits?page_size=200': rows([{ id: 3, title: 'Tech Arena', slug: 'tech-arena', description: '', display_order: 0, version: 1, archived_at: null }]),
    'GET /api/admin/events?page_size=200': rows(events),
  }
}
export const FEST = {
  json: { ok: true, fest: { days: [{ day: 1, label: 'Opening', date: '2027-02-18' }, { day: 2, label: null, date: '2027-02-19' }] } },
}
