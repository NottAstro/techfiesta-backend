import { api } from './client'
import { buildQuery } from './query'
import type { Page } from './types'

// Slice 4.7b1 contract: docs/api/CONVENTIONS.md section 9n and backend/apps/content (announcement_serializers.py,
// announcement_views.py), Admin routes only (MANAGE_ANNOUNCEMENTS). An announcement is addressed by its public `AN-`
// reference; its event by the internal id (`event_id`, I-8). `body` is Markdown SOURCE: the portal never renders it.

export const SEVERITIES = ['INFO', 'IMPORTANT', 'URGENT'] as const
export type Severity = (typeof SEVERITIES)[number]
export const STATES = ['DRAFT', 'SCHEDULED', 'LIVE', 'EXPIRED', 'UNPUBLISHED'] as const
export type AnnouncementState = (typeof STATES)[number]
export const ANNOUNCEMENT_REF = /^AN-[0-9A-HJKMNP-TV-Z]{8}$/

export const DISPATCH_AUDIENCES = ['ALL_PARTICIPANTS', 'EVENT_CONFIRMED'] as const
export type DispatchAudience = (typeof DISPATCH_AUDIENCES)[number]

export interface EmailBlock {
  state: 'WAITING' | 'FANNING_OUT' | 'QUEUED' | 'CANCELLED'
  audience: DispatchAudience
  recipients: number
  suppressed: number
  sent: number
  pending: number
  failed: number
  cancelled: number
  started_at: string | null
  fanned_out_at: string | null
  rate_per_minute: number | null
}

export interface Announcement {
  id: string
  title: string
  body: string
  severity: Severity
  event: { id: number; slug: string; title: string } | null
  published_at: string | null
  expires_at: string | null
  is_pinned: boolean
  state: AnnouncementState
  email_dispatch: boolean
  email: EmailBlock | null
  created_by: { name: string }
  created_at: string
  updated_at: string
  unpublished_at: string | null
  unpublish_reason: string | null
  version: number
}

export interface AnnouncementWrite {
  ok: true
  announcement: Announcement
  /** Present when the announcement is marked for email (FR-CNT-10: say it before and after). */
  email_warning?: string
  /** After an edit once the email started (AN-13), or after an unpublish (AT-CNT-03): shown verbatim. */
  email_notice?: string
  replayed?: boolean
}

export interface AnnouncementInput {
  title: string
  body: string
  severity: Severity
  event_id: number | null
  published_at: string | null
  expires_at: string | null
  is_pinned: boolean
  email_dispatch: boolean
  acknowledge_email_irrevocable?: true
}

/** PATCH: the changed fields and the `version` the form was loaded at. */
export type AnnouncementPatch = Partial<AnnouncementInput> & { version: number }

export interface AnnouncementFilters {
  state?: string
  severity?: string
  event_id?: string
  page?: number
  page_size?: number
}

export interface Delivery {
  recipient: { full_name: string; unique_user_id: string | null; email: string }
  state: 'PENDING' | 'SENT' | 'FAILED'
  attempts: number
  last_error: string
  sent_at: string | null
  next_attempt_at: string | null
}

/** The warning shown before email is turned on (plan AN-7; the server states the same text in `email_warning`). */
export const EMAIL_WARNING =
  'Email cannot be recalled once sent. Editing or unpublishing later will not change emails already delivered.'

const base = '/admin/announcements'
const at = (ref: string) => `${base}/${encodeURIComponent(ref)}`

export const listAnnouncements = (f: AnnouncementFilters) =>
  api.get<Page<Announcement>>(
    `${base}${buildQuery([
      ['state', f.state],
      ['severity', f.severity],
      ['event_id', f.event_id],
      ['page', f.page],
      ['page_size', f.page_size],
    ])}`,
  )

export const getAnnouncement = async (ref: string): Promise<Announcement> =>
  (await api.get<{ ok: true; announcement: Announcement }>(at(ref))).announcement

export const createAnnouncement = (body: AnnouncementInput) => api.post<AnnouncementWrite>(base, body)
export const updateAnnouncement = (ref: string, body: AnnouncementPatch) => api.patch<AnnouncementWrite>(at(ref), body)
export const unpublishAnnouncement = (ref: string, version: number, reason: string) =>
  api.post<AnnouncementWrite>(`${at(ref)}/unpublish`, { version, reason })

export const listDeliveries = (ref: string, f: { state?: string; page?: number; page_size?: number }) =>
  api.get<Page<Delivery>>(
    `${at(ref)}/deliveries${buildQuery([
      ['state', f.state],
      ['page', f.page],
      ['page_size', f.page_size],
    ])}`,
  )
