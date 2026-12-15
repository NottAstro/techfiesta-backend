import { useState } from 'react'
import type { FormEvent } from 'react'
import { OBSERVATIONS, flagAttempt } from '../../api/sidequest'
import type { FlagObservation } from '../../api/sidequest'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { useAction } from './shared'

// Slice 4.8c (plan C.8): mobile-friendly flag form with observation checklist, mandatory reason, optional
// disqualification recommendation (ED-18) and evidence upload (max 3 files, JPG/PNG/PDF).

const OBSERVATION_LABELS: Record<FlagObservation, string> = {
  PHONE: 'Phone use',
  SECOND_PERSON: 'Second person at terminal',
  CHANGED_TERMINAL: 'Changed terminal',
  SHARED_TERMINAL: 'Shared terminal',
  SWAPPED_SEATS: 'Swapped seats',
  OUTSIDE_ASSISTANCE: 'Outside assistance',
  OTHER: 'Other',
}

export function FlagForm({
  attemptRef,
  onFlagged,
  onCancel,
}: {
  attemptRef: string
  onFlagged: (flagRef: string) => void
  onCancel?: () => void
}) {
  const [observation, setObservation] = useState<FlagObservation>('PHONE')
  const [reason, setReason] = useState('')
  const [recommendDq, setRecommendDq] = useState(false)
  const [files, setFiles] = useState<File[]>([])
  const act = useAction()

  return (
    <form
      aria-label={`Flag attempt ${attemptRef}`}
      onSubmit={(e: FormEvent) => {
        e.preventDefault()
        void act.run(async () => {
          const res = await flagAttempt(attemptRef, {
            observation,
            reason: reason.trim(),
            recommended_outcome: recommendDq ? 'DISQUALIFY' : '',
            evidence: files,
          })
          onFlagged(res.flag.ref)
        })
      }}
    >
      <p role="note">Flags cannot be edited or withdrawn once submitted.</p>
      <SelectField
        id={`flag-obs-${attemptRef}`}
        label="Observation"
        value={observation}
        onChange={(val) => setObservation(val as FlagObservation)}
        options={OBSERVATIONS.map((o) => ({ value: o, label: OBSERVATION_LABELS[o] }))}
      />
      <Field
        id={`flag-reason-${attemptRef}`}
        label="Reason"
        value={reason}
        onChange={setReason}
        multiline
      />
      <div>
        <label htmlFor={`flag-dq-${attemptRef}`}>
          <input
            id={`flag-dq-${attemptRef}`}
            type="checkbox"
            checked={recommendDq}
            onChange={(e) => setRecommendDq(e.target.checked)}
          />{' '}
          Recommend disqualification
        </label>
      </div>
      <div>
        <label htmlFor={`flag-ev-${attemptRef}`}>Evidence attachments (optional, max 3: JPEG, PNG, PDF)</label>
        <input
          id={`flag-ev-${attemptRef}`}
          type="file"
          multiple
          accept="image/*,application/pdf,.jpg,.jpeg,.png,.pdf"
          onChange={(e) => setFiles(Array.from(e.target.files ?? []).slice(0, 3))}
        />
      </div>
      <FormError message={act.error} />
      <div>
        <button type="submit" disabled={act.busy || reason.trim() === ''}>
          Submit flag
        </button>
        {onCancel && (
          <button type="button" onClick={onCancel} disabled={act.busy}>
            Cancel
          </button>
        )}
      </div>
    </form>
  )
}
