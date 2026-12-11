import { useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { WELFARE_PURPOSES } from '../../api/accommodation'
import type { WelfareAccess, WelfarePurpose } from '../../api/accommodation'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'

// ED-33: welfare information is read only for a stated purpose, and every read is logged. This form asks for the
// purpose (required) and a note (optional, at most 300 characters), and says the view is logged.

/** Server limit on a welfare note (M-4): 400 `errors.note` above it. */
export const NOTE_MAX = 120
export const NOTE_HINT = 'Do not enter health details in this note.'

/** The note field every welfare form uses: a 120-character limit, a live counter and the no-health-details hint. */
export function NoteField({ id, value, onChange, error }: { id: string; value: string; onChange: (v: string) => void; error?: string | undefined }) {
  return (
    <>
      <Field id={id} label="Note (optional)" multiline rows={2} maxLength={NOTE_MAX} value={value} onChange={onChange} error={error} hint={`${NOTE_HINT} Why you need it, in a few words.`} />
      <p className="hint" id={`${id}-count`}>
        {value.length} of {NOTE_MAX} characters
      </p>
    </>
  )
}

export const LOGGED_NOTICE = 'Showing this information is recorded in the audit log: who looked, which record, the purpose and your note.'

interface Props {
  idPrefix: string
  submitLabel: string
  busy?: boolean
  /** A server message (field errors keyed `purpose` and `note` are passed in `errors`). */
  error?: string | null
  errors?: Record<string, string>
  onSubmit: (access: WelfareAccess) => void
  onCancel?: () => void
  /** Extra fields shown above the purpose (a Unique User ID, for the lookup). */
  children?: ReactNode
  /** Run before the purpose is checked; return false to stop (the page's own required fields). */
  validateExtra?: () => boolean
}

export function WelfareAccessForm({ idPrefix, submitLabel, busy = false, error = null, errors = {}, onSubmit, onCancel, children, validateExtra }: Props) {
  const [purpose, setPurpose] = useState<WelfarePurpose | ''>('')
  const [note, setNote] = useState('')
  const [local, setLocal] = useState<Record<string, string>>({})

  function submit(event: FormEvent) {
    event.preventDefault()
    const found: Record<string, string> = {}
    if (purpose === '') found.purpose = 'Choose why you are looking at this information.'
    if (note.length > NOTE_MAX) found.note = `Use at most ${NOTE_MAX} characters.`
    setLocal(found)
    const extraOk = validateExtra ? validateExtra() : true
    if (Object.keys(found).length > 0 || !extraOk || purpose === '') return
    onSubmit({ purpose, note: note.trim() })
  }

  return (
    <form onSubmit={submit} noValidate>
      {children}
      <SelectField
        id={`${idPrefix}-purpose`}
        label="Purpose"
        value={purpose}
        onChange={(v) => setPurpose(v as WelfarePurpose | '')}
        error={local.purpose ?? errors.purpose}
        options={[{ value: '', label: 'Choose a purpose' }, ...WELFARE_PURPOSES]}
      />
      <NoteField id={`${idPrefix}-note`} value={note} onChange={setNote} error={local.note ?? errors.note} />
      <p>{LOGGED_NOTICE}</p>
      <FormError message={error} />
      <p>
        <button type="submit" disabled={busy}>
          {submitLabel}
        </button>
        {onCancel && (
          <>
            {' '}
            <button type="button" className="button-secondary" disabled={busy} onClick={onCancel}>
              Cancel
            </button>
          </>
        )}
      </p>
    </form>
  )
}
