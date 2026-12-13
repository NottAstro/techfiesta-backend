import { useRef, useState } from 'react'
import { ApiError } from '../../api/errors'
import { presentError } from '../../api/messages'
import { acknowledge, applyMissed, DISPOSITIONS, newKey } from '../../api/reconciliation'
import type { CheckStatus, Disposition } from '../../api/reconciliation'
import { ReasonDialog } from '../../components/ReasonDialog'
import { SelectField } from '../../components/Field'

export const DISPOSITION_LABEL: Record<Disposition, string> = {
  RESOLVED_OUTSIDE: 'Resolved outside the system',
  REFUND_OUTSIDE_SYSTEM: 'Refunded outside the system',
  ACCEPTED_LOSS: 'Accepted as a loss',
  EXPLAINED: 'Explained',
}

/** A refusal's own words for a page-level action (the catalogue code is a generic VALIDATION_FAILED). */
export function refusalText(error: unknown): string {
  if (!(error instanceof ApiError)) return 'Something went wrong. Try again.'
  return error.code === 'VALIDATION_FAILED' && error.message !== '' ? error.message : presentError(error).message
}

export const STATUS_LABEL: Record<CheckStatus, string> = {
  PASS: 'Pass',
  FAIL: 'Fails',
  NOT_BUILT: 'Not built yet',
  STALE: 'Out of date',
}

export const STATUS_HELP: Record<CheckStatus, string> = {
  PASS: 'This check is satisfied.',
  FAIL: 'This check blocks the close.',
  NOT_BUILT: 'This part of the system is not built yet, so it cannot be proven. It blocks the close.',
  STALE: 'Something changed after the last run. Run reconciliation again.',
}

export function StatusChip({ status }: { status: CheckStatus }) {
  return <span className={`chip chip-${status.toLowerCase()}`}>{STATUS_LABEL[status]}</span>
}

/** One Idempotency-Key per dialog open: reused for a retry of the same reason, new for a new open. */
function useKeyPerOpen() {
  const key = useRef<{ for: string; value: string } | null>(null)
  return (signature: string) => {
    if (key.current === null || key.current.for !== signature) key.current = { for: signature, value: newKey() }
    return key.current.value
  }
}

/** The acknowledge dialog (B-7): a disposition and a reason, for one outstanding discrepancy. */
export function AcknowledgeDialog({ subjectKey, onClose, onDone }: { subjectKey: string | null; onClose: () => void; onDone: () => void }) {
  const [disposition, setDisposition] = useState<Disposition>('EXPLAINED')
  const keyFor = useKeyPerOpen()
  return (
    <ReasonDialog
      open={subjectKey !== null}
      title="Explain this discrepancy"
      submitLabel="Save explanation"
      extraFields={['subject_key', 'disposition']}
      onClose={onClose}
      onSubmit={async (reason) => {
        await acknowledge(subjectKey ?? '', disposition, reason, keyFor(`${subjectKey}|${disposition}|${reason}`))
        onDone()
      }}
    >
      <p>
        <code>{subjectKey}</code>
      </p>
      <p>The note cannot be edited. Do not enter personal or health data.</p>
      <SelectField
        id="ack-disposition"
        label="What happened"
        value={disposition}
        onChange={(v) => setDisposition(v as Disposition)}
        options={DISPOSITIONS.map((d) => ({ value: d, label: DISPOSITION_LABEL[d] }))}
      />
    </ReasonDialog>
  )
}

/** Apply a missed payment (FR-ANL-17): it runs the normal confirmation path, audited with the reason. */
export function ApplyDialog({ paymentRef, onClose, onDone }: { paymentRef: string | null; onClose: () => void; onDone: () => void }) {
  const keyFor = useKeyPerOpen()
  return (
    <ReasonDialog
      open={paymentRef !== null}
      title="Apply a missed payment"
      submitLabel="Apply payment"
      extraFields={['payment']}
      onClose={onClose}
      onSubmit={async (reason) => {
        await applyMissed(paymentRef ?? '', reason, keyFor(`${paymentRef}|${reason}`))
        onDone()
      }}
    >
      <p>
        Payment <code>{paymentRef}</code> was captured at the gateway but never confirmed here. Applying it runs the normal confirmation, once, and is recorded with your name and reason.
      </p>
    </ReasonDialog>
  )
}
