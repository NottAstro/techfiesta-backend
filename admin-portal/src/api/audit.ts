import { api, download } from './client'
import { buildQuery } from './query'
import type { Page } from './types'

export type { Page }

// SUBJECT TO CP-Z: the audit-reading contract is provisional (OD-39, committee decisions C-14/C-16, owner
// ratification pending). Source: backend/apps/audit/serializers.py own_row and docs/api/CONVENTIONS.md 13a.

export interface OwnAuditRow {
  audit_id: string
  created_at: string
  actor: { role: string; permission: string | null }
  participant: { unique_user_id: string } | null
  event_ref: string | null
  target: { type: string; id: number | null } | null
  terminal_ref: string | null
  action: string
  module: string
  reason: string
  previous_status: string
  new_status: string
  correlation_id: string
}

export interface OwnHistoryQuery {
  from?: string
  to?: string
  page?: number
  page_size?: number
}

/** Builds the query string: only the four accepted parameters, each at most once, values percent-encoded
 *  (so a `+` in an offset becomes %2B). `/audit/mine` takes nothing else (P-5). */
export function ownHistoryQuery(query: OwnHistoryQuery): string {
  const parts: string[] = []
  const add = (key: string, value: string | number | undefined) => {
    if (value === undefined || value === '') return
    parts.push(`${key}=${encodeURIComponent(String(value))}`)
  }
  add('from', query.from)
  add('to', query.to)
  add('page', query.page)
  add('page_size', query.page_size)
  return parts.length === 0 ? '' : `?${parts.join('&')}`
}

export const fetchOwnHistory = (query: OwnHistoryQuery) =>
  api.get<Page<OwnAuditRow>>(`/audit/mine${ownHistoryQuery(query)}`)

// SUBJECT TO CP-Z (OD-39, C-14/C-16). Source: backend/apps/audit/serializers.py (admin_row, AuditFilterSerializer).

export interface AuditRow {
  audit_id: string
  created_at: string
  actor: { id: number | null; role: string; permission: string | null }
  participant: { id: number; unique_user_id: string } | null
  event_ref: string | null
  target: { type: string; id: number | string | null } | null
  terminal_ref: string | null
  action: string
  module: string
  reason: string
  previous_status: string
  new_status: string
  correlation_id: string
  source_address: string | null
  /** Arbitrary JSON. Shown only as JSON.stringify text. */
  metadata: unknown
}

export interface AuditFilters {
  actor?: string
  participant?: string
  action?: string
  module?: string
  correlation_id?: string
  from?: string
  to?: string
}

/** The seven accepted filters, each at most once, in a fixed order, percent-encoded (`+` becomes %2B).
 *  Paging is added for the list and never for the export. Nothing else is ever sent. */
export function auditFilterPairs(f: AuditFilters): Array<readonly [string, string | undefined]> {
  return [
    ['actor', f.actor?.trim()],
    ['participant', f.participant?.trim()],
    ['action', f.action?.trim()],
    ['module', f.module?.trim()],
    ['correlation_id', f.correlation_id?.trim()],
    ['from', f.from?.trim()],
    ['to', f.to?.trim()],
  ]
}

export const auditListQuery = (f: AuditFilters, page: number, pageSize: number) =>
  buildQuery([...auditFilterPairs(f), ['page', page], ['page_size', pageSize]])

export const auditExportQuery = (f: AuditFilters) => buildQuery(auditFilterPairs(f))

export const listAudit = (f: AuditFilters, page: number, pageSize: number) =>
  api.get<Page<AuditRow>>(`/admin/audit${auditListQuery(f, page, pageSize)}`)

export const exportAudit = (f: AuditFilters) => download(`/admin/audit/export${auditExportQuery(f)}`)

/** The filename the SPA saves the export under. */
export const AUDIT_EXPORT_FILENAME = 'audit-export.csv'

/** The backend's over-cap refusal text (backend/apps/audit/export.py TOO_MANY), carried on `errors.from` and
 *  `errors.to`. A drift test (audit.drift.test.ts) compares it with the Python source. */
export const EXPORT_TOO_MANY = 'Too many rows to export at once; narrow the range with from and to.'
