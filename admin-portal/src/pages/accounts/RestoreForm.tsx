import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { restoreAccount } from '../../api/accounts'
import type { AccountSummary, IdentityDocument } from '../../api/accounts'
import { Field } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { useApiForm } from '../../hooks/useApiForm'

// ED-C4: restoring a taken-over participant account. The Admin checks the person's identity document in
// person; only its type is sent, never a number or an image. The server decides every rule.

const DOCUMENTS: Record<string, { value: IdentityDocument; label: string }> = {
  NMIMS: { value: 'NMIMS_ID_CARD', label: 'college ID card' },
  EXTERNAL: { value: 'GOVERNMENT_PHOTO_ID', label: 'government photo ID matched to the registration' },
}

interface Props {
  target: AccountSummary
  onCancel: () => void
  onBusy: (busy: boolean) => void
  onDone: (account: AccountSummary) => void
}

export function RestoreForm({ target, onCancel, onBusy, onDone }: Props) {
  const form = useApiForm(['email', 'identity_document', 'reason'])
  const [email, setEmail] = useState('')
  const [reason, setReason] = useState('')
  const [checked, setChecked] = useState(false)
  const [unchecked, setUnchecked] = useState(false)
  const document = DOCUMENTS[target.participant_type === 'NMIMS' ? 'NMIMS' : 'EXTERNAL']!

  useEffect(() => {
    onBusy(form.busy)
    return () => onBusy(false)
  }, [form.busy, onBusy])

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (!checked) {
      form.clearErrors()
      setUnchecked(true)
      return
    }
    setUnchecked(false)
    let restored: AccountSummary | null = null
    const ok = await form.run(async () => {
      restored = (await restoreAccount(target.id, { email: email.trim(), identity_document: document.value, reason: reason.trim() })).account
    })
    if (ok && restored !== null) onDone(restored)
  }

  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <p>
        {target.name} ({target.email ?? 'no email'}). Restoring sets a new email address, signs the account out everywhere, removes the current password and pending changes, and emails a reset code to the new address. The current address is told that it changed.
      </p>
      <p>
        Check the person&apos;s {document.label} in person first. Do not record its number. Ask them to set the new password with &quot;Forgot password&quot; and the new address.
      </p>
      <Field id="email" label="New email address" type="email" value={email} onChange={setEmail} autoComplete="off" error={form.fieldErrors.email} />
      <div className="field">
        <label>
          <input type="checkbox" checked={checked} onChange={(e) => setChecked(e.target.checked)} /> I checked the {document.label} in person.
        </label>
      </div>
      {(unchecked || form.fieldErrors.identity_document) && (
        <p role="alert" className="form-error">
          {unchecked ? 'Confirm that you checked the identity document.' : form.fieldErrors.identity_document}
        </p>
      )}
      <ReasonField id="reason" value={reason} onChange={setReason} error={form.fieldErrors.reason} lead="Required. It is recorded in the audit log." />
      <FormError message={form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>
          Restore account
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onCancel}>
          Cancel
        </button>
      </p>
    </form>
  )
}
