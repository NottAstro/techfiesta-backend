import { ApiError } from '../../api/errors'
import type { AnnouncementState, Severity } from '../../api/announcements'

// Slice 4.7b1 portal (plan section 14): labels and helpers. Admin only (MANAGE_ANNOUNCEMENTS).

export const STATE_LABEL: Record<AnnouncementState, string> = {
  DRAFT: 'Draft',
  SCHEDULED: 'Scheduled',
  LIVE: 'Live',
  EXPIRED: 'Expired',
  UNPUBLISHED: 'Unpublished',
}

export const SEVERITY_LABEL: Record<Severity, string> = {
  INFO: 'Notice',
  IMPORTANT: 'Important',
  URGENT: 'Urgent',
}

export function StateChip({ state }: { state: AnnouncementState }) {
  return <span className="badge">{STATE_LABEL[state] ?? state}</span>
}

export function SeverityChip({ severity }: { severity: Severity }) {
  return <span className="badge">{SEVERITY_LABEL[severity] ?? severity}</span>
}

/** Every key the announcement form shows on an input (the rest go to the form-level message). */
export const FORM_KEYS: readonly string[] = [
  'title', 'body', 'severity', 'event_id', 'published_at', 'expires_at', 'is_pinned', 'email_dispatch',
  'acknowledge_email_irrevocable',
]

/** A 409 for a stale `version` (the announcement changed since it was loaded). */
export const isStale = (error: unknown): boolean => error instanceof ApiError && error.status === 409 && error.errors.version !== undefined

export const STALE_TEXT = 'The announcement changed while you were working on it. The latest version is shown. Check it and try again.'
