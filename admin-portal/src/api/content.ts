import { API_BASE, api, download } from './client'
import type { Download } from './client'
import { buildQuery, pathId } from './query'
import type { Page } from './types'

// Slice 4.2a contract: docs/phase-4/4.2a-CONTENT-CP0-PLAN.md section 6.1 (Admin routes, MANAGE_CONTENT).
// Admin endpoints address records by internal id (I-8). A DELETE carries a JSON body {version, reason}.

export interface ContentImage {
  name: string
  /** The admin preview URL, a path such as `/api/admin/content/images/<name>`. */
  url: string
  content_type: string
  byte_size: number
  width: number
  height: number
  uploaded_at: string
}

export interface Stamped {
  id: number
  version: number
  created_at: string
  updated_at: string
}

export interface SponsorTier extends Stamped {
  name: string
  description: string
  display_order: number
  sponsor_count: number
}

export interface Sponsor extends Stamped {
  name: string
  tier: { id: number; name: string }
  website_url: string | null
  display_order: number
  is_active: boolean
  logo: ContentImage | null
}

export type SpeakerKind = 'SPEAKER' | 'JUDGE'
export const SPEAKER_KINDS: ReadonlyArray<{ value: SpeakerKind; label: string }> = [
  { value: 'SPEAKER', label: 'Speaker' },
  { value: 'JUDGE', label: 'Judge' },
]

export interface Speaker extends Stamped {
  kind: SpeakerKind
  name: string
  title: string
  organisation: string
  biography: string
  event: { id: number; slug: string; title: string; archived: boolean } | null
  session_title: string
  session_time: string | null
  display_order: number
  is_active: boolean
  photo: ContentImage | null
}

export interface FaqEntry extends Stamped {
  question: string
  answer: string
  keywords: string[]
  category: string
  display_order: number
  is_published: boolean
}

export interface ListQuery {
  page?: number
  page_size?: number
}

/** A change request body: only the fields that differ, plus `version` and an optional `reason`. */
export type Body = Record<string, unknown>

// ---- Sponsor tiers ----------------------------------------------------------------------------------------

export const listTiers = (q: ListQuery) =>
  api.get<Page<SponsorTier>>(`/admin/sponsor-tiers${buildQuery([['page', q.page], ['page_size', q.page_size]])}`)
export const getTier = async (id: number): Promise<SponsorTier> => (await api.get<{ ok: true; tier: SponsorTier }>(`/admin/sponsor-tiers/${pathId(id)}`)).tier
export const createTier = async (body: Body): Promise<SponsorTier> => (await api.post<{ ok: true; tier: SponsorTier }>('/admin/sponsor-tiers', body)).tier
export const patchTier = async (id: number, body: Body): Promise<SponsorTier> =>
  (await api.patch<{ ok: true; tier: SponsorTier }>(`/admin/sponsor-tiers/${pathId(id)}`, body)).tier
export const deleteTier = (id: number, body: { version: number; reason: string }) => api.delete<{ ok: true }>(`/admin/sponsor-tiers/${pathId(id)}`, body)

// ---- Sponsors ---------------------------------------------------------------------------------------------

export interface SponsorQuery extends ListQuery {
  tier?: string
  active?: 'true' | 'false' | ''
  q?: string
}
export const listSponsors = (q: SponsorQuery) =>
  api.get<Page<Sponsor>>(`/admin/sponsors${buildQuery([['tier', q.tier], ['active', q.active], ['q', q.q?.trim()], ['page', q.page], ['page_size', q.page_size]])}`)
export const getSponsor = async (id: number): Promise<Sponsor> => (await api.get<{ ok: true; sponsor: Sponsor }>(`/admin/sponsors/${pathId(id)}`)).sponsor
export const createSponsor = async (body: Body): Promise<Sponsor> => (await api.post<{ ok: true; sponsor: Sponsor }>('/admin/sponsors', body)).sponsor
export const patchSponsor = async (id: number, body: Body): Promise<Sponsor> =>
  (await api.patch<{ ok: true; sponsor: Sponsor }>(`/admin/sponsors/${pathId(id)}`, body)).sponsor
export const deleteSponsor = (id: number, body: { version: number; reason: string }) => api.delete<{ ok: true }>(`/admin/sponsors/${pathId(id)}`, body)

// ---- Speakers ---------------------------------------------------------------------------------------------

export interface SpeakerQuery extends ListQuery {
  kind?: string
  event?: string
  active?: 'true' | 'false' | ''
  q?: string
}
export const listSpeakers = (q: SpeakerQuery) =>
  api.get<Page<Speaker>>(
    `/admin/speakers${buildQuery([['kind', q.kind], ['event', q.event], ['active', q.active], ['q', q.q?.trim()], ['page', q.page], ['page_size', q.page_size]])}`,
  )
export const getSpeaker = async (id: number): Promise<Speaker> => (await api.get<{ ok: true; speaker: Speaker }>(`/admin/speakers/${pathId(id)}`)).speaker
export const createSpeaker = async (body: Body): Promise<Speaker> => (await api.post<{ ok: true; speaker: Speaker }>('/admin/speakers', body)).speaker
export const patchSpeaker = async (id: number, body: Body): Promise<Speaker> =>
  (await api.patch<{ ok: true; speaker: Speaker }>(`/admin/speakers/${pathId(id)}`, body)).speaker
export const deleteSpeaker = (id: number, body: { version: number; reason: string }) => api.delete<{ ok: true }>(`/admin/speakers/${pathId(id)}`, body)

// ---- FAQ --------------------------------------------------------------------------------------------------

export interface FaqQuery extends ListQuery {
  published?: 'true' | 'false' | ''
  category?: string
  q?: string
}
export const listFaq = (q: FaqQuery) =>
  api.get<Page<FaqEntry>>(`/admin/faq${buildQuery([['published', q.published], ['category', q.category], ['q', q.q?.trim()], ['page', q.page], ['page_size', q.page_size]])}`)
export const getFaqEntry = async (id: number): Promise<FaqEntry> => (await api.get<{ ok: true; entry: FaqEntry }>(`/admin/faq/${pathId(id)}`)).entry
export const createFaqEntry = async (body: Body): Promise<FaqEntry> => (await api.post<{ ok: true; entry: FaqEntry }>('/admin/faq', body)).entry
export const patchFaqEntry = async (id: number, body: Body): Promise<FaqEntry> =>
  (await api.patch<{ ok: true; entry: FaqEntry }>(`/admin/faq/${pathId(id)}`, body)).entry
export const deleteFaqEntry = (id: number, body: { version: number; reason: string }) => api.delete<{ ok: true }>(`/admin/faq/${pathId(id)}`, body)

// ---- Images -----------------------------------------------------------------------------------------------

export type ImageField = 'logo' | 'photo'

/** Multipart `PUT /api/admin/{sponsors|speakers}/:id/{logo|photo}`: the file, `version` and an optional `reason`. */
export function putImage<T>(owner: 'sponsors' | 'speakers', id: number, field: ImageField, file: File, version: number, reason: string): Promise<T> {
  const form = new FormData()
  form.append(field, file)
  form.append('version', String(version))
  if (reason !== '') form.append('reason', reason)
  return api.upload<T>('PUT', `/admin/${owner}/${pathId(id)}/${field}`, form)
}

export const deleteImage = <T>(owner: 'sponsors' | 'speakers', id: number, field: ImageField, body: { version: number; reason?: string }) =>
  api.delete<T>(`/admin/${owner}/${pathId(id)}/${field}`, body)

const ADMIN_IMAGE_PATH = /^\/api\/admin\/content\/images\/[0-9a-f]{32}\.(jpg|png)$/

/** The admin preview route's bytes (`GET /api/admin/content/images/:name`). `url` comes from the record; anything
 *  that is not that route is refused, so a record can never make the portal fetch another path. */
export function fetchAdminImage(url: string): Promise<Download> {
  if (!ADMIN_IMAGE_PATH.test(url)) return Promise.reject(new Error('Not an admin content image path'))
  return download(url.slice(API_BASE.length))
}
