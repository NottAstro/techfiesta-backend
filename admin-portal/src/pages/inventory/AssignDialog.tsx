import { useState } from 'react'
import type { FormEvent } from 'react'
import { setItemVendors } from '../../api/redemption'
import type { InventoryItem, VendorRecord } from '../../api/redemption'
import { Dialog } from '../../components/Dialog'
import { FormError } from '../../components/FormError'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { useApiForm } from '../../hooks/useApiForm'

interface Props {
  item: InventoryItem | null
  stalls: VendorRecord[]
  onClose: () => void
  onDone: (text: string) => void
}

/** The Admin-only stall-assignment editor (MANAGE_VENDORS): the full set of stalls that offer the item. */
export function AssignDialog({ item, stalls, onClose, onDone }: Props) {
  const [busy, setBusy] = useState(false)
  return (
    <Dialog open={item !== null} title={item ? `Stalls for ${item.name}` : ''} onClose={() => { if (!busy) onClose() }} dismissOnBackdrop={!busy} dismissOnEscape={!busy}>
      {item && <AssignForm item={item} stalls={stalls} onClose={onClose} onDone={onDone} onBusy={setBusy} />}
    </Dialog>
  )
}

function AssignForm({ item, stalls, onClose, onDone, onBusy }: { item: InventoryItem; stalls: VendorRecord[]; onClose: () => void; onDone: Props['onDone']; onBusy: (b: boolean) => void }) {
  const form = useApiForm(['vendors', 'reason'])
  const [chosen, setChosen] = useState<Set<string>>(new Set(item.vendors.filter((v) => v.active).map((v) => v.ref)))
  const [reason, setReason] = useState('')

  function toggle(ref: string) {
    setChosen((current) => {
      const next = new Set(current)
      if (next.has(ref)) next.delete(ref)
      else next.add(ref)
      return next
    })
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    onBusy(true)
    const refs = stalls.map((s) => s.ref).filter((r) => chosen.has(r))
    const ok = await form.run(async () => {
      await setItemVendors(item.ref, refs, reason.trim() === '' ? undefined : reason.trim())
    })
    onBusy(false)
    if (ok) {
      onDone(`Stalls updated for ${item.name}.`)
      onClose()
    }
  }

  return (
    <form ref={form.formRef} onSubmit={submit} noValidate aria-label="Assign stalls">
      <fieldset aria-describedby={form.fieldErrors.vendors ? 'assign-error' : undefined}>
        <legend>Stalls that offer this item</legend>
        {stalls.length === 0 && <p>There are no stalls yet.</p>}
        {stalls.map((s) => (
          <label key={s.ref}>
            <input type="checkbox" checked={chosen.has(s.ref)} onChange={() => toggle(s.ref)} />
            {s.stall_name}
          </label>
        ))}
        {form.fieldErrors.vendors && (
          <p id="assign-error" role="alert" className="field-error">
            {form.fieldErrors.vendors}
          </p>
        )}
      </fieldset>
      <ReasonField id="assign-reason" label="Reason (optional)" value={reason} onChange={setReason} error={form.fieldErrors.reason} lead="Optional." />
      <FormError message={form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>
          Save stalls
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onClose}>
          Cancel
        </button>
      </p>
    </form>
  )
}
