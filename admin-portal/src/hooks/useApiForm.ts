import { useEffect, useRef, useState } from 'react'
import { ApiError } from '../api/errors'
import type { ErrorCode } from '../api/errors'
import { presentError } from '../api/messages'
import { useRetryAfter } from './useRetryAfter'

export type CodeMessages = Partial<Record<ErrorCode, string>>

/** Shared submit handling for forms: busy flag, field errors for the named inputs, one form-level message
 *  for everything else, the 429 countdown, and focus on the first invalid input. */
export function useApiForm(inputs: readonly string[]) {
  const [busy, setBusy] = useState(false)
  const busyRef = useRef(false) // a synchronous guard: state lags a second click in the same tick
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({})
  const [formError, setFormError] = useState<string | null>(null)
  const retry = useRetryAfter()
  const formRef = useRef<HTMLFormElement>(null)

  useEffect(() => {
    formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
  }, [fieldErrors])

  async function run(action: () => Promise<void>, codeMessages: CodeMessages = {}): Promise<boolean> {
    if (busyRef.current || retry.wait > 0) return false
    busyRef.current = true
    setBusy(true)
    setFieldErrors({})
    setFormError(null)
    retry.clear()
    try {
      await action()
      return true
    } catch (error) {
      if (!(error instanceof ApiError)) {
        setFormError('Something went wrong. Try again.')
        return false
      }
      const shown = presentError(error)
      if (shown.action === 'rate-limited') {
        retry.start(error.retryAfter)
        return false
      }
      const own: Record<string, string> = {}
      const other: string[] = []
      for (const [key, text] of Object.entries(error.errors)) {
        if (inputs.includes(key)) own[key] = text
        else other.push(text)
      }
      const override = codeMessages[error.code]
      setFieldErrors(own)
      if (override !== undefined) setFormError(override)
      else if (other.length > 0 || Object.keys(own).length === 0) setFormError(
          other.join(' ') ||
            (shown.action === 'no-access' || error.code === 'VALIDATION_FAILED' ? error.message : shown.message),
        )
      return false
    } finally {
      busyRef.current = false
      setBusy(false)
    }
  }

  return { busy, fieldErrors, formError, setFormError, retry, formRef, run, clearErrors: () => {
      setFieldErrors({})
      setFormError(null)
    }, disabled: busy || retry.wait > 0 }
}
