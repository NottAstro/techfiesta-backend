import { useState } from 'react'
import type { FormEvent } from 'react'
import { verifyMysteryCompletion } from '../../../api/mystery'
import type { Role } from '../../../api/types'
import { can } from '../../../auth/capabilities'
import { Field, SelectField } from '../../../components/Field'
import { FormError } from '../../../components/FormError'
import { NavGate } from '../../../components/NavGate'
import { PageHeading } from '../../../components/PageHeading'
import { useAction } from '../shared'

export function MysteryVerifyPage() {
  return (
    <NavGate path="/sidequest">
      {(role) =>
        can(role, 'VERIFY_MYSTERY_COMPLETION') ? (
          <VerifyForm role={role} />
        ) : (
          <>
            <PageHeading>Mystery Quest verification</PageHeading>
            <p>You do not have permission to verify Mystery Quest completions.</p>
          </>
        )
      }
    </NavGate>
  )
}

function VerifyForm({ role }: { role: Role }) {
  const [identifierType, setIdentifierType] = useState<'qr' | 'sap_id' | 'unique_user_id'>('unique_user_id')
  const [identifier, setIdentifier] = useState('')
  const [questRef, setQuestRef] = useState('')
  const [reason, setReason] = useState('')
  const [approveNow, setApproveNow] = useState(false)
  const [resultMsg, setResultMsg] = useState<string | null>(null)
  const act = useAction()
  // FR-SQ-43: a Volunteer (PROCTOR) can NEVER approve or settle coins.
  const canApproveDirectly = can(role, 'REVIEW_ATTEMPTS')

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    void act.run(async () => {
      const res = await verifyMysteryCompletion({
        identifier_type: identifierType,
        identifier,
        reason,
        ...(questRef.trim() ? { quest_ref: questRef.trim() } : {}),
        ...(canApproveDirectly && approveNow ? { approve: true } : {}),
      })
      setResultMsg(
        `Verified attempt ${res.attempt.ref} in state ${res.attempt.state}${
          res.attempt.reward_entry_ref ? ` (reward ${res.attempt.reward_entry_ref})` : ''
        }.`,
      )
      setIdentifier('')
      setReason('')
    })
  }

  return (
    <>
      <PageHeading>Mystery Quest verification</PageHeading>
      {resultMsg && <p role="status">{resultMsg}</p>}
      <FormError message={act.error} />
      <form onSubmit={onSubmit}>
        <SelectField
          id="verify-id-type"
          label="Lookup key"
          value={identifierType}
          onChange={(v) => setIdentifierType(v as 'qr' | 'sap_id' | 'unique_user_id')}
          options={[
            { value: 'unique_user_id', label: 'Unique User ID' },
            { value: 'sap_id', label: 'SAP ID' },
            { value: 'qr', label: 'Ticket QR token' },
          ]}
        />
        <Field id="verify-id" label="Participant identifier" value={identifier} onChange={setIdentifier} />
        <Field id="verify-quest" label="Quest ref (optional)" value={questRef} onChange={setQuestRef} />
        <Field id="verify-reason" label="Verification note / reason (required)" value={reason} onChange={setReason} multiline />
        {canApproveDirectly && (
          <label>
            <input type="checkbox" checked={approveNow} onChange={(e) => setApproveNow(e.target.checked)} /> Approve and issue
            reward immediately
          </label>
        )}
        <button type="submit" disabled={act.busy || !identifier.trim() || !reason.trim()}>
          Verify completion
        </button>
      </form>
    </>
  )
}
