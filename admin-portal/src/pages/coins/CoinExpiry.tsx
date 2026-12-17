import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { listCatalog } from '../../api/catalog'
import { applyCohort, createCohort, dryRunCohort, listCohorts, listRuns } from '../../api/coinExpiry'
import type { Cohort, CohortBody, CohortType, DryRun, RunState } from '../../api/coinExpiry'
import { ApiError } from '../../api/errors'
import { presentError } from '../../api/messages'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { Pagination } from '../../components/Pagination'
import { ReasonDialog } from '../../components/ReasonDialog'
import { RetryAfter } from '../../components/RetryAfter'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { useApiForm } from '../../hooks/useApiForm'
import { useLoad } from '../../hooks/useLoad'

// Slice 4.11b2 (the screen 4.11b left unbuilt; FR-TOP-20, 20a, 20b; ED-C6): coin expiry cohorts. A cohort is
// defined by stored attributes, a dry run shows what would expire, and an apply needs a reason and the dry run's
// figures. The server refuses a group of fewer than 10 participants (ED-C25); its message is shown.

const PAGE_SIZE = 25
// The newest runs searched for one still running on the reviewed cohort.
const RECENT_RUNS = 100

const TYPE_LABEL: Record<CohortType, string> = { NMIMS: 'NMIMS', EXTERNAL: 'External' }
const RUN_STATE_LABEL: Record<RunState, string> = { RUNNING: 'Running', DONE: 'Done', SUPERSEDED: 'Superseded' }

export function CoinExpiry() {
  return <NavGate path="/coins/expiry">{() => <Page />}</NavGate>
}

/** Every campus, inactive ones too: participants may still belong to one. */
const loadCampuses = async () => (await listCatalog('campus', { page_size: 200 })).results

type Review = { cohort: Cohort; figures: DryRun; running: string | null }

function Page() {
  const [cohortPage, setCohortPage] = useState(1)
  const [runPage, setRunPage] = useState(1)
  const campuses = useLoad(loadCampuses, [])
  const cohorts = useLoad(() => listCohorts(cohortPage, PAGE_SIZE), [cohortPage])
  const runs = useLoad(() => listRuns(runPage, PAGE_SIZE), [runPage])
  const [review, setReview] = useState<Review | null>(null)
  const [applying, setApplying] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState('')
  const [toast, setToast] = useState('')
  // One Idempotency-Key for one exact request: a retry of it replays, anything else is a new request.
  const key = useRef<{ for: string; value: string } | null>(null)

  const campusList = campuses.state.kind === 'ready' ? campuses.state.data : []
  const campusName = (id: number) => campusList.find((c) => c.id === id)?.name ?? `Campus ${id}`
  const criteria = (c: Cohort) =>
    [c.participant_type === null ? null : TYPE_LABEL[c.participant_type], c.campus_id === null ? null : campusName(c.campus_id)]
      .filter((part) => part !== null)
      .join(', ')

  async function fetchFigures(cohort: Cohort) {
    setBusy(true)
    setError(null)
    setReview(null)
    try {
      const [answer, recent] = await Promise.all([dryRunCohort(cohort.id), listRuns(1, RECENT_RUNS)])
      const running = recent.results.find((r) => r.cohort_id === cohort.id && r.state === 'RUNNING')
      setReview({ cohort: answer.cohort, figures: answer.dry_run, running: running?.id ?? null })
    } catch (e) {
      setError(e instanceof ApiError ? presentError(e).message : 'Something went wrong. Try again.')
    } finally {
      setBusy(false)
    }
  }

  function dryRun(cohort: Cohort) {
    setNotice('')
    void fetchFigures(cohort)
  }

  async function apply(reason: string) {
    if (review === null) return
    const { cohort, figures } = review
    const signature = JSON.stringify([cohort.id, reason, figures.count, figures.total])
    if (key.current === null || key.current.for !== signature) {
      key.current = { for: signature, value: crypto.randomUUID().replace(/-/g, '') }
    }
    try {
      const { run } = await applyCohort(cohort.id, reason, figures, key.current.value)
      key.current = null
      setReview(null)
      setNotice('')
      setToast(`Expiry ${run.id} started for ${cohort.name}.`)
      setRunPage(1)
      runs.reload()
    } catch (e) {
      // The figures moved (or nothing is left): the server refused. Never confirm figures the Admin has not seen.
      if (e instanceof ApiError && e.status === 409 && (e.errors.confirm_total !== undefined || e.errors.confirm_count !== undefined)) {
        setNotice(`Nothing was expired. ${e.message} The figures below are new.`)
        void fetchFigures(cohort)
        return
      }
      throw e
    }
  }

  return (
    <>
      <PageHeading>Coin expiry</PageHeading>
      <p>
        Expire the coins of one group of participants now. A dry run shows how many participants and coins are affected and changes nothing. A group needs at least 10 participants. Coins under an active hold are not expired now; they expire if the hold is released. An expiry cannot be undone: coins can only be restored by a manual credit. The festival-wide expiry runs by itself at the date set in Settings.
      </p>
      <Toast message={toast} />

      <CreateCohortForm
        campuses={campusList}
        campusError={campuses.state.kind === 'error' ? campuses.state.message : null}
        onRetryCampuses={() => campuses.reload({ quiet: false })}
        onCreated={(cohort) => {
          setToast(`Cohort ${cohort.name} created.`)
          setCohortPage(1)
          cohorts.reload()
        }}
      />

      <section aria-labelledby="cohorts-heading">
        <h2 id="cohorts-heading">Cohorts</h2>
        {cohorts.state.kind === 'loading' && <Loading />}
        {cohorts.state.kind === 'error' && (
          <ErrorState message={cohorts.state.message} onRetry={cohorts.state.noAccess ? undefined : () => cohorts.reload({ quiet: false })} />
        )}
        {cohorts.state.kind === 'ready' && cohorts.state.data.results.length === 0 && <Empty>No cohorts yet.</Empty>}
        {cohorts.state.kind === 'ready' && cohorts.state.data.results.length > 0 && (
          <>
            <DataTable<Cohort>
              caption="Expiry cohorts, newest first"
              rowKey={(c) => c.id}
              rows={cohorts.state.data.results}
              columns={[
                { header: 'Cohort', cell: (c) => c.id },
                { header: 'Name', cell: (c) => c.name },
                { header: 'Who', cell: criteria },
                { header: 'Created', cell: (c) => formatInstant(c.created_at) },
                {
                  header: 'Actions',
                  cell: (c) => (
                    <button type="button" aria-label={`Dry run: ${c.name}`} disabled={busy} onClick={() => dryRun(c)}>
                      Dry run
                    </button>
                  ),
                },
              ]}
            />
            <Pagination page={cohortPage} pageSize={PAGE_SIZE} count={cohorts.state.data.count} onPage={setCohortPage} />
          </>
        )}
      </section>

      {notice !== '' && <p role="alert" className="form-error">{notice}</p>}
      {busy && <Loading label="Running the dry run…" />}
      <FormError message={error} />
      {review !== null && (
        <section aria-labelledby="dry-run-heading">
          <h2 id="dry-run-heading">Dry run: {review.cohort.name}</h2>
          <p role="status">
            Participants affected: <strong>{review.figures.count}</strong>. Coins that would expire: <strong>{review.figures.total}</strong>.
          </p>
          {review.running !== null && (
            <p role="alert" className="form-error">
              Expiry {review.running} is still running for this cohort. These figures include coins it has not reached yet.
            </p>
          )}
          {review.figures.count === 0 ? (
            <p>Nothing would expire for this cohort.</p>
          ) : (
            <p>
              <button type="button" onClick={() => setApplying(true)}>Apply expiry</button>
            </p>
          )}
        </section>
      )}

      <section aria-labelledby="runs-heading">
        <h2 id="runs-heading">Expiry runs</h2>
        <p>
          <button type="button" className="button-secondary" onClick={() => runs.reload()}>Refresh runs</button>
        </p>
        {runs.state.kind === 'loading' && <Loading />}
        {runs.state.kind === 'error' && (
          <ErrorState message={runs.state.message} onRetry={runs.state.noAccess ? undefined : () => runs.reload({ quiet: false })} />
        )}
        {runs.state.kind === 'ready' && runs.state.data.results.length === 0 && <Empty>No expiry has run.</Empty>}
        {runs.state.kind === 'ready' && runs.state.data.results.length > 0 && (
          <>
            <DataTable
              caption="Expiry runs, newest first"
              rowKey={(r) => r.id}
              rows={runs.state.data.results}
              columns={[
                { header: 'Run', cell: (r) => r.id },
                { header: 'For', cell: (r) => (r.kind === 'GLOBAL' ? 'Everyone (scheduled)' : (r.cohort_id ?? '—')) },
                { header: 'State', cell: (r) => <span className="badge">{RUN_STATE_LABEL[r.state]}</span> },
                { header: 'Dry run', cell: (r) => (r.dry_run_count === null ? '—' : `${r.dry_run_count} participants, ${r.dry_run_total} coins`) },
                // The server counts the totals when a run ends; until then they are not results.
                { header: 'Expired', cell: (r) => (r.state === 'RUNNING' ? 'Not finished' : `${r.affected_count} participants, ${r.total_expired} coins`) },
                { header: 'Reason', cell: (r) => r.reason },
                { header: 'Started', cell: (r) => formatInstant(r.created_at) },
                { header: 'Finished', cell: (r) => (r.completed_at === null ? '—' : formatInstant(r.completed_at)) },
              ]}
            />
            <Pagination page={runPage} pageSize={PAGE_SIZE} count={runs.state.data.count} onPage={setRunPage} />
          </>
        )}
      </section>

      <ReasonDialog
        open={applying && review !== null}
        title={review ? `Apply expiry to ${review.cohort.name}` : 'Apply expiry'}
        submitLabel="Expire these coins"
        extraFields={['confirm_count', 'confirm_total', 'idempotency_key']}
        onClose={() => setApplying(false)}
        onSubmit={apply}
      >
        {review && (
          <p>
            This expires <strong>{review.figures.total}</strong> coins of <strong>{review.figures.count}</strong> participants. It cannot be undone.
            {review.running !== null && ` Expiry ${review.running} is still running for this cohort.`}
          </p>
        )}
      </ReasonDialog>
    </>
  )
}

interface CreateProps {
  campuses: ReadonlyArray<{ id: number; name: string }>
  campusError: string | null
  onRetryCampuses: () => void
  onCreated: (cohort: Cohort) => void
}

function CreateCohortForm({ campuses, campusError, onRetryCampuses, onCreated }: CreateProps) {
  const form = useApiForm(['name', 'participant_type', 'campus_id'])
  const [name, setName] = useState('')
  const [type, setType] = useState<CohortType | ''>('')
  const [campus, setCampus] = useState('')

  async function submit(event: FormEvent) {
    event.preventDefault()
    const body: CohortBody = { name: name.trim() }
    if (type !== '') body.participant_type = type
    if (type === 'NMIMS' && campus !== '') body.campus_id = Number(campus)
    await form.run(async () => {
      const { cohort } = await createCohort(body)
      setName('')
      setType('')
      setCampus('')
      onCreated(cohort)
    })
  }

  return (
    <form ref={form.formRef} onSubmit={submit} noValidate aria-labelledby="new-cohort-heading">
      <h2 id="new-cohort-heading">New cohort</h2>
      <p>A cohort cannot be changed after it is created.</p>
      <Field id="cohort-name" label="Name" value={name} onChange={setName} maxLength={100} error={form.fieldErrors.name} />
      <SelectField
        id="cohort-type"
        label="Participant type"
        value={type}
        error={form.fieldErrors.participant_type}
        onChange={(v) => {
          setType(v as CohortType | '')
          setCampus('')
        }}
        options={[{ value: '', label: 'Choose a type' }, ...(['NMIMS', 'EXTERNAL'] as const).map((v) => ({ value: v, label: TYPE_LABEL[v] }))]}
      />
      {type === 'NMIMS' && (
        <SelectField
          id="cohort-campus"
          label="Campus"
          value={campus}
          error={form.fieldErrors.campus_id}
          onChange={setCampus}
          options={[{ value: '', label: 'All campuses' }, ...campuses.map((c) => ({ value: String(c.id), label: c.name }))]}
        />
      )}
      {type === 'NMIMS' && campusError !== null && <ErrorState message={`Campuses could not be loaded. ${campusError}`} onRetry={onRetryCampuses} />}
      <FormError message={form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>Create cohort</button>
      </p>
    </form>
  )
}
