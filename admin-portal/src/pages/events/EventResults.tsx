import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router'
import { ApiError } from '../../api/errors'
import { getBlockers, getEvent } from '../../api/events'
import type { Blocker } from '../../api/events'
import {
  finaliseEvent,
  getEventResults,
  getResultCandidates,
  settleEvent,
  submitEventResults,
  unfinaliseEvent,
  unsettleEvent,
} from '../../api/results'
import type {
  EventResultsPayload,
  ResultCandidate,
  ResultPlacementRow,
  SubmitPlacement,
  UnfinaliseResponse,
} from '../../api/results'
import { can } from '../../auth/capabilities'
import { Dialog } from '../../components/Dialog'
import { Field } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { ErrorState, Loading } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { useApiForm } from '../../hooks/useApiForm'
import { EventScreen, STATE_LABELS, loadMessage } from './eventShared'
import type { EventContext } from './eventShared'
import { useDelayedToast } from '../../hooks/useDelayedToast'

// Slice 4.6f portal (plan §11, CONVENTIONS §9y; FR-REG-38..43, FR-CFG-16..17, ED-11, C-1, C-2).
// - Admin and scoped Coordinator view results & submit placements (`SUBMIT_EVENT_RESULTS`).
// - Only Admin (`FINALISE_EVENTS`) finalises, unfinalises, settles and unsettles.

interface DraftPlacement {
  key: string
  label: string
  checkedIn: boolean
  payload: SubmitPlacement
}

function safePortalLink(link: string | null): string | null {
  return link !== null && link.startsWith('/') && !link.startsWith('//') ? link : null
}

function BlockerList({ blockers, title }: { blockers: Blocker[]; title: string }) {
  if (blockers.length === 0) return null
  return (
    <div role="alert" className="form-error">
      <p>{title}</p>
      <ul>
        {blockers.map((b) => {
          const to = safePortalLink(b.link)
          return (
            <li key={b.kind}>
              {b.message} ({b.count}){b.refs.length > 0 ? `: ${b.refs.join(', ')}` : ''}{' '}
              {to !== null && <Link to={to}>Resolve</Link>}
            </li>
          )
        })}
      </ul>
    </div>
  )
}

function candidateToDraft(candidate: ResultCandidate): DraftPlacement | null {
  if (candidate.team) {
    return {
      key: candidate.team,
      label: `${candidate.team_name ?? candidate.team} (${candidate.team}, ${candidate.member_count ?? 1} members)`,
      checkedIn: candidate.checked_in,
      payload: { position: 1, team: candidate.team },
    }
  }
  if (candidate.registration) {
    return {
      key: candidate.registration,
      label: `${candidate.participant.name} (${candidate.participant.unique_user_id} · ${candidate.registration})`,
      checkedIn: candidate.checked_in,
      payload: { position: 1, registration: candidate.registration },
    }
  }
  return null
}

function placementToDraft(p: ResultPlacementRow): DraftPlacement | null {
  if (p.team) {
    return {
      key: p.team,
      label: `${p.team_name ?? p.team} (${p.team}, ${p.member_count ?? p.members?.length ?? 1} members)`,
      checkedIn: p.checked_in,
      payload: { position: p.position, team: p.team },
    }
  }
  if (p.registration && p.participant) {
    return {
      key: p.registration,
      label: `${p.participant.name} (${p.participant.unique_user_id} · ${p.registration})`,
      checkedIn: p.checked_in,
      payload: { position: p.position, registration: p.registration },
    }
  }
  return null
}

export function EventResults() {
  return <EventScreen section="Results">{(ctx) => <ResultsBody ctx={ctx} />}</EventScreen>
}

type ResultsLoad =
  | { kind: 'loading' }
  | { kind: 'error'; message: string; noAccess: boolean }
  | { kind: 'ready'; data: EventResultsPayload }

function ResultsBody({ ctx }: { ctx: EventContext }) {
  const { event, role, setEvent } = ctx
  const [load, setLoad] = useState<ResultsLoad>({ kind: 'loading' })
  const [reloadTick, setReloadTick] = useState(0)
  const [toast, notify] = useDelayedToast()
  const [lastUnfinalised, setLastUnfinalised] = useState<UnfinaliseResponse | null>(null)

  const refreshAll = useCallback(async (message?: string) => {
    setReloadTick((n) => n + 1)
    try {
      setEvent(await getEvent(event.id))
    } catch {
      /* keep visible state */
    }
    if (message) {
      notify(message)
    }
  }, [event.id, setEvent])

  useEffect(() => {
    let cancelled = false
    setLoad({ kind: 'loading' })
    getEventResults(event.id)
      .then((res) => {
        if (!cancelled) setLoad({ kind: 'ready', data: res })
      })
      .catch((error: unknown) => {
        if (!cancelled) setLoad({ kind: 'error', ...loadMessage(error) })
      })
    return () => {
      cancelled = true
    }
  }, [event.id, reloadTick])

  if (load.kind === 'loading') return <Loading />
  if (load.kind === 'error') {
    return <ErrorState message={load.message} onRetry={load.noAccess ? undefined : () => setReloadTick((n) => n + 1)} />
  }

  const data = load.data
  const state = data.event.state
  const openForResults = event.archived_at === null && event.cancelled_at === null
  const canSubmit = can(role, 'SUBMIT_EVENT_RESULTS') && openForResults && (state === 'LIVE' || state === 'RESULTS_PENDING')
  const isAdminFinaliser = can(role, 'FINALISE_EVENTS')

  return (
    <>
      {event.archived_at !== null && <p role="note">This event is archived. Results cannot be edited.</p>}
      {event.cancelled_at !== null && <p role="note">This event has been cancelled.</p>}
      <p>
        Mode: <strong>{data.event.participation_mode}</strong> · Winner coin reward: <strong>{data.event.winner_coin_reward}</strong> · Current state:{' '}
        <strong>{STATE_LABELS[state] ?? state}</strong>
      </p>

      {lastUnfinalised !== null && (
        <div role="status" className="notice">
          <p>
            Finalisation reversed. Reversed awards: {lastUnfinalised.reversals.length}; total shortfall: {lastUnfinalised.shortfall_total} coins.
          </p>
          {lastUnfinalised.settled_markets.length > 0 && (
            <p>
              Settled prediction markets stand ({lastUnfinalised.settled_markets.join(', ')}). Correct affected ledger entries individually via{' '}
              <Link to="/coins">Coins</Link>.
            </p>
          )}
        </div>
      )}

      {canSubmit && (
        <PlacementBuilder
          eventId={event.id}
          mode={data.event.participation_mode}
          eventState={state}
          data={data}
          onSubmitted={(msg) => void refreshAll(msg)}
        />
      )}

      <CurrentRevisionSection data={data} />
      <HistorySection data={data} />

      {isAdminFinaliser && (
        <AdminFinalisationAndSettlement
          eventId={event.id}
          data={data}
          openForResults={openForResults}
          onDone={(msg, unfin) => {
            setLastUnfinalised(unfin ?? null)
            void refreshAll(msg)
          }}
        />
      )}

      <Toast message={toast} />
    </>
  )
}

function PlacementBuilder({
  eventId,
  mode,
  eventState,
  data,
  onSubmitted,
}: {
  eventId: number
  mode: 'SOLO' | 'TEAM'
  eventState: EventResultsPayload['event']['state']
  data: EventResultsPayload
  onSubmitted: (message: string) => void
}) {
  const revision = data.current?.revision ?? 0
  const [drafts, setDrafts] = useState<DraftPlacement[]>(() =>
    (data.current?.placements ?? []).map(placementToDraft).filter((d): d is DraftPlacement => d !== null),
  )
  const [notes, setNotes] = useState(data.current?.notes ?? '')
  const [reason, setReason] = useState('')
  const [localError, setLocalError] = useState<string | null>(null)
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [submitBlockers, setSubmitBlockers] = useState<Blocker[]>([])
  const form = useApiForm(['expected_revision', 'placements', 'notes', 'reason'])

  const [query, setQuery] = useState('')
  const [candidates, setCandidates] = useState<ResultCandidate[]>([])
  const [candLoading, setCandLoading] = useState(true)
  const [candError, setCandError] = useState<string | null>(null)
  const [candPage, setCandPage] = useState(1)
  const [candHasNext, setCandHasNext] = useState(false)

  useEffect(() => {
    setDrafts((data.current?.placements ?? []).map(placementToDraft).filter((d): d is DraftPlacement => d !== null))
    setNotes(data.current?.notes ?? '')
  }, [data.current])

  useEffect(() => {
    let cancelled = false
    setCandLoading(true)
    setCandError(null)
    getResultCandidates(eventId, { q: query, page: candPage })
      .then((res) => {
        if (!cancelled) {
          setCandidates(res.results)
          setCandHasNext(res.next !== null)
          setCandLoading(false)
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setCandError(err instanceof ApiError ? err.message : 'Candidates could not be loaded.')
          setCandLoading(false)
        }
      })
    return () => {
      cancelled = true
    }
  }, [eventId, query, candPage])

  function addCandidate(c: ResultCandidate) {
    const draft = candidateToDraft(c)
    if (draft === null) return
    if (drafts.some((d) => d.key === draft.key)) return
    if (drafts.length >= 50) return
    setDrafts((prev) => [...prev, draft])
    setLocalError(null)
  }

  function move(index: number, delta: -1 | 1) {
    const next = index + delta
    if (next < 0 || next >= drafts.length) return
    setDrafts((prev) => {
      const copy = [...prev]
      const [item] = copy.splice(index, 1)
      if (item) copy.splice(next, 0, item)
      return copy
    })
  }

  function removeAt(index: number) {
    setDrafts((prev) => prev.filter((_, i) => i !== index))
  }

  function validateBeforeConfirm(): boolean {
    setSubmitBlockers([])
    if (reason.trim() === '') {
      setLocalError('A reason is required.')
      return false
    }
    if (drafts.length === 0 && notes.trim() === '') {
      setLocalError('Explain why there are no placings in the notes field (for example, a workshop).')
      return false
    }
    setLocalError(null)
    return true
  }

  async function doSubmit() {
    const placements: SubmitPlacement[] = drafts.map((d, idx) =>
      'team' in d.payload ? { position: idx + 1, team: d.payload.team } : { position: idx + 1, registration: d.payload.registration },
    )
    let okMessage = ''
    const ok = await form.run(async () => {
      try {
        const res = await submitEventResults(eventId, {
          expected_revision: revision,
          placements,
          notes: notes.trim(),
          reason: reason.trim(),
        })
        okMessage = `Results revision ${res.result.revision} submitted.`
      } catch (error) {
        if (error instanceof ApiError && error.blockers) {
          setSubmitBlockers(error.blockers)
        }
        throw error
      }
    })
    setConfirmOpen(false)
    if (ok) {
      setReason('')
      onSubmitted(okMessage)
    }
  }

  return (
    <section aria-labelledby="submit-results-heading">
      <h3 id="submit-results-heading">{eventState === 'LIVE' ? 'Submit results' : `Resubmit results (revision ${revision + 1})`}</h3>

      <div>
        <Field
          id="results-candidate-search"
          label={mode === 'TEAM' ? 'Search confirmed teams' : 'Search confirmed entrants'}
          value={query}
          onChange={(v) => {
            setQuery(v)
            setCandPage(1)
          }}
        />
        {candLoading && <Loading />}
        {candError !== null && <p role="alert">{candError}</p>}
        {!candLoading && candError === null && (
          <>
            {candidates.length === 0 ? (
              <p>No matching confirmed {mode === 'TEAM' ? 'teams' : 'registrations'}.</p>
            ) : (
              <ul aria-label="Candidate entrants">
                {candidates.map((c) => {
                  const key = c.team ?? c.registration ?? ''
                  const alreadyAdded = drafts.some((d) => d.key === key)
                  return (
                    <li key={key}>
                      {c.team ? (
                        <>
                          <strong>{c.team_name ?? c.team}</strong> ({c.team}) · Leader: {c.participant.name} ({c.participant.unique_user_id}) ·{' '}
                          {c.member_count ?? c.members?.length ?? 1} members
                        </>
                      ) : (
                        <>
                          <strong>{c.participant.name}</strong> ({c.participant.unique_user_id}) · {c.registration}
                        </>
                      )}{' '}
                      {!c.checked_in && <span className="badge badge-warn">Not checked in</span>}{' '}
                      <button type="button" className="button-secondary" disabled={alreadyAdded || drafts.length >= 50} onClick={() => addCandidate(c)}>
                        {alreadyAdded ? 'Added' : 'Add'}
                      </button>
                    </li>
                  )
                })}
              </ul>
            )}
            {(candPage > 1 || candHasNext) && (
              <p>
                <button type="button" className="button-secondary" disabled={candPage <= 1} onClick={() => setCandPage((p) => p - 1)}>
                  Previous candidates
                </button>{' '}
                <button type="button" className="button-secondary" disabled={!candHasNext} onClick={() => setCandPage((p) => p + 1)}>
                  Next candidates
                </button>
              </p>
            )}
          </>
        )}
      </div>

      <div>
        <h4>Placements ({drafts.length}/50)</h4>
        {drafts.length === 0 ? (
          <p>No placements selected. Add entrants above or explain why there are no placings in notes.</p>
        ) : (
          <ol aria-label="Ordered placements">
            {drafts.map((d, index) => (
              <li key={d.key}>
                <strong>#{index + 1}</strong> {d.label}{' '}
                {!d.checkedIn && <span className="badge badge-warn">Not checked in</span>}{' '}
                <button type="button" className="button-secondary" disabled={index === 0} onClick={() => move(index, -1)}>
                  Move up
                </button>{' '}
                <button type="button" className="button-secondary" disabled={index === drafts.length - 1} onClick={() => move(index, 1)}>
                  Move down
                </button>{' '}
                <button type="button" className="button-secondary" onClick={() => removeAt(index)}>
                  Remove
                </button>
              </li>
            ))}
          </ol>
        )}
      </div>

      <Field
        id="results-notes"
        label="Notes (optional unless submitting no placings)"
        multiline
        value={notes}
        onChange={setNotes}
        error={form.fieldErrors.notes}
      />
      <ReasonField
        id="results-submit-reason"
        value={reason}
        onChange={(v) => {
          setReason(v)
          if (localError !== null) setLocalError(null)
        }}
        error={form.fieldErrors.reason}
        lead="Required. Recorded in the audit log."
      />

      {localError !== null && (
        <p role="alert" className="form-error">
          {localError}
        </p>
      )}
      <BlockerList blockers={submitBlockers} title="Results submission is blocked:" />
      <FormError message={form.formError ?? form.fieldErrors.placements ?? form.fieldErrors.expected_revision ?? null} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />

      <p>
        <button
          type="button"
          disabled={form.disabled}
          onClick={() => {
            if (validateBeforeConfirm()) setConfirmOpen(true)
          }}
        >
          {eventState === 'LIVE' ? 'Submit results' : 'Save revision'}
        </button>
      </p>

      <Dialog open={confirmOpen} title={eventState === 'LIVE' ? 'Confirm results submission' : 'Confirm new results revision'} onClose={() => !form.busy && setConfirmOpen(false)}>
        <p>
          {eventState === 'LIVE'
            ? 'Submitting results moves this event to Results pending, closes any open prediction markets and resolves pending registrations. No winner coins are issued yet.'
            : `This supersedes revision ${revision} with ${drafts.length} placement${drafts.length === 1 ? '' : 's'}.`}
        </p>
        <p>
          <button type="button" disabled={form.disabled} onClick={() => void doSubmit()}>
            Confirm submission
          </button>{' '}
          <button type="button" className="button-secondary" disabled={form.busy} onClick={() => setConfirmOpen(false)}>
            Cancel
          </button>
        </p>
      </Dialog>
    </section>
  )
}

function CurrentRevisionSection({ data }: { data: EventResultsPayload }) {
  return (
    <section aria-labelledby="current-revision-heading">
      <h3 id="current-revision-heading">Current submission</h3>
      {data.current === null ? (
        <p>No results have been submitted yet.</p>
      ) : (
        <>
          <p>
            Revision <strong>{data.current.revision}</strong> ({data.current.ref}) by {data.current.submitted_by.name} · Reason: {data.current.reason}
          </p>
          {data.current.notes && <p>Notes: {data.current.notes}</p>}
          {data.current.placements.length === 0 ? (
            <p>Workshop / empty placement list recorded.</p>
          ) : (
            <table>
              <caption>Current placements</caption>
              <thead>
                <tr>
                  <th>Position</th>
                  <th>Entrant</th>
                  <th>Status</th>
                  <th>Check-in</th>
                </tr>
              </thead>
              <tbody>
                {data.current.placements.map((p) => (
                  <tr key={p.position}>
                    <td>#{p.position}</td>
                    <td>
                      {p.team ? (
                        <>
                          {p.team_name ?? p.team} ({p.team}) — {p.members?.length ?? p.member_count ?? 0} live members
                        </>
                      ) : (
                        <>
                          {p.participant?.name} ({p.participant?.unique_user_id}) · {p.registration}
                        </>
                      )}
                    </td>
                    <td>{p.still_live ? p.registration_state ?? 'LIVE' : 'Not live — resubmit'}</td>
                    <td>{p.checked_in ? 'Checked in' : 'Not checked in (warning only)'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </section>
  )
}

function HistorySection({ data }: { data: EventResultsPayload }) {
  if (data.history.length === 0) return null
  return (
    <section aria-labelledby="revision-history-heading">
      <h3 id="revision-history-heading">Revision history</h3>
      <ul>
        {data.history.map((h) => (
          <li key={h.ref}>
            Revision {h.revision} ({h.ref}) by {h.submitted_by.name} — {h.reason}
            {h.superseded_at !== null ? ' (superseded)' : ' (current)'}
          </li>
        ))}
      </ul>
    </section>
  )
}

function AdminFinalisationAndSettlement({
  eventId,
  data,
  openForResults,
  onDone,
}: {
  eventId: number
  data: EventResultsPayload
  openForResults: boolean
  onDone: (message: string, unfinalised?: UnfinaliseResponse) => void
}) {
  const [adminBlockers, setAdminBlockers] = useState<Blocker[]>([])
  const [settleBlockers, setSettleBlockers] = useState<Blocker[]>([])
  const [dialog, setDialog] = useState<'finalise' | 'unfinalise' | 'settle' | 'unsettle' | null>(null)
  const [reason, setReason] = useState('')
  const [localError, setLocalError] = useState<string | null>(null)
  const form = useApiForm(['reason', 'expected_revision', 'expected_reward', 'event', 'finalisation'])

  const state = data.event.state

  useEffect(() => {
    let cancelled = false
    if (state === 'RESULTS_PENDING') {
      getBlockers(eventId, 'ADMIN_FINALIZED')
        .then((r) => !cancelled && setAdminBlockers(r.blockers))
        .catch(() => undefined)
      setSettleBlockers([])
    } else if (state === 'ADMIN_FINALIZED') {
      getBlockers(eventId, 'SETTLED')
        .then((r) => !cancelled && setSettleBlockers(r.blockers))
        .catch(() => undefined)
      setAdminBlockers([])
    } else {
      setAdminBlockers([])
      setSettleBlockers([])
    }
    return () => {
      cancelled = true
    }
  }, [eventId, state, data.event.version, data.current?.revision])

  async function submitAction(e: FormEvent) {
    e.preventDefault()
    if (reason.trim() === '') {
      setLocalError('A reason is required.')
      return
    }
    setLocalError(null)
    const why = reason.trim()
    let message = ''
    let unfinResult: UnfinaliseResponse | undefined
    const ok = await form.run(async () => {
      try {
        if (dialog === 'finalise') {
          const res = await finaliseEvent(eventId, {
            expected_revision: data.current?.revision ?? 0,
            expected_reward: data.event.winner_coin_reward,
            reason: why,
          })
          message = res.replayed ? 'Finalisation already applied.' : `Finalised (${res.total_issued} coins issued).`
        } else if (dialog === 'unfinalise') {
          unfinResult = await unfinaliseEvent(eventId, { reason: why })
          message = 'Finalisation reversed.'
        } else if (dialog === 'settle') {
          await settleEvent(eventId, { reason: why })
          message = 'Event settled.'
        } else if (dialog === 'unsettle') {
          await unsettleEvent(eventId, { reason: why })
          message = 'Event returned to Finalised.'
        }
      } catch (err) {
        if (err instanceof ApiError && err.blockers) {
          if (dialog === 'finalise') setAdminBlockers(err.blockers)
          if (dialog === 'settle') setSettleBlockers(err.blockers)
        }
        throw err
      }
    })
    if (ok) {
      setDialog(null)
      setReason('')
      onDone(message, unfinResult)
    }
  }

  return (
    <>
      <section aria-labelledby="finalisation-heading">
        <h3 id="finalisation-heading">Finalisation</h3>
        {state === 'RESULTS_PENDING' && (
          <>
            <BlockerList blockers={adminBlockers} title="Finalisation is blocked by:" />
            <h4>Winner reward preview ({data.total_preview} coins total)</h4>
            {data.recipients_preview.length === 0 ? (
              <p>No winner coins will be issued.</p>
            ) : (
              <ul>
                {data.recipients_preview.map((r) => (
                  <li key={r.registration}>
                    #{r.position}: {r.participant.name} ({r.participant.unique_user_id}) — {r.share} coins
                    {r.team ? ` (${r.team_name ?? r.team})` : ''}
                  </li>
                ))}
              </ul>
            )}
            {openForResults && (
              <p>
                <button type="button" onClick={() => { setReason(''); setLocalError(null); setDialog('finalise') }}>
                  Finalise winners
                </button>
              </p>
            )}
          </>
        )}

        {data.finalisation !== null && (
          <>
            <p>
              Live finalisation <strong>{data.finalisation.ref}</strong> · Reward: {data.finalisation.reward} · Reason: {data.finalisation.reason}
            </p>
            {data.finalisation.awards.length > 0 && (
              <table>
                <caption>Finalisation awards</caption>
                <thead>
                  <tr>
                    <th>Position</th>
                    <th>Recipient</th>
                    <th>Share</th>
                    <th>Entry</th>
                  </tr>
                </thead>
                <tbody>
                  {data.finalisation.awards.map((a) => (
                    <tr key={`${a.registration}-${a.participant.unique_user_id}`}>
                      <td>#{a.position}</td>
                      <td>
                        {a.participant.name} ({a.participant.unique_user_id}){a.team ? ` · ${a.team}` : ''}
                      </td>
                      <td>{a.share}</td>
                      <td>{a.entry ?? '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {state === 'ADMIN_FINALIZED' && openForResults && (
              <p>
                <button type="button" className="button-danger" onClick={() => { setReason(''); setLocalError(null); setDialog('unfinalise') }}>
                  Unfinalise
                </button>
              </p>
            )}
          </>
        )}
      </section>

      {(state === 'ADMIN_FINALIZED' || state === 'SETTLED') && (
        <section aria-labelledby="settlement-heading">
          <h3 id="settlement-heading">Settlement</h3>
          {state === 'ADMIN_FINALIZED' && (
            <>
              <BlockerList blockers={settleBlockers} title="Settlement is blocked by:" />
              {openForResults && (
                <p>
                  <button type="button" onClick={() => { setReason(''); setLocalError(null); setDialog('settle') }}>
                    Settle event
                  </button>
                </p>
              )}
            </>
          )}
          {state === 'SETTLED' && (
            <>
              <p>This event is settled. Event-linked coin corrections are locked until unsettled.</p>
              {openForResults && (
                <p>
                  <button type="button" className="button-secondary" onClick={() => { setReason(''); setLocalError(null); setDialog('unsettle') }}>
                    Unsettle event
                  </button>
                </p>
              )}
            </>
          )}
        </section>
      )}

      <Dialog
        open={dialog !== null}
        title={
          dialog === 'finalise'
            ? 'Finalise winners'
            : dialog === 'unfinalise'
              ? 'Unfinalise event'
              : dialog === 'settle'
                ? 'Settle event'
                : dialog === 'unsettle'
                  ? 'Unsettle event'
                  : ''
        }
        onClose={() => !form.busy && setDialog(null)}
      >
        {dialog !== null && (
          <form ref={form.formRef} onSubmit={submitAction} noValidate>
            {dialog === 'finalise' && (
              <p>
                Issues WINNER_REWARD entries totalling {data.total_preview} coins for revision {data.current?.revision ?? 0} (configured reward {data.event.winner_coin_reward}).
              </p>
            )}
            {dialog === 'unfinalise' && (
              <p>
                Reverses every winner reward via linked REVERSAL entries (recording shortfalls if spent) and returns the event to Results pending. Any settled prediction markets remain settled.
              </p>
            )}
            {dialog === 'settle' && <p>Marks all coin activity for this event settled and blocks event-linked corrections until unsettled.</p>}
            {dialog === 'unsettle' && <p>Reopens the event to Finalised so event-linked corrections can run.</p>}
            <ReasonField id="results-admin-reason" value={reason} onChange={setReason} error={localError ?? form.fieldErrors.reason} lead="Required." />
            <FormError message={form.formError ?? form.fieldErrors.event ?? form.fieldErrors.finalisation ?? form.fieldErrors.expected_revision ?? form.fieldErrors.expected_reward ?? null} />
            <RetryAfter message={form.retry.message} wait={form.retry.wait} />
            <p>
              <button type="submit" className={dialog === 'unfinalise' ? 'button-danger' : undefined} disabled={form.disabled}>
                Confirm
              </button>{' '}
              <button type="button" className="button-secondary" disabled={form.busy} onClick={() => setDialog(null)}>
                Cancel
              </button>
            </p>
          </form>
        )}
      </Dialog>
    </>
  )
}
