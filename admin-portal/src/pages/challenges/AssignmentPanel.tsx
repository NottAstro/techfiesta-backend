import { useEffect, useState } from 'react'
import { decideAssignment, downloadEvidence, getAssignment } from '../../api/challenges'
import type { Assignment, EvidenceFile } from '../../api/challenges'
import { previewUrl } from '../../api/blobs'
import { FormError } from '../../components/FormError'
import { ReasonField } from '../../components/ReasonField'
import { ErrorState, Loading } from '../../components/states/States'
import { useLoad } from '../../hooks/useLoad'
import { failure, useAction } from '../sidequest/shared'

const yes = (required: boolean, at: string | null, ref: string | null) => {
  if (!required) return 'Not required'
  return at === null ? 'Not met' : `Met at ${at}${ref === null ? '' : ` (${ref})`}`
}

/** One submitted image. The bytes are fetched only when asked (each view is audited) and shown from a blob. */
function Evidence({ assignment, file }: { assignment: string; file: EvidenceFile }) {
  const [url, setUrl] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)

  useEffect(() => () => {
    if (url !== null) URL.revokeObjectURL(url)
  }, [url])

  async function show() {
    setProblem(null)
    try {
      const { blob } = await downloadEvidence(assignment, file.file_ref)
      setUrl(previewUrl(blob, file.type === 'png' ? 'image/png' : 'image/jpeg'))
    } catch (error) {
      setProblem(failure(error))
    }
  }

  const label = `Evidence ${file.position}`
  return (
    <li>
      {file.removed ? (
        <p>{label} has been removed.</p>
      ) : url === null ? (
        <button type="button" onClick={() => void show()}>
          Show {label.toLowerCase()}
        </button>
      ) : (
        <img src={url} alt={label} style={{ maxWidth: '100%' }} />
      )}
      <FormError message={problem} />
    </li>
  )
}

function Decide({ assignment, onDone }: { assignment: Assignment; onDone: () => void }) {
  const [reason, setReason] = useState('')
  const act = useAction()

  function decide(decision: 'COMPLETE' | 'FAIL') {
    void act.run(async () => {
      await decideAssignment(assignment.ref, decision, reason)
      setReason('')
      onDone()
    })
  }

  const blank = reason.trim() === ''
  return (
    <form aria-label="Decision" onSubmit={(e) => e.preventDefault()}>
      <ReasonField id="challenge-reason" value={reason} onChange={setReason} lead="Required." />
      <button type="button" disabled={act.busy || blank} onClick={() => decide('COMPLETE')}>
        Complete and reward {assignment.reward_coins} coins
      </button>{' '}
      <button type="button" disabled={act.busy || blank} onClick={() => decide('FAIL')}>
        Mark as failed
      </button>
      <FormError message={act.error} />
    </form>
  )
}

export function AssignmentPanel({ assignmentRef, onDecided }: { assignmentRef: string; onDecided: () => void }) {
  const loaded = useLoad(() => getAssignment(assignmentRef), [assignmentRef])
  if (loaded.state.kind === 'loading') return <Loading />
  if (loaded.state.kind === 'error') return <ErrorState message={loaded.state.message} onRetry={() => loaded.reload({ quiet: false })} />
  const a = loaded.state.data
  const rows: [string, string][] = [
    ['State', a.state],
    ['Participant', a.participant ?? ''],
    ['Description', a.description],
    ['Failure conditions', a.failure_conditions],
    ['Verification', a.verification_method],
    ['Complete by', a.completion_deadline],
    ['Registration', yes(a.requires_registration, a.registration_confirmed_at, a.registration_ref)],
    ['Payment', yes(a.requires_payment, a.payment_confirmed_at, a.payment_ref)],
    ['Evidence', a.requires_evidence ? (a.evidence_ref ?? 'Not sent') : 'Not required'],
  ]
  if (a.verified_by !== null) rows.push(['Decided by', a.verified_by])
  if (a.verification_reason) rows.push(['Reason given', a.verification_reason])
  if (a.failure_reason) rows.push(['Failure', a.failure_reason])
  if (a.reward_entry_ref !== null) rows.push(['Reward entry', a.reward_entry_ref])
  if (a.reward_blocked_reason) rows.push(['Reward blocked', a.reward_blocked_reason])
  if (a.sweep_deferred_at !== null) rows.push(['Deadline held since', a.sweep_deferred_at])
  return (
    <section aria-label={`Assignment ${a.ref}`}>
      <h2>
        {a.ref}: {a.name}
      </h2>
      <dl>
        {rows.map(([term, value]) => (
          <div key={term}>
            <dt>{term}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      {a.evidence.length > 0 && (
        <ul aria-label="Evidence files">
          {a.evidence.map((file) => (
            <Evidence key={file.file_ref} assignment={a.ref} file={file} />
          ))}
        </ul>
      )}
      {a.can_review && (
        <Decide
          assignment={a}
          onDone={() => {
            loaded.reload()
            onDecided()
          }}
        />
      )}
    </section>
  )
}
