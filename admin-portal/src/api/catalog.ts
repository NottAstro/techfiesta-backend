import { api } from './client'
import { buildQuery, pathId } from './query'
import type { Page } from './types'

// Slice 4.1 contract (plan section 5.4): campuses and event categories share one shape. No DELETE (DP-16).

export type CatalogKind = 'campus' | 'category'

export interface CatalogItem {
  id: number
  name: string
  display_order: number
  is_active: boolean
  created_at: string
  updated_at: string
}

const BASE: Record<CatalogKind, string> = { campus: '/admin/campuses', category: '/admin/event-categories' }

export interface CatalogQuery {
  page?: number
  page_size?: number
  active?: 'true' | 'false' | ''
}

export const listCatalog = (kind: CatalogKind, q: CatalogQuery) =>
  api.get<Page<CatalogItem>>(`${BASE[kind]}${buildQuery([['page', q.page], ['page_size', q.page_size], ['active', q.active]])}`)

export const createCatalogItem = async (kind: CatalogKind, body: { name: string; display_order?: number; reason: string }): Promise<CatalogItem> => {
  const r = await api.post<Record<string, unknown>>(BASE[kind], body)
  return r[kind] as CatalogItem
}

export const patchCatalogItem = async (
  kind: CatalogKind,
  id: number,
  body: { reason: string; name?: string; display_order?: number; is_active?: boolean },
): Promise<CatalogItem> => {
  const r = await api.patch<Record<string, unknown>>(`${BASE[kind]}/${pathId(id)}`, body)
  return r[kind] as CatalogItem
}
