import { useEffect, useState } from 'react'
import type { FormEvent, RefObject } from 'react'
import { Link } from 'react-router'
import { listReviewFlags, resolveReviewFlag } from '../../api/teams'
import type { ReviewFlag, ReviewFlagState } from '../../api/teams'
import { formatInstant } from '../../auth/roleLabels'
import { can } from '../../auth/capabilities'
import { useAuth } from '../../auth/AuthProvider'
import { DataTable } from '../../components/DataTable'
import { Dialog } from '../../components/Dialog'
import { SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { PageHeading } from '../../components/PageHeading'
import { Pagination } from '../../components/Pagination'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { useApiForm } from '../../hooks/useApiForm'
import { NoAccess, loadMessage } from './eventShared'
import { PARTICIPANT_REASON_LEAD } from './TeamInterventions'

function focusInvalid(formRef: RefObject<HTMLFormElement | null>) {
  window.setTimeout(() => {
    formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
  }, 0)
}

// Slice 4.6c2 (FR-TEAM-51): Admin eligibility review flags queue. Resolving records a reason without
// altering the underlying CONFIRMED registration.

const PAGE_SIZE = 25

export function ReviewFlags() {
  const { account } = useAuth()
  if (!account || !can(account.role, 'MANAGE_TEAM_ROSTERS')) return <NoAccess />
  return <ReviewFlagsBody />
}

function ReviewFlagsBody() {
  const [stateFilter, setStateFilter] = useState<ReviewFlagState | ''>('OPEN')
  const [page, setPage] = useState(1)
  const [load, setLoad] = useState<
    | { kind: 'loading' }
    | { kind: 'error'; message: string; noAccess: boolean }
    | { kind: 'ready'; rows: ReviewFlag[]; count: number }
  >({ kind: 'loading' })
  const [reload, setReload] = useState(0)
  const [resolving, setResolving] = useState<ReviewFlag | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    setLoad({ kind: 'loading' })
    listReviewFlags({ state: stateFilter, page, page_size: PAGE_SIZE })
      .then((res) => {
        if (!cancelled) setLoad({ kind: 'ready', rows: res.results, count: res.count })
      })
      .catch((err: unknown) => {
        if (!cancelled) setLoad({ kind: 'error', ...loadMessage(err) })
      })
    return () => {
      cancelled = true
    }
  }, [stateFilter, page, reload])

  return (
    <>
      <PageHeading>Eligibility flags</PageHeading>
      <p>
        Confirmed registrations flagged after a participant edited their year, campus or programme into
        ineligibility. Resolving records an administrative decision without cancelling the registration.{' '}
        <Link to="/events" className="tap-link">
          Back to events
        </Link>
      </p>
      {notice !== null && <p role="status">{notice}</p>}
      <SelectField
        id="review-flags-state"
        label="State"
        value={stateFilter}
        onChange={(v) => {
          setStateFilter(v as ReviewFlagState | '')
          setPage(1)
        }}
        options={[
          { value: 'OPEN', label: 'Open' },
          { value: 'RESOLVED', label: 'Resolved' },
          { value: '', label: 'All' },
        ]}
      />
      {load.kind === 'loading' && <Loading />}
      {load.kind === 'error' && (
        <ErrorState message={load.message} onRetry={load.noAccess ? undefined : () => setReload((n) => n + 1)} />
      )}
      {load.kind === 'ready' && load.rows.length === 0 && <Empty>No eligibility flags to show.</Empty>}
      {load.kind === 'ready' && load.rows.length > 0 && (
        <>
          <DataTable
            caption="Eligibility review flags"
            rows={load.rows}
            rowKey={(r) => r.flag_id}
            columns={[
              { header: 'Flag', cell: (r) => r.flag_id },
              { header: 'Event', cell: (r) => r.event.title },
              { header: 'Registration', cell: (r) => `${r.registration_id} (${r.registration_state})` },
              {
                header: 'Participant',
                cell: (r) => `${r.participant.name ?? 'Participant'} · ${r.participant.unique_user_id ?? ''}`,
              },
              { header: 'Changed', cell: (r) => r.changed_fields.join(', ') },
              {
                header: 'Reasons',
                cell: (r) => r.reasons.map((item) => item.message).join(' '),
              },
              { header: 'State', cell: (r) => r.state },
              {
                header: 'Action',
                cell: (r) =>
                  r.state === 'OPEN' ? (
                    <button type="button" onClick={() => setResolving(r)}>
                      Resolve {r.flag_id}
                    </button>
                  ) : (
                    <span>
                      Resolved {r.resolved_at ? formatInstant(r.resolved_at) : ''}{' '}
                      {r.resolution_reason ? `— ${r.resolution_reason}` : ''}
                    </span>
                  ),
              },
            ]}
          />
          <Pagination page={page} pageSize={PAGE_SIZE} count={load.count} onPage={setPage} />
        </>
      )}
      <ResolveFlagDialog
        flag={resolving}
        onClose={() => setResolving(null)}
        onResolved={(updated) => {
          setNotice(`Resolved ${updated.flag_id}.`)
          setResolving(null)
          setReload((n) => n + 1)
        }}
      />
    </>
  )
}

function ResolveFlagDialog({
  flag,
  onClose,
  onResolved,
}: {
  flag: ReviewFlag | null
  onClose: () => void
  onResolved: (flag: ReviewFlag) => void
}) {
  const form = useApiForm(['reason'])
  const [reason, setReason] = useState('')
  const [localError, setLocalError] = useState<string | undefined>()

  useEffect(() => {
    setReason('')
    setLocalError(undefined)
    form.clearErrors()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [flag?.flag_id])

  if (flag === null) return null

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    const text = reason.trim()
    if (text === '') {
      form.clearErrors()
      setLocalError('A reason is required.')
      focusInvalid(form.formRef)
      return
    }
    setLocalError(undefined)
    let resolved: ReviewFlag | null = null
    const ok = await form.run(async () => {
      const outcome = await resolveReviewFlag(flag!.flag_id, { reason: text })
      resolved = outcome.flag
    })
    if (ok && resolved !== null) onResolved(resolved)
  }

  return (
    <Dialog
      open
      title={`Resolve ${flag.flag_id}`}
      onClose={() => {
        if (!form.busy) onClose()
      }}
      dismissOnBackdrop={!form.busy}
      dismissOnEscape={!form.busy}
    >
      <form ref={form.formRef} onSubmit={onSubmit} noValidate>
        <p>
          Registration {flag.registration_id} for {flag.event.title}. Resolving marks this review complete without
          altering the registration.
        </p>
        <ReasonField
          id="resolve-flag-reason"
          value={reason}
          onChange={(v) => {
            setReason(v)
            if (localError !== undefined) setLocalError(undefined)
          }}
          error={localError ?? form.fieldErrors.reason}
          lead={PARTICIPANT_REASON_LEAD}
        />
        <FormError message={form.formError} />
        <RetryAfter message={form.retry.message} wait={form.retry.wait} />
        <p>
          <button type="submit" disabled={form.disabled}>
            Confirm resolution
          </button>{' '}
          <button type="button" className="button-secondary" disabled={form.busy} onClick={onClose}>
            Cancel
          </button>
        </p>
      </form>
    </Dialog>
  )
}
