import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { changePassword } from '../../api/passwords'
import { useAuth } from '../../auth/AuthProvider'
import { Field } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { PageHeading } from '../../components/PageHeading'
import { RetryAfter } from '../../components/RetryAfter'
import { SignOutButton } from '../../components/SignOutButton'
import { useApiForm } from '../../hooks/useApiForm'

export const PASSWORD_CHANGED_NOTICE = 'Password changed. Sign in with your new password.'

/** MUST_CHANGE_PASSWORD (FR-RBAC-14i). On success every session ends (TB-45), so the user signs in again. */
export function ChangePassword() {
  const { endSession } = useAuth()
  const form = useApiForm(['current', 'next'])
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirm, setConfirm] = useState('')
  const [mismatch, setMismatch] = useState<string | undefined>()
  const confirmRef = useRef<HTMLInputElement>(null)

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    // The backend has no confirmation field; this is a UI-only guard against a typo locking the user out.
    if (next !== confirm) {
      form.clearErrors()
      setMismatch('The two new passwords do not match.')
      confirmRef.current?.focus()
      return
    }
    setMismatch(undefined)
    const ok = await form.run(async () => void (await changePassword(current, next)))
    setCurrent('')
    if (ok) {
      setNext('')
      setConfirm('')
      endSession(PASSWORD_CHANGED_NOTICE)
    }
  }

  return (
    <main>
      <PageHeading>Change your password</PageHeading>
      <p>You must choose a new password before you continue.</p>
      <form ref={form.formRef} onSubmit={onSubmit} noValidate>
        <Field
          id="current"
          label="Current password"
          type="password"
          autoComplete="current-password"
          value={current}
          onChange={setCurrent}
          error={form.fieldErrors.current}
        />
        <Field
          id="next"
          label="New password"
          type="password"
          autoComplete="new-password"
          value={next}
          onChange={setNext}
          error={form.fieldErrors.next}
        />
        <Field
          id="confirm"
          label="Confirm new password"
          type="password"
          autoComplete="new-password"
          value={confirm}
          onChange={setConfirm}
          inputRef={confirmRef}
          error={mismatch}
        />
        <FormError message={form.formError} />
        <RetryAfter message={form.retry.message} wait={form.retry.wait} />
        <button type="submit" disabled={form.disabled}>
          Change password
        </button>
      </form>
      <SignOutButton />
    </main>
  )
}
