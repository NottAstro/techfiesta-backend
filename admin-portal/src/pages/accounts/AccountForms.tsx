import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { changeRole, createAccount, forcePasswordReset, issueCredential, reinstateAccount, suspendAccount } from '../../api/accounts'
import type { AccountSummary, CredentialResult, Mechanism, StaffRole } from '../../api/accounts'
import type { Role } from '../../api/types'
import { creatableRoles, mechanismsFor, STAFF_ROLES } from '../../auth/accountActions'
import { formatInstant, ROLE_LABELS } from '../../auth/roleLabels'
import { Field, SelectField } from '../../components/Field'
import { ReasonField } from '../../components/ReasonField'
import { FormError } from '../../components/FormError'
import { RetryAfter } from '../../components/RetryAfter'
import { useApiForm } from '../../hooks/useApiForm'

// SUBJECT TO CP-Z: Task 10 contract (SD-70..SD-87), not yet ratified by the owner.
// Each form is the child of a <Dialog>, so its state (a typed reason, an issued temporary password) is
// discarded when the dialog closes.

interface FormProps {
  onCancel: () => void
  /** Told whether a request is in flight, so the page can refuse to dismiss the dialog meanwhile (AUD-05). */
  onBusy: (busy: boolean) => void
}

/** Reports the form's in-flight flag to the page, and clears it when the form unmounts. */
function useReportBusy(busy: boolean, onBusy: (busy: boolean) => void) {
  useEffect(() => {
    onBusy(busy)
    return () => onBusy(false)
  }, [busy, onBusy])
}

function Actions({ submit, busy, inFlight, onCancel }: { submit: string; busy: boolean; inFlight: boolean; onCancel: () => void }) {
  return (
    <p>
      <button type="submit" disabled={busy}>
        {submit}
      </button>{' '}
      <button type="button" className="button-secondary" disabled={inFlight} onClick={onCancel}>
        Cancel
      </button>
    </p>
  )
}

// --- Create ----------------------------------------------------------------------------------------------

export function CreateForm({ actor, onCancel, onBusy, onDone }: FormProps & { actor: Role; onDone: (a: AccountSummary) => void }) {
  const roles = creatableRoles(actor)
  const form = useApiForm(['name', 'email', 'role', 'phone'])
  useReportBusy(form.busy, onBusy)
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  // Never default to a privileged role: the picker starts on a placeholder unless only one role is possible.
  const [role, setRole] = useState<string>(roles.length === 1 ? (roles[0] ?? '') : '')
  const [roleError, setRoleError] = useState<string | undefined>()
  const [phone, setPhone] = useState('')

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (role === '') {
      form.clearErrors()
      setRoleError('Choose a role.')
      return
    }
    setRoleError(undefined)
    let created: AccountSummary | null = null
    const ok = await form.run(async () => {
      const body = { name: name.trim(), email: email.trim(), role: role as StaffRole, ...(phone.trim() ? { phone: phone.trim() } : {}) }
      created = (await createAccount(body)).account
    })
    if (ok && created !== null) onDone(created)
  }

  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <p>A setup link is emailed to the new account.</p>
      <Field id="name" label="Name" value={name} onChange={setName} autoComplete="off" error={form.fieldErrors.name} />
      <Field id="email" label="Email" type="email" value={email} onChange={setEmail} autoComplete="off" error={form.fieldErrors.email} />
      <SelectField
        id="role"
        label="Role"
        value={role}
        onChange={setRole}
        options={[...(roles.length === 1 ? [] : [{ value: '', label: 'Choose a role' }]), ...roles.map((r) => ({ value: r, label: ROLE_LABELS[r] }))]}
        error={roleError ?? form.fieldErrors.role}
      />
      <Field id="phone" label="Phone (optional)" value={phone} onChange={setPhone} autoComplete="off" error={form.fieldErrors.phone} />
      <FormError message={form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <Actions submit="Create account" busy={form.disabled} inFlight={form.busy} onCancel={onCancel} />
    </form>
  )
}

// --- Reason-only actions: suspend, reinstate, force reset --------------------------------------------------

export type ReasonKind = 'suspend' | 'reinstate' | 'force-reset'

const REASON_COPY: Record<ReasonKind, { blurb: string; submit: string }> = {
  suspend: {
    blurb: 'Suspending ends this account\u2019s sessions and revokes its issued credentials.',
    submit: 'Suspend',
  },
  reinstate: {
    blurb: 'Reinstating restores the account\u2019s state only. Its security state and credentials are untouched.',
    submit: 'Reinstate',
  },
  'force-reset': {
    blurb: 'The account must reset its password with an emailed code at its next sign-in, and all its sessions end.',
    submit: 'Force reset',
  },
}

export type ReasonResult = { account: AccountSummary } | { security: { id: number; security_state: AccountSummary['security_state'] } }

export function ReasonForm({ kind, target, onCancel, onBusy, onDone }: FormProps & { kind: ReasonKind; target: AccountSummary; onDone: (r: ReasonResult) => void }) {
  const form = useApiForm(['reason'])
  useReportBusy(form.busy, onBusy)
  const [reason, setReason] = useState('')
  const copy = REASON_COPY[kind]

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    let result: ReasonResult | null = null
    const ok = await form.run(async () => {
      const text = reason.trim()
      if (kind === 'suspend') result = { account: (await suspendAccount(target.id, text)).account }
      else if (kind === 'reinstate') result = { account: (await reinstateAccount(target.id, text)).account }
      else result = { security: (await forcePasswordReset(target.id, text)).account }
    })
    if (ok && result !== null) onDone(result)
  }

  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <p>
        {target.name} ({ROLE_LABELS[target.role]}). {copy.blurb}
      </p>
      <ReasonField id="reason" value={reason} onChange={setReason} error={form.fieldErrors.reason} lead="Required. It is recorded in the audit log." />
      <FormError message={form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <Actions submit={copy.submit} busy={form.disabled} inFlight={form.busy} onCancel={onCancel} />
    </form>
  )
}

// --- Role change -----------------------------------------------------------------------------------------

export function RoleForm({ target, onCancel, onBusy, onDone }: FormProps & { target: AccountSummary; onDone: (a: AccountSummary) => void }) {
  const options = STAFF_ROLES.filter((r) => r !== target.role)
  const form = useApiForm(['role', 'reason'])
  useReportBusy(form.busy, onBusy)
  const [role, setRole] = useState<string>('')
  const [roleError, setRoleError] = useState<string | undefined>()
  const [reason, setReason] = useState('')

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (role === '') {
      form.clearErrors()
      setRoleError('Choose a role.')
      return
    }
    setRoleError(undefined)
    let updated: AccountSummary | null = null
    const ok = await form.run(async () => {
      updated = (await changeRole(target.id, role as StaffRole, reason.trim())).account
    })
    if (ok && updated !== null) onDone(updated)
  }

  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <p>
        {target.name} is currently {ROLE_LABELS[target.role]}. Changing the role signs the user out everywhere (it applies from their next sign-in) and revokes any permission grants the new role cannot hold.
      </p>
      <SelectField id="role" label="New role" value={role} onChange={setRole} options={[{ value: '', label: 'Choose a role' }, ...options.map((r) => ({ value: r, label: ROLE_LABELS[r] }))]} error={roleError ?? form.fieldErrors.role} />
      <ReasonField id="reason" value={reason} onChange={setReason} error={form.fieldErrors.reason} lead="Required. It is recorded in the audit log." />
      <FormError message={form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <Actions submit="Change role" busy={form.disabled} inFlight={form.busy} onCancel={onCancel} />
    </form>
  )
}

// --- Credential setup ------------------------------------------------------------------------------------

const MECHANISM_LABELS: Record<Mechanism, string> = {
  SETUP_LINK: 'Email a setup link',
  TEMPORARY_PASSWORD: 'Issue a temporary password',
}

/** The temporary password lives in this component's state only. It is shown as plain text, never copied
 *  automatically, and discarded when the dialog (this form's parent) closes (A-10, FR-RBAC-14h). */
export function CredentialForm({
  actor,
  target,
  initialMechanism = 'SETUP_LINK',
  onCancel,
  onBusy,
  onIssued,
  onSecret,
}: FormProps & { actor: Role; target: AccountSummary; initialMechanism?: Mechanism; onIssued: () => void; onSecret: (shown: boolean) => void }) {
  const mechanisms = mechanismsFor(actor, target.is_self)
  const form = useApiForm([])
  useReportBusy(form.busy, onBusy)
  const [mechanism, setMechanism] = useState<Mechanism>(mechanisms.includes(initialMechanism) ? initialMechanism : 'SETUP_LINK')
  const [result, setResult] = useState<CredentialResult | null>(null)
  const [copyNote, setCopyNote] = useState('')
  const resultRef = useRef<HTMLParagraphElement>(null)

  // While a temporary password is on screen the dialog ignores backdrop clicks (the page is told), and focus
  // moves to the result so it is read out; the secret is dropped from state with this form.
  useEffect(() => {
    if (result === null) return
    resultRef.current?.focus()
    onSecret(result.mechanism === 'TEMPORARY_PASSWORD')
    return () => onSecret(false)
  }, [result, onSecret])

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    const ok = await form.run(async () => {
      setResult(await issueCredential(target.id, mechanism))
    })
    if (ok) onIssued()
  }

  if (result !== null) {
    return (
      <div>
        {result.mechanism === 'SETUP_LINK' ? (
          <p role="status" tabIndex={-1} ref={resultRef}>
            A setup link has been emailed to {target.name}. It is valid for {result.validity_hours} hours from sending.
          </p>
        ) : (
          <>
            <p role="status" tabIndex={-1} ref={resultRef}>Temporary password for {target.name}. It is shown only once: note it now.</p>
            <p>
              <output className="secret" aria-label="Temporary password">
                {result.temporary_password}
              </output>
            </p>
            {result.expires_at !== null && <p>Expires at {formatInstant(result.expires_at)}.</p>}
            <p>The user must change it at their next sign-in.</p>
            <p className="hint">Esc and clicks outside this window do not close it while the password is shown. Use Close when you have recorded the password.</p>
            <p>
              <button
                type="button"
                className="button-secondary"
                onClick={() => {
                  const value = result.temporary_password
                  navigator.clipboard
                    .writeText(value)
                    .then(() => setCopyNote('Copied.'))
                    .catch(() => setCopyNote('Could not copy. Select the password and copy it yourself.'))
                }}
              >
                Copy password
              </button>
            </p>
            {copyNote && <p role="status">{copyNote}</p>}
          </>
        )}
        <p>
          <button type="button" onClick={onCancel}>
            Close
          </button>
        </p>
      </div>
    )
  }

  const pending = target.security_state === 'PENDING_PASSWORD_SETUP'
  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <p>{target.name} ({ROLE_LABELS[target.role]})</p>
      {mechanisms.length > 1 ? (
        <fieldset>
          <legend>Credential</legend>
          {mechanisms.map((m) => (
            <p key={m}>
              <label>
                <input type="radio" name="mechanism" value={m} checked={mechanism === m} onChange={() => setMechanism(m)} /> {MECHANISM_LABELS[m]}
              </label>
            </p>
          ))}
        </fieldset>
      ) : (
        <p>{target.is_self ? 'On your own account only a setup link can be issued.' : 'A setup link will be emailed. You can issue setup links only.'}</p>
      )}
      {pending && mechanism === 'TEMPORARY_PASSWORD' && (
        <p className="hint">This account has not set up its password yet. A temporary password supersedes the pending setup link (OD-35, provisional).</p>
      )}
      <FormError message={form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <Actions submit="Issue" busy={form.disabled} inFlight={form.busy} onCancel={onCancel} />
    </form>
  )
}
