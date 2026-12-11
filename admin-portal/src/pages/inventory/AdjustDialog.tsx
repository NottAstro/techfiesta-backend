import { useState } from 'react'
import type { FormEvent } from 'react'
import { adjustStock, QUANTITY_MAX } from '../../api/redemption'
import type { AdjustmentBody, AdjustmentKind, InventoryItem } from '../../api/redemption'
import { Dialog } from '../../components/Dialog'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { useApiForm } from '../../hooks/useApiForm'
import { useIdempotencyKey } from '../coins/coinShared'
import { KIND_LABELS, freeUnits, parseBounded } from './shared'

interface Props {
  item: InventoryItem | null
  onClose: () => void
  onDone: (text: string) => void
}

export function AdjustDialog({ item, onClose, onDone }: Props) {
  const [busy, setBusy] = useState(false)
  return (
    <Dialog open={item !== null} title={item ? `Adjust stock: ${item.name}` : ''} onClose={() => { if (!busy) onClose() }} dismissOnBackdrop={!busy} dismissOnEscape={!busy}>
      {item && <AdjustForm item={item} onClose={onClose} onDone={onDone} onBusy={setBusy} />}
    </Dialog>
  )
}

/** One Idempotency-Key per form: a retry of the same body reuses it, a changed body gets a new one. The form mounts
 *  only while the dialog is open, so every opening is a new form. */
function AdjustForm({ item, onClose, onDone, onBusy }: { item: InventoryItem; onClose: () => void; onDone: Props['onDone']; onBusy: (b: boolean) => void }) {
  const form = useApiForm(['kind', 'quantity', 'direction', 'vendor', 'reason'])
  const key = useIdempotencyKey()
  const perVendor = item.stock_scope === 'PER_VENDOR'
  const stalls = item.vendors.filter((v) => v.active)
  const [kind, setKind] = useState<AdjustmentKind>('RESTOCK')
  const [quantity, setQuantity] = useState('')
  const [direction, setDirection] = useState<'UP' | 'DOWN'>('UP')
  const [vendor, setVendor] = useState('')
  const [reason, setReason] = useState('')
  const [errors, setErrors] = useState<Record<string, string>>({})

  const removes = kind === 'WRITE_OFF' || (kind === 'CORRECTION' && direction === 'DOWN')
  const n = parseBounded(quantity, 1, QUANTITY_MAX)
  const free = freeUnits(item, vendor)
  // The server decides; this is only the plain-language hint, shown while the request is typed.
  const tooMany = removes && n !== null && free !== null && n > free

  async function submit(event: FormEvent) {
    event.preventDefault()
    const next: Record<string, string> = {}
    if (n === null) next.quantity = `Enter a whole number from 1 to ${QUANTITY_MAX.toLocaleString('en-US')}.`
    if (perVendor && vendor === '') next.vendor = 'Choose the stall.'
    if (reason.trim() === '') next.reason = 'A reason is required.'
    setErrors(next)
    if (Object.keys(next).length > 0) {
      form.clearErrors()
      window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
      return
    }
    const body: AdjustmentBody = { kind, quantity: n as number, reason: reason.trim() }
    if (kind === 'CORRECTION') body.direction = direction
    if (perVendor) body.vendor = vendor
    let text = ''
    onBusy(true)
    const ok = await form.run(async () => {
      const result = await adjustStock(item.ref, body, key.keyFor(body))
      text = `${KIND_LABELS[kind]} recorded${result.movement?.ref ? `: ${result.movement.ref}` : ''}.${result.replayed ? ' This was already submitted; nothing was repeated.' : ''}`
    })
    onBusy(false)
    if (ok) {
      onDone(text)
      onClose()
    }
  }

  const err = (k: string) => errors[k] ?? form.fieldErrors[k]
  const quantityHint = tooMany
    ? `${free} free units: only free units can be removed. Units reserved for waiting collections stay.`
    : removes && free !== null
      ? `${free} free units can be removed.`
      : 'A whole number of units.'
  return (
    <form ref={form.formRef} onSubmit={submit} noValidate aria-label="Stock adjustment">
      <SelectField id="adjust-kind" label="Kind" value={kind} onChange={(v) => setKind(v as AdjustmentKind)} options={(Object.keys(KIND_LABELS) as AdjustmentKind[]).map((k) => ({ value: k, label: KIND_LABELS[k] }))} error={err('kind')} />
      {kind === 'CORRECTION' && (
        <SelectField id="adjust-direction" label="Direction" value={direction} onChange={(v) => setDirection(v as 'UP' | 'DOWN')} options={[{ value: 'UP', label: 'Up (add units)' }, { value: 'DOWN', label: 'Down (remove units)' }]} error={err('direction')} />
      )}
      {perVendor && (
        <SelectField id="adjust-vendor" label="Stall" value={vendor} onChange={setVendor} options={[{ value: '', label: 'Choose a stall' }, ...stalls.map((v) => ({ value: v.ref, label: v.stall_name }))]} error={err('vendor')} />
      )}
      <Field id="adjust-quantity" label="Quantity" value={quantity} onChange={setQuantity} inputMode="numeric" error={err('quantity')} hint={quantityHint} autoComplete="off" />
      <ReasonField id="adjust-reason" value={reason} onChange={setReason} error={err('reason')} lead="Required." />
      <FormError message={form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>
          Record adjustment
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onClose}>
          Cancel
        </button>
      </p>
    </form>
  )
}
