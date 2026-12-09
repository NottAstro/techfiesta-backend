import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { ApiError } from '../../api/errors'
import { completeReset, requestReset, verifyReset } from '../../api/passwords'
import { Field } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { RetryAfter } from '../../components/RetryAfter'
import { useApiForm } from '../../hooks/useApiForm'

type Step = 'request' | 'verify' | 'complete'

/** The same text for every identifier: it must not imply that the account exists (FR-TEAM-15). */
export const REQUEST_ANSWER = 'If an account matches, a code has been sent to its registered email address.'

interface ResetFlowProps {
  initialId?: string
  /** The id cannot be edited (a signed-in forced reset must target the signed-in account). */
  lockId?: boolean
  /** Called after the password is changed. The reset token has been dropped by then. */
  onDone: () => void | Promise<void>
}

/** Request, verify, complete. The reset token is held in component state only. */
export function ResetFlow({ initialId = '', lockId = false, onDone }: ResetFlowProps) {
  const [step, setStep] = useState<Step>('request')
  const [id, setId] = useState(initialId)
  const [otp, setOtp] = useState('')
  const [resetToken, setResetToken] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [announcement, setAnnouncement] = useState('')
  const form = useApiForm(['id', 'otp', 'new_password', 'new_password_confirm'])
  const idRef = useRef<HTMLInputElement>(null)
  const otpRef = useRef<HTMLInputElement>(null)
  const passwordRef = useRef<HTMLInputElement>(null)
  const firstRender = useRef(true)

  // Move focus to the new step's first field (not on the first render, where the page heading has it).
  useEffect(() => {
    if (firstRender.current) {
      firstRender.current = false
      return
    }
    const target = step === 'request' ? idRef : step === 'verify' ? otpRef : passwordRef
    target.current?.focus()
  }, [step])

  function startOver() {
    setResetToken('')
    setOtp('')
    setPassword('')
    setConfirm('')
    setAnnouncement('')
    setStep('request')
  }

  async function onRequest(event: FormEvent) {
    event.preventDefault()
    if (await form.run(async () => void (await requestReset(id.trim())))) {
      setAnnouncement(REQUEST_ANSWER)
      setStep('verify')
    }
  }

  async function onVerify(event: FormEvent) {
    event.preventDefault()
    const ok = await form.run(async () => {
      const { reset_token } = await verifyReset(id.trim(), otp.trim())
      setResetToken(reset_token)
    })
    if (ok) {
      setOtp('')
      setAnnouncement('')
      setStep('complete')
    }
  }

  async function onComplete(event: FormEvent) {
    event.preventDefault()
    const ok = await form.run(
      async () => {
        try {
          await completeReset(resetToken, password, confirm)
        } catch (error) {
          const tokenGone =
            error instanceof ApiError && (error.code === 'RESET_TOKEN_INVALID' || error.code === 'RESET_TOKEN_EXPIRED')
          if (tokenGone) {
            setResetToken('')
            setStep('request')
            setPassword('')
            setConfirm('')
            setAnnouncement('')
          }
          throw error
        }
      },
      {
        RESET_TOKEN_INVALID: 'This reset link is not valid. Start again.',
        RESET_TOKEN_EXPIRED: 'This reset link has expired. Start again.',
      },
    )
    if (ok) {
      setResetToken('')
      setPassword('')
      setConfirm('')
      await onDone()
    }
  }

  const tail = (
    <>
      <FormError message={form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
    </>
  )

  return (
    <div>
      {/* Always mounted, so a screen reader announces the answer when it appears. */}
      <div role="status">{announcement}</div>
      {step === 'request' && (
        <form ref={form.formRef} onSubmit={onRequest} noValidate>
          <Field
            id="id"
            label="ID or email"
            value={id}
            onChange={setId}
            autoComplete="username"
            readOnly={lockId}
            inputRef={idRef}
            error={form.fieldErrors.id}
          />
          {tail}
          <button type="submit" disabled={form.disabled}>
            Send code
          </button>
        </form>
      )}
      {step === 'verify' && (
        <form ref={form.formRef} onSubmit={onVerify} noValidate>
          <Field
            id="otp"
            label="Code"
            value={otp}
            onChange={setOtp}
            autoComplete="one-time-code"
            inputRef={otpRef}
            error={form.fieldErrors.otp}
          />
          {tail}
          <button type="submit" disabled={form.disabled}>
            Verify code
          </button>{' '}
          <button type="button" onClick={startOver}>
            Start again
          </button>
        </form>
      )}
      {step === 'complete' && (
        <form ref={form.formRef} onSubmit={onComplete} noValidate>
          <Field
            id="new_password"
            label="New password"
            type="password"
            autoComplete="new-password"
            value={password}
            onChange={setPassword}
            inputRef={passwordRef}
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
          {tail}
          <button type="submit" disabled={form.disabled}>
            Set new password
          </button>
        </form>
      )}
    </div>
  )
}
