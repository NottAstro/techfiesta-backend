import { useState } from 'react'
import type { FormEvent } from 'react'
import { METHODS } from '../../api/challenges'
import type { Challenge, ChallengeFields, VerificationMethod } from '../../api/challenges'
import { Field, SelectField } from '../../components/Field'
import { nullableWhole, whole } from '../sidequest/shared'

type Fee = 'unset' | 'free' | 'paid'
type Who = 'ALL' | 'NMIMS' | 'EXTERNAL'

const METHOD_LABELS: Record<VerificationMethod, string> = {
  AUTOMATIC: 'Automatic',
  STAFF_VERIFIED: 'Staff verified',
  EVIDENCE_REVIEWED: 'Evidence reviewed',
}

function whoOf(rules: Record<string, unknown> | undefined): Who {
  const types = rules?.['participant_types']
  return Array.isArray(types) && types.length === 1 ? (types[0] as Who) : 'ALL'
}

/** One challenge, new or being edited. The server checks every rule between the fields and its answer is
 *  shown; a fee left undecided is stored and blocks approval (FR-CHL-7f). */
export function ChallengeForm({
  initial,
  busy,
  onSave,
  onCancel,
}: {
  initial: Challenge | null
  busy: boolean
  onSave: (fields: ChallengeFields) => Promise<boolean>
  onCancel?: () => void
}) {
  const [name, setName] = useState(initial?.name ?? '')
  const [description, setDescription] = useState(initial?.description ?? '')
  const [failure, setFailure] = useState(initial?.failure_conditions ?? '')
  const [accept, setAccept] = useState(String(initial?.acceptance_offset_minutes ?? ''))
  const [complete, setComplete] = useState(String(initial?.completion_offset_minutes ?? ''))
  const [method, setMethod] = useState<VerificationMethod>(initial?.verification_method ?? 'STAFF_VERIFIED')
  const [eventId, setEventId] = useState(initial?.required_event_id ? String(initial.required_event_id) : '')
  const [registration, setRegistration] = useState(initial?.requires_registration ?? false)
  const [payment, setPayment] = useState(initial?.requires_payment ?? false)
  const [fee, setFee] = useState<Fee>(initial?.is_free === true ? 'free' : initial?.is_free === false ? 'paid' : 'unset')
  const [amount, setAmount] = useState(initial?.is_free === false ? String(initial.acceptance_fee ?? '') : '')
  const [reward, setReward] = useState(String(initial?.reward_coins ?? ''))
  const [who, setWho] = useState<Who>(whoOf(initial?.eligibility_rules))
  const [active, setActive] = useState(initial?.active ?? true)

  async function submit(event: FormEvent) {
    event.preventDefault()
    const fields: Record<string, unknown> = {
      name,
      description,
      failure_conditions: failure,
      acceptance_offset_minutes: whole(accept),
      completion_offset_minutes: whole(complete),
      verification_method: method,
      requires_evidence: method === 'EVIDENCE_REVIEWED',
      required_event_id: nullableWhole(eventId),
      requires_registration: registration,
      requires_payment: payment,
      is_free: fee === 'unset' ? null : fee === 'free',
      acceptance_fee: fee === 'paid' ? nullableWhole(amount) : fee === 'free' ? 0 : null,
      reward_coins: whole(reward),
    }
    if (initial) fields['active'] = active
    // Sent only when changed, so rules set elsewhere (campus, year, programme) are not overwritten.
    if (who !== whoOf(initial?.eligibility_rules)) {
      fields['eligibility_rules'] = { ...initial?.eligibility_rules, participant_types: who === 'ALL' ? ['NMIMS', 'EXTERNAL'] : [who] }
    }
    const saved = await onSave(fields as ChallengeFields)
    if (saved && !initial) {
      setName('')
      setDescription('')
      setFailure('')
    }
  }

  return (
    <form onSubmit={(e) => void submit(e)} aria-label={initial ? `Edit ${initial.name}` : 'New challenge'}>
      <Field id="ch-name" label="Challenge name" value={name} onChange={setName} maxLength={120} />
      <Field id="ch-desc" label="Description shown to the participant" value={description} onChange={setDescription} multiline />
      <Field id="ch-fail" label="Failure conditions" value={failure} onChange={setFailure} multiline />
      <Field id="ch-accept" label="Accept within (minutes from assignment)" value={accept} onChange={setAccept} inputMode="numeric" />
      <Field id="ch-complete" label="Complete within (minutes from assignment)" value={complete} onChange={setComplete} inputMode="numeric" />
      <SelectField
        id="ch-method"
        label="Completion is verified"
        value={method}
        onChange={(v) => setMethod(v as VerificationMethod)}
        options={METHODS.map((m) => ({ value: m, label: METHOD_LABELS[m] }))}
      />
      <Field id="ch-event" label="Required event ID (optional)" value={eventId} onChange={setEventId} inputMode="numeric" />
      <label>
        <input type="checkbox" checked={registration} onChange={(e) => setRegistration(e.target.checked)} /> Needs a confirmed registration
      </label>
      <label>
        <input type="checkbox" checked={payment} onChange={(e) => setPayment(e.target.checked)} /> Needs a confirmed payment
      </label>
      <SelectField
        id="ch-fee-kind"
        label="Acceptance fee"
        value={fee}
        onChange={(v) => setFee(v as Fee)}
        options={[
          { value: 'unset', label: 'Not decided (blocks approval)' },
          { value: 'free', label: 'Free' },
          { value: 'paid', label: 'Costs coins' },
        ]}
      />
      {fee === 'paid' && <Field id="ch-fee" label="Fee in whole coins" value={amount} onChange={setAmount} inputMode="numeric" />}
      <Field id="ch-reward" label="Reward in coins" value={reward} onChange={setReward} inputMode="numeric" />
      <SelectField
        id="ch-who"
        label="Who may receive it"
        value={who}
        onChange={(v) => setWho(v as Who)}
        options={[
          { value: 'ALL', label: 'All participants' },
          { value: 'NMIMS', label: 'NMIMS students only' },
          { value: 'EXTERNAL', label: 'External participants only' },
        ]}
      />
      {initial && (
        <label>
          <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> Offered in this pool
        </label>
      )}
      <button type="submit" disabled={busy}>
        {initial ? 'Save challenge' : 'Add challenge'}
      </button>
      {onCancel && (
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
      )}
    </form>
  )
}
