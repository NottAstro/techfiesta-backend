import type { Ref } from 'react'

interface FieldProps {
  id: string
  label: string
  value: string
  onChange: (value: string) => void
  error?: string | undefined
  type?: string
  autoComplete?: string
  inputRef?: Ref<HTMLInputElement>
  hint?: string
  readOnly?: boolean
  /** Render a <textarea> (reasons). */
  multiline?: boolean
  inputMode?: 'numeric'
  disabled?: boolean
  /** Rows of a multiline field (default 3). */
  rows?: number
  maxLength?: number
}

/** A labelled input. An error sets aria-invalid and aria-describedby, as plan section 6 requires. */
export function Field({ id, label, value, onChange, error, type = 'text', autoComplete, inputRef, hint, readOnly, multiline, inputMode, disabled, rows = 3, maxLength }: FieldProps) {
  const errorId = `${id}-error`
  const hintId = `${id}-hint`
  const described = [error ? errorId : null, hint ? hintId : null].filter(Boolean).join(' ')
  const common = {
    id,
    name: id,
    value,
    readOnly,
    maxLength,
    'aria-invalid': error ? (true as const) : undefined,
    'aria-describedby': described || undefined,
  }
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {multiline ? (
        <textarea {...common} rows={rows} onChange={(e) => onChange(e.target.value)} />
      ) : (
        <input {...common} ref={inputRef} type={type} autoComplete={autoComplete} inputMode={inputMode} disabled={disabled} onChange={(e) => onChange(e.target.value)} />
      )}
      {hint && (
        <p id={hintId} className="hint">
          {hint}
        </p>
      )}
      {error && (
        <p id={errorId} className="field-error">
          {error}
        </p>
      )}
    </div>
  )
}

interface SelectFieldProps {
  id: string
  label: string
  value: string
  onChange: (value: string) => void
  options: ReadonlyArray<{ value: string; label: string }>
  error?: string | undefined
}

export function SelectField({ id, label, value, onChange, options, error }: SelectFieldProps) {
  const errorId = `${id}-error`
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select
        id={id}
        name={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? errorId : undefined}
      >
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
      {error && (
        <p id={errorId} className="field-error">
          {error}
        </p>
      )}
    </div>
  )
}
