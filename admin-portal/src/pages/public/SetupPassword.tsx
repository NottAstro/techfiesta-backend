import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router'
import { ApiError } from '../../api/errors'
import { setupPassword } from '../../api/passwords'
import { useAuth } from '../../auth/AuthProvider'
import { Field } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { PageHeading } from '../../components/PageHeading'
import { RetryAfter } from '../../components/RetryAfter'
import { useApiForm } from '../../hooks/useApiForm'
import { SignedInNotice } from './SignedInNotice'

const INPUTS = ['new_password', 'new_password_confirm'] as const

/** The token arrives as a prop: App captured it and scrubbed it from the URL before this rendered (A-1). */
export function SetupPassword({ token, clearToken }: { token: string; clearToken: () => void }) {
  const { account } = useAuth()
  const form = useApiForm(INPUTS)
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [deadLink, setDeadLink] = useState<string | null>(null)
  const [done, setDone] = useState(false)

  if (account !== null) return <SignedInNotice />

  if (done) {
    return (
      <main>
        <PageHeading>Password set</PageHeading>
        <p>Your password is set. Sign in with your new password.</p>
        <p>
          <Link to="/login">Go to sign in</Link>
        </p>
      </main>
    )
  }

  if (token === '' || deadLink !== null) {
    return (
      <main>
        <PageHeading>Set your password</PageHeading>
        <p role="alert" className="form-error">
          {deadLink ?? 'This setup link is not valid. Ask an Admin for a new one.'}
        </p>
        <p>
          <Link to="/login">Go to sign in</Link>
        </p>
      </main>
    )
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    const ok = await form.run(async () => {
      try {
        await setupPassword(token, password, confirm)
      } catch (error) {
        if (error instanceof ApiError && error.code === 'SETUP_TOKEN_INVALID') {
          clearToken()
          setDeadLink('This setup link is not valid. Ask an Admin for a new one.')
        } else if (error instanceof ApiError && error.code === 'SETUP_TOKEN_EXPIRED') {
          clearToken()
          setDeadLink('This setup link has expired. Ask an Admin for a new one.')
        }
        throw error
      }
    })
    if (ok) {
      clearToken()
      setPassword('')
      setConfirm('')
      setDone(true)
    }
  }

  return (
    <main>
      <PageHeading>Set your password</PageHeading>
      <form ref={form.formRef} onSubmit={onSubmit} noValidate>
        <Field
          id="new_password"
          label="New password"
          type="password"
          autoComplete="new-password"
          value={password}
          onChange={setPassword}
          error={form.fieldErrors.new_password}
        />
        <Field
          id="new_password_confirm"
          label="Confirm new password"
          type="password"
          autoComplete="new-password"
          value={confirm}
          onChange={setConfirm}
          error={form.fieldErrors.new_password_confirm}
        />
        <FormError message={form.formError} />
        <RetryAfter message={form.retry.message} wait={form.retry.wait} />
        <button type="submit" disabled={form.disabled}>
          Set password
        </button>
      </form>
    </main>
  )
}
