import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { listEmailTemplates } from '../../api/emailTemplates'
import type { TemplateKind, TemplateSummary } from '../../api/emailTemplates'
import { ApiError } from '../../api/errors'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { Pagination } from '../../components/Pagination'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { errorMessage, SettingsPageShell } from './festivalShared'

// Plan 4.7a section 13: the email templates list. Gated by CONFIGURE_PLATFORM through the Settings nav item.

const PAGE_SIZE = 25

/** "Credential" and "Security" badges; a notice template carries none. */
export function KindBadge({ kind }: { kind: TemplateKind }) {
  if (kind === 'CREDENTIAL') return <span className="badge">Credential</span>
  if (kind === 'SECURITY') return <span className="badge">Security</span>
  return null
}

export const versionText = (t: Pick<TemplateSummary, 'source' | 'version'>) => (t.source === 'BUILT_IN' ? 'Built-in' : t.source === 'RESET' ? `Version ${t.version} (reset to built-in)` : `Version ${t.version}`)

type Load = { kind: 'loading' } | { kind: 'error'; message: string; noAccess: boolean } | { kind: 'ready'; rows: TemplateSummary[]; count: number }

export function EmailTemplates() {
  return (
    <SettingsPageShell title="Email templates">
      <TemplateList />
    </SettingsPageShell>
  )
}

function TemplateList() {
  const [page, setPage] = useState(1)
  const [load, setLoad] = useState<Load>({ kind: 'loading' })
  const [attempt, setAttempt] = useState(0)
  const [quiet, setQuiet] = useState(false)
  const [pending, setPending] = useState(false)

  useEffect(() => {
    let cancelled = false
    if (!quiet) setLoad({ kind: 'loading' })
    setPending(true)
    listEmailTemplates(page, PAGE_SIZE)
      .then((r) => {
        if (cancelled) return
        setPending(false)
        setLoad({ kind: 'ready', rows: r.results, count: r.count })
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setPending(false)
        if (error instanceof ApiError && error.code === 'NOT_FOUND' && page > 1) return setPage(1)
        setLoad({ kind: 'error', ...errorMessage(error) })
      })
    return () => {
      cancelled = true
    }
    // `quiet` only says how to show a load; it must not trigger one.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [page, attempt])

  return (
    <>
      <p>An edit applies to every email sent from now on, including queued ones.</p>
      {load.kind === 'loading' && <Loading />}
      {load.kind === 'error' && <ErrorState message={load.message} onRetry={load.noAccess ? undefined : () => { setQuiet(false); setAttempt((n) => n + 1) }} />}
      {load.kind === 'ready' && (
        <>
          {load.rows.length === 0 ? (
            <Empty>No email templates.</Empty>
          ) : (
            <DataTable<TemplateSummary>
              caption="Email templates"
              rows={load.rows}
              rowKey={(r) => r.key}
              busy={pending}
              columns={[
                { header: 'Template', cell: (r) => <Link to={`/settings/email-templates/${encodeURIComponent(r.key)}`}>{r.label}</Link> },
                { header: 'Sent when', cell: (r) => r.trigger },
                { header: 'Kind', cell: (r) => (r.kind === 'NOTICE' ? 'Notice' : <KindBadge kind={r.kind} />) },
                {
                  header: 'Text in use',
                  cell: (r) => (
                    <>
                      {versionText(r)}
                      {!r.valid && (
                        <>
                          {' '}
                          <span className="badge badge-warn">Invalid: built-in in use</span>
                        </>
                      )}
                    </>
                  ),
                },
                { header: 'Last change', cell: (r) => (r.changed_at === null ? '—' : `${formatInstant(r.changed_at)}${r.changed_by ? ` by ${r.changed_by.full_name}` : ''}`) },
              ]}
            />
          )}
          <Pagination page={page} pageSize={PAGE_SIZE} count={load.count} busy={pending} onPage={(p) => { setQuiet(true); setPage(p) }} />
        </>
      )}
    </>
  )
}
