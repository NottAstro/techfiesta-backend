import { useId, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Field } from '../Field'

/** [PROP] A light cap on the typed value. Payload rules (what an ID looks like, what a QR may carry) belong to
 *  Phase 4, and every caller must validate the value again on the server. */
export const MANUAL_MAX_LENGTH = 64

// C0 and C1 control characters and DEL.
const CONTROL_CHARACTERS = /[\u0000-\u001f\u007f-\u009f]/

/** [PROP] Trim, then refuse an empty value, one past the length cap, or any control character. Returns the value to
 *  hand on, or the message to show. */
export function validateManualValue(raw: string): { ok: true; value: string } | { ok: false; message: string } {
  const value = raw.trim()
  if (value === '') return { ok: false, message: 'Enter an ID.' }
  if (value.length > MANUAL_MAX_LENGTH) return { ok: false, message: `Use at most ${MANUAL_MAX_LENGTH} characters.` }
  if (CONTROL_CHARACTERS.test(value)) return { ok: false, message: 'Remove the characters that are not allowed.' }
  return { ok: true, value }
}

/** The main path (and the only one on Firefox and iOS): type a SAP ID or Unique User ID. Always shown. */
export function ManualEntry({ onValue, label = 'SAP ID or Unique User ID' }: { onValue: (value: string, source: 'manual') => void; label?: string }) {
  const id = useId()
  const inputRef = useRef<HTMLInputElement>(null)
  const [text, setText] = useState('')
  const [error, setError] = useState<string | undefined>()

  function onSubmit(event: FormEvent) {
    event.preventDefault()
    const result = validateManualValue(text)
    if (!result.ok) {
      setError(result.message)
      inputRef.current?.focus()
      return
    }
    setError(undefined)
    setText('')
    onValue(result.value, 'manual')
  }

  return (
    <form onSubmit={onSubmit} noValidate>
      <Field id={id} inputRef={inputRef} label={label} value={text} onChange={setText} error={error} autoComplete="off" />
      <button type="submit">Use this ID</button>
    </form>
  )
}
