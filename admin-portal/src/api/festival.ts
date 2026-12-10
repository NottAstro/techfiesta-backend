import { api } from './client'

// Slice 4.1 contract: docs/phase-4/4.1-FESTIVAL-CONFIG-CP0-PLAN.md section 5.4 (TD-32). The existing
// 19 integer settings stay in config.ts; this module covers the festival keys added to the same endpoint.

export interface SocialLink {
  label: string
  url: string
}

export const FESTIVAL_TEXT_KEYS = ['festival_name', 'edition', 'theme', 'tagline', 'former_name', 'host', 'city', 'contact_email'] as const
export type FestivalTextKey = (typeof FESTIVAL_TEXT_KEYS)[number]

export interface FestivalConfig extends Record<FestivalTextKey, string | null> {
  festival_start_date: string | null
  festival_end_date: string | null
  provisional_timings: boolean
  social_links: SocialLink[]
  /** One entry per derived day. */
  day_labels: Array<string | null>
}

export interface FestivalDay {
  day: number
  date: string
  label: string | null
}

export interface FestivalConfigResponse {
  ok: true
  config: FestivalConfig
  days: FestivalDay[]
  version: number
}

export const getFestivalConfig = () => api.get<FestivalConfigResponse>('/admin/config')

/** `changes` holds only the keys that differ from what was loaded. */
export const patchFestivalConfig = (version: number, reason: string, changes: Partial<FestivalConfig>) =>
  api.patch<FestivalConfigResponse>('/admin/config', { version, reason, ...changes })

/** The public `GET /api/fest` (4.1 plan 5.4), readable by every signed-in role: the Schedule screen takes its day
 *  list from it so an Event Coordinator needs no Admin endpoint (4.3 E-28). */
export interface PublicFestDay {
  day: number
  date: string
  label: string | null
}
export interface PublicFest {
  days: PublicFestDay[]
  /** The published festival information (CONVENTIONS section 7, 4.1 additions); null when not set. */
  name?: string | null
  edition?: string | null
  start?: string | null
  end?: string | null
}
export const getPublicFest = async (): Promise<PublicFest> => (await api.get<{ ok: true; fest: PublicFest }>('/fest')).fest
export const getFestDays = async (): Promise<PublicFestDay[]> => (await getPublicFest()).days
