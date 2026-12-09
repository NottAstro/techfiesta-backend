import { Field } from './Field'

/** SD-93: guidance only, no automated filtering. Shown under every free-text reason field. */
export const REASON_GUIDANCE =
  'Describe the action and its grounds, briefly and factually. Never include passwords, codes or other credentials, and no personal details beyond what is needed — refer to people by their ID.'

interface ReasonFieldProps {
  id: string
  label?: string
  value: string
  onChange: (value: string) => void
  error?: string | undefined
  /** A short lead-in before the guidance, for example "Required." */
  lead?: string
}

/** The shared reason textarea: the guidance is its aria-describedby hint, so screen readers announce it. */
export function ReasonField({ id, label = 'Reason', value, onChange, error, lead }: ReasonFieldProps) {
  return <Field id={id} label={label} multiline value={value} onChange={onChange} error={error} hint={lead ? `${lead} ${REASON_GUIDANCE}` : REASON_GUIDANCE} />
}
