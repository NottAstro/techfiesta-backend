import { api } from './client'
import { buildQuery } from './query'
import type { Page } from './types'

// Slice 4.7a contract: docs/phase-4/4.7a-EMAIL-TEMPLATES-CP0-PLAN.md section 6 (and review round 1). Admin only.

export type TemplateKind = 'CREDENTIAL' | 'SECURITY' | 'NOTICE'
export type TemplateSource = 'BUILT_IN' | 'ADMIN' | 'RESET'

export interface Person {
  id: number
  full_name: string
}

export interface TemplateSummary {
  key: string
  label: string
  trigger: string
  kind: TemplateKind
  version: number
  source: TemplateSource
  valid: boolean
  changed_at: string | null
  changed_by: Person | null
}

export interface Placeholder {
  name: string
  description: string
  required: boolean
  in_subject: boolean
}

export interface TemplateCurrent {
  version: number
  source: TemplateSource
  subject: string
  body: string
  valid: boolean
  /** Why the stored text is not used, keyed by field (`subject`, `body`); empty when valid (ET-13). */
  problems: Record<string, string>
  changed_at: string | null
  changed_by: Person | null
  reason: string | null
}

export interface TemplateDetail {
  key: string
  label: string
  trigger: string
  kind: TemplateKind
  placeholders: Placeholder[]
  rules: string[]
  built_in: { subject: string; body: string }
  current: TemplateCurrent
}

export interface TemplateResponse {
  ok: true
  template: TemplateDetail
}

export interface TemplateVersion {
  version: number
  uses_default: boolean
  subject: string | null
  body: string | null
  reason: string
  changed_by: Person | null
  created_at: string
}

export interface PreviewResponse {
  ok: true
  preview: { subject: string; body: string }
}

export interface EmailLogRow {
  id: number
  recipient: string
  template: string
  template_version: number | null
  trigger: string
  purpose: string
  state: string
  attempts: number
  last_error: string
  correlation_id: string
  account_id: number | null
  created_at: string
  sent_at: string | null
  next_attempt_at: string | null
}

export interface EmailLogFilters {
  template?: string
  state?: string
  trigger?: string
  recipient?: string
  account?: string
  correlation_id?: string
  from?: string
  to?: string
}

/** Keys are an identifier from the registry; encode anyway so nothing odd reaches the path. */
const keyPath = (key: string) => `/admin/email-templates/${encodeURIComponent(key)}`

export const listEmailTemplates = (page: number, pageSize: number) =>
  api.get<Page<TemplateSummary>>(`/admin/email-templates${buildQuery([['page', page], ['page_size', pageSize]])}`)

export const getEmailTemplate = (key: string) => api.get<TemplateResponse>(keyPath(key))

export const saveEmailTemplate = (key: string, body: { version: number; subject: string; body: string; reason: string }) =>
  api.put<TemplateResponse>(keyPath(key), body)

export const resetEmailTemplate = (key: string, body: { version: number; reason: string }) =>
  api.post<TemplateResponse>(`${keyPath(key)}/reset`, body)

export const previewEmailTemplate = (key: string, body: { subject: string; body: string }) =>
  api.post<PreviewResponse>(`${keyPath(key)}/preview`, body)

export const listEmailTemplateVersions = (key: string, page: number, pageSize: number) =>
  api.get<Page<TemplateVersion>>(`${keyPath(key)}/versions${buildQuery([['page', page], ['page_size', pageSize]])}`)

/** The eight accepted filters in a fixed order, then paging. Nothing else is sent. */
export const emailLogQuery = (f: EmailLogFilters, page: number, pageSize: number) =>
  buildQuery([
    ['template', f.template?.trim()],
    ['state', f.state?.trim()],
    ['trigger', f.trigger?.trim()],
    ['recipient', f.recipient?.trim()],
    ['account', f.account?.trim()],
    ['correlation_id', f.correlation_id?.trim()],
    ['from', f.from?.trim()],
    ['to', f.to?.trim()],
    ['page', page],
    ['page_size', pageSize],
  ])

export const listEmailLog = (f: EmailLogFilters, page: number, pageSize: number) =>
  api.get<Page<EmailLogRow>>(`/admin/email-log${emailLogQuery(f, page, pageSize)}`)
