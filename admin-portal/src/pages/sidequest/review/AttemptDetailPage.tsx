import { useState } from 'react'
import type { FormEvent } from 'react'
import { useParams } from 'react-router'
import {
  ATTEMPT_REF,
  addAttemptNote,
  evidenceDownloadUrl,
  forceSettleAttempt,
  getAttemptDetail,
  reviewAttempt,
} from '../../../api/sidequest'
import type { AttemptDetail, NoteKind, ReviewDecisionKind } from '../../../api/sidequest'
import { can } from '../../../auth/capabilities'
import type { Role } from '../../../api/types'
import { formatInstant } from '../../../auth/roleLabels'
import { Field, SelectField } from '../../../components/Field'
import { FormError } from '../../../components/FormError'
import { NavGate } from '../../../components/NavGate'
import { PageHeading } from '../../../components/PageHeading'
import { Empty, ErrorState, Loading } from '../../../components/states/States'
import { useLoad } from '../../../hooks/useLoad'
import { FlagForm } from '../FlagForm'
import { useAction } from '../shared'

// Slice 4.8c (plan C.8): attempt detail, timeline, tier threshold comparison, private evidence downloads,
// human decision panel (server-verified) and Admin force-settle (typed confirmation + mandatory reason).

export function AttemptDetailPage() {
  return (
    <NavGate path="/sidequest">
      {(role) =>
        can(role, 'VIEW_ATTEMPTS') ? (
          <AttemptView role={role} />
        ) : (
          <>
            <PageHeading>Attempt detail</PageHeading>
            <p>You do not have permission to view SideQuest attempts.</p>
          </>
        )
      }
    </NavGate>
  )
}

function AttemptView({ role }: { role: Role }) {
  const { ref = '' } = useParams()
  const valid = ATTEMPT_REF.test(ref)
  const load = useLoad(() => (valid ? getAttemptDetail(ref) : Promise.reject(new Error('bad ref'))), [ref])
  if (!valid) return <><PageHeading>Attempt detail</PageHeading><Empty>There is no such attempt.</Empty></>
  return (
    <>
      <PageHeading>Attempt {ref}</PageHeading>
      {load.state.kind === 'loading' && <Loading />}
      {load.state.kind === 'error' && (
        <ErrorState
          message={load.state.message}
          onRetry={load.state.noAccess ? undefined : () => load.reload({ quiet: false })}
        />
      )}
      {load.state.kind === 'ready' && (
        <AttemptBody detail={load.state.data} role={role} reload={() => load.reload()} />
      )}
    </>
  )
}

function AttemptBody({ detail, role, reload }: { detail: AttemptDetail; role: Role; reload: () => void }) {
  const [notes, setNotes] = useState('')
  const [reasonCode, setReasonCode] = useState('')
  const [noteKind, setNoteKind] = useState<NoteKind>('NOTE')
  const [noteText, setNoteText] = useState('')
  const [showFlag, setShowFlag] = useState(false)
  const [settleOutcome, setSettleOutcome] = useState<'APPROVE' | 'DENY'>('DENY')
  const [settleReason, setSettleReason] = useState('')
  const [settleConfirm, setSettleConfirm] = useState('')
  const [statusMsg, setStatusMsg] = useState<string | null>(null)
  const act = useAction()
  const canEvidence = can(role, 'VIEW_EVIDENCE') && detail.visibility === 'FULL'

  return (
    <>
      <section aria-label="Attempt summary">
        <dl>
          <dt>State</dt>
          <dd>{detail.state}</dd>
          <dt>Event</dt>
          <dd>{detail.event_ref}</dd>
          <dt>Day &amp; Attempt #</dt>
          <dd>
            Day {detail.festival_day}, #{detail.attempt_number_for_day}
          </dd>
          <dt>Tier</dt>
          <dd>{detail.tier.label}</dd>
          <dt>Terminal</dt>
          <dd>{detail.terminal_assigned ?? '—'}</dd>
          {detail.quest_type && (
            <>
              <dt>Quest type</dt>
              <dd>{detail.quest_type}</dd>
            </>
          )}
          {detail.mystery_ref && (
            <>
              <dt>Mystery Quest</dt>
              <dd>
                {detail.mystery_title ?? detail.mystery_ref} ({detail.mystery_ref}
                {detail.activity_kind ? ` · ${detail.activity_kind}` : ''})
              </dd>
            </>
          )}
          {detail.mystery_photo_ref && (
            <>
              <dt>Submitted photo</dt>
              <dd>
                {canEvidence ? (
                  <a href={evidenceDownloadUrl(detail.mystery_photo_ref)} download>
                    Download photo ({detail.mystery_photo_ref})
                  </a>
                ) : (
                  detail.mystery_photo_ref
                )}
              </dd>
            </>
          )}
          <dt>Started</dt>
          <dd>{formatInstant(detail.started_at)}</dd>
          {detail.completed_at && (
            <>
              <dt>Completed</dt>
              <dd>{formatInstant(detail.completed_at)}</dd>
            </>
          )}
          {detail.visibility === 'FULL' && detail.participant && (
            <>
              <dt>Participant</dt>
              <dd>
                {detail.participant.full_name} ({detail.participant.unique_user_id})
              </dd>
            </>
          )}
          {detail.reward_entry_ref && (
            <>
              <dt>Attempt reward</dt>
              <dd>{detail.reward_entry_ref}</dd>
            </>
          )}
          {detail.first_completion_entry_ref && (
            <>
              <dt>First completion reward</dt>
              <dd>{detail.first_completion_entry_ref}</dd>
            </>
          )}
        </dl>
      </section>

      {detail.visibility === 'FULL' && (
        <section aria-label="Result and thresholds">
          <h2>Result &amp; tier thresholds</h2>
          {detail.result ? (
            <ul>
              <li>
                Accuracy: {detail.result.accuracy ?? '—'}% (min {detail.tier.min_accuracy ?? 'none'})
              </li>
              <li>
                Score: {detail.result.score ?? '—'} (min {detail.tier.min_score ?? 'none'})
              </li>
              <li>
                Speed: {detail.result.speed ?? '—'} (min {detail.tier.min_speed ?? 'none'})
              </li>
              <li>Time taken: {detail.result.time_taken_ms ?? '—'} ms</li>
              <li>Result file: {detail.result.result_file_ref ?? '—'}</li>
              <li>Tier reward: {detail.tier.reward_coins ?? 0} coins</li>
            </ul>
          ) : (
            <p>No result uploaded yet.</p>
          )}
        </section>
      )}

      {detail.flags.length > 0 && (
        <section aria-label="Flags">
          <h2>Flags</h2>
          <ul>
            {detail.flags.map((f) => (
              <li key={f.ref}>
                <strong>{f.ref}</strong> ({f.observation}): {f.reason}
                {f.recommended_outcome ? ` [Recommended: ${f.recommended_outcome}]` : ''}
                {f.resolution ? ` — Resolved: ${f.resolution.kind} (${f.resolution.decision})` : ' — Unresolved'}
              </li>
            ))}
          </ul>
        </section>
      )}

      {detail.notes.length > 0 && (
        <section aria-label="Notes and evidence">
          <h2>Notes &amp; evidence</h2>
          <ul>
            {detail.notes.map((n) => (
              <li key={n.id}>
                [{n.kind}] {n.text || 'Attachment'}
                {canEvidence && n.evidence_ref && (
                  <>
                    {' '}
                    <a href={evidenceDownloadUrl(n.evidence_ref)} download>
                      Download evidence ({n.evidence_ref})
                    </a>
                  </>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}

      {detail.decisions && detail.decisions.length > 0 && (
        <section aria-label="Review history">
          <h2>Review decisions</h2>
          <ul>
            {detail.decisions.map((d, idx) => (
              <li key={idx}>
                {d.decision}
                {d.forced ? ' (forced)' : ''}
                {d.threshold_unmet ? ` [${d.threshold_unmet}]` : ''}: {d.notes || d.reason_code || '—'}
              </li>
            ))}
          </ul>
        </section>
      )}

      {statusMsg && <p role="status">{statusMsg}</p>}
      <FormError message={act.error} />

      {detail.visibility === 'FULL' &&
        can(role, 'REVIEW_ATTEMPTS') &&
        detail.allowed_decisions &&
        detail.allowed_decisions.length > 0 && (
          <section aria-label="Review decision">
            <h2>Review decision</h2>
            <Field id="rev-code" label="Reason code (optional)" value={reasonCode} onChange={setReasonCode} />
            <Field id="rev-notes" label="Notes (required for reject/disqualify)" value={notes} onChange={setNotes} />
            <div>
              {detail.allowed_decisions.map((dec: ReviewDecisionKind) => (
                <button
                  key={dec}
                  type="button"
                  disabled={act.busy}
                  onClick={() =>
                    void act.run(async () => {
                      const res = await reviewAttempt(detail.ref, {
                        decision: dec,
                        reason_code: reasonCode.trim(),
                        notes: notes.trim(),
                        version: detail.version,
                      })
                      setStatusMsg(`Decision ${res.decision.decision} recorded.`)
                      reload()
                    })
                  }
                >
                  {dec}
                </button>
              ))}
            </div>
          </section>
        )}

      {detail.can_force_settle && can(role, 'FORCE_SETTLE_FLAGS') && (
        <section aria-label="Force settle">
          <h2>Admin force-settle</h2>
          <form
            onSubmit={(e: FormEvent) => {
              e.preventDefault()
              void act.run(async () => {
                await forceSettleAttempt(detail.ref, { outcome: settleOutcome, reason: settleReason.trim() })
                setStatusMsg(`Attempt ${detail.ref} force-settled (${settleOutcome}).`)
                setSettleReason('')
                setSettleConfirm('')
                reload()
              })
            }}
          >
            <SelectField
              id="fs-outcome"
              label="Outcome"
              value={settleOutcome}
              onChange={(v) => setSettleOutcome(v as 'APPROVE' | 'DENY')}
              options={[
                { value: 'DENY', label: 'Deny (REJECTED)' },
                { value: 'APPROVE', label: 'Approve (pay if threshold met)' },
              ]}
            />
            <Field id="fs-reason" label="Reason" value={settleReason} onChange={setSettleReason} multiline />
            <Field
              id="fs-confirm"
              label="Type SETTLE to confirm"
              value={settleConfirm}
              onChange={setSettleConfirm}
            />
            <button
              type="submit"
              disabled={act.busy || settleReason.trim() === '' || settleConfirm.trim() !== 'SETTLE'}
            >
              Force settle
            </button>
          </form>
        </section>
      )}

      {can(role, 'FLAG_ATTEMPT') && (
        <section aria-label="Actions">
          <button type="button" onClick={() => setShowFlag((v) => !v)}>
            {showFlag ? 'Hide flag form' : 'Raise flag'}
          </button>
          {showFlag && (
            <FlagForm
              attemptRef={detail.ref}
              onCancel={() => setShowFlag(false)}
              onFlagged={(flagRef) => {
                setShowFlag(false)
                setStatusMsg(`Flag ${flagRef} raised.`)
                reload()
              }}
            />
          )}
          <form
            aria-label="Add note"
            onSubmit={(e: FormEvent) => {
              e.preventDefault()
              void act.run(async () => {
                await addAttemptNote(detail.ref, { kind: noteKind, text: noteText.trim() })
                setNoteText('')
                setStatusMsg('Note saved.')
                reload()
              })
            }}
          >
            <SelectField
              id="note-kind"
              label="Note kind"
              value={noteKind}
              onChange={(v) => setNoteKind(v as NoteKind)}
              options={[
                { value: 'NOTE', label: 'Note' },
                { value: 'OBSERVED_BEHAVIOUR', label: 'Observed behaviour' },
                { value: 'TERMINAL_INFO', label: 'Terminal info' },
                { value: 'REASON_CODE', label: 'Reason code' },
              ]}
            />
            <Field id="note-text" label="Note text" value={noteText} onChange={setNoteText} />
            <button type="submit" disabled={act.busy || noteText.trim() === ''}>
              Add note
            </button>
          </form>
        </section>
      )}
    </>
  )
}
