import { useState } from 'react'
import type { FormEvent } from 'react'
import { createItem, updateItem, DESCRIPTION_MAX, NAME_MAX, PRICE_MAX, THRESHOLD_MAX } from '../../api/redemption'
import type { Category, InventoryItem, ItemPatchBody, StockScope } from '../../api/redemption'
import { Dialog } from '../../components/Dialog'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { RetryAfter } from '../../components/RetryAfter'
import { useApiForm } from '../../hooks/useApiForm'
import { StaleNotice } from '../coins/coinShared'
import { ADMIN_ONLY_REASON, CATEGORIES, parseBounded } from './shared'

interface Props {
  mode: { kind: 'create' } | { kind: 'edit'; item: InventoryItem } | null
  /** An Admin (MANAGE_VENDORS) may set the scope and the threshold; a Coin Manager sees them disabled. */
  canScope: boolean
  onClose: () => void
  onSaved: (item: InventoryItem, created: boolean) => void
  onStale: () => void
}

export function ItemFormDialog({ mode, canScope, onClose, onSaved, onStale }: Props) {
  const [busy, setBusy] = useState(false)
  return (
    <Dialog
      open={mode !== null}
      title={mode?.kind === 'edit' ? `Edit ${mode.item.name}` : 'New item'}
      onClose={() => { if (!busy) onClose() }}
      dismissOnBackdrop={!busy}
      dismissOnEscape={!busy}
    >
      {mode && <ItemForm mode={mode} canScope={canScope} onClose={onClose} onSaved={onSaved} onStale={onStale} onBusy={setBusy} />}
    </Dialog>
  )
}

function ItemForm({ mode, canScope, onClose, onSaved, onStale, onBusy }: { mode: NonNullable<Props['mode']>; canScope: boolean; onClose: () => void; onSaved: Props['onSaved']; onStale: () => void; onBusy: (b: boolean) => void }) {
  const form = useApiForm(['name', 'description', 'category', 'price_coins', 'stock_scope', 'low_stock_threshold', 'version'])
  const base = mode.kind === 'edit' ? mode.item : null
  const [name, setName] = useState(base?.name ?? '')
  const [description, setDescription] = useState(base?.description ?? '')
  const [category, setCategory] = useState<Category>(base?.category ?? 'MERCHANDISE')
  const [price, setPrice] = useState(base ? String(base.price_coins) : '')
  const [scope, setScope] = useState<StockScope>(base?.stock_scope ?? 'PLATFORM')
  const [threshold, setThreshold] = useState(base ? String(base.low_stock_threshold) : '0')
  const [errors, setErrors] = useState<Record<string, string>>({})
  const stale = form.fieldErrors.version !== undefined

  async function submit(event: FormEvent) {
    event.preventDefault()
    const next: Record<string, string> = {}
    const n = name.trim()
    if (n === '' || n.length > NAME_MAX) next.name = `Enter a name of 1 to ${NAME_MAX} characters.`
    if (description.length > DESCRIPTION_MAX) next.description = `At most ${DESCRIPTION_MAX} characters.`
    const p = parseBounded(price, 1, PRICE_MAX)
    if (p === null) next.price_coins = `Enter a whole number of coins from 1 to ${PRICE_MAX.toLocaleString('en-US')}.`
    const t = parseBounded(threshold, 0, THRESHOLD_MAX)
    if (canScope && t === null) next.low_stock_threshold = `Enter a whole number from 0 to ${THRESHOLD_MAX.toLocaleString('en-US')}.`
    setErrors(next)
    if (Object.keys(next).length > 0) {
      form.clearErrors()
      window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
      return
    }
    let saved: InventoryItem | undefined
    let patch: ItemPatchBody | undefined
    if (mode.kind === 'edit') {
      const v = mode.item
      const changes: Omit<ItemPatchBody, 'version'> = {}
      if (n !== v.name) changes.name = n
      if (description !== v.description) changes.description = description
      if (category !== v.category) changes.category = category
      if (p !== v.price_coins) changes.price_coins = p as number
      if (canScope && scope !== v.stock_scope) changes.stock_scope = scope
      if (canScope && t !== v.low_stock_threshold) changes.low_stock_threshold = t as number
      if (Object.keys(changes).length === 0) {
        form.clearErrors()
        form.setFormError('Nothing has changed.')
        return
      }
      patch = { ...changes, version: v.version }
    }
    onBusy(true)
    const ok = await form.run(async () => {
      if (mode.kind === 'create') {
        saved = (await createItem({ name: n, description, category, price_coins: p as number, ...(canScope ? { stock_scope: scope, low_stock_threshold: t as number } : {}) })).item
      } else {
        saved = (await updateItem(mode.item.ref, patch as ItemPatchBody)).item
      }
    })
    onBusy(false)
    if (ok && saved) {
      onSaved(saved, mode.kind === 'create')
      onClose()
    }
  }

  const err = (k: string) => errors[k] ?? form.fieldErrors[k]
  return (
    <form ref={form.formRef} onSubmit={submit} noValidate aria-label={mode.kind === 'edit' ? 'Edit item' : 'New item'}>
      <Field id="item-name" label="Name" value={name} onChange={setName} error={err('name')} autoComplete="off" />
      <Field id="item-description" label="Description" multiline value={description} onChange={setDescription} error={err('description')} />
      <SelectField id="item-category" label="Category" value={category} onChange={(v) => setCategory(v as Category)} options={CATEGORIES.map((c) => ({ value: c.value, label: c.label }))} error={err('category')} />
      <Field id="item-price" label="Price (coins)" value={price} onChange={setPrice} inputMode="numeric" error={err('price_coins')} hint="A whole number of coins, at least 1." autoComplete="off" />
      <fieldset>
        <legend>Stock</legend>
        {!canScope && <p id="item-admin-only" className="hint">{ADMIN_ONLY_REASON}</p>}
        <div className="field">
          <label htmlFor="item-scope">Stock scope</label>
          <select
            id="item-scope"
            value={scope}
            disabled={!canScope}
            aria-describedby={[!canScope ? 'item-admin-only' : null, err('stock_scope') ? 'item-scope-error' : null].filter(Boolean).join(' ') || undefined}
            aria-invalid={err('stock_scope') ? true : undefined}
            onChange={(e) => setScope(e.target.value as StockScope)}
          >
            <option value="PLATFORM">Shared by all stalls</option>
            <option value="PER_VENDOR">Separate stock per stall</option>
          </select>
          {canScope && <p className="hint">The scope can change only before the item is first stocked.</p>}
          {err('stock_scope') && <p id="item-scope-error" className="field-error">{err('stock_scope')}</p>}
        </div>
        <Field id="item-threshold" label="Low-stock threshold" value={threshold} onChange={setThreshold} inputMode="numeric" disabled={!canScope} error={err('low_stock_threshold')} hint="Used for the low-stock warning." autoComplete="off" />
      </fieldset>
      {stale && (
        <>
          <StaleNotice text="Another change to this item was saved first. Nothing of yours was saved. Reload the list to see the current values, then edit again." />
          <p>
            <button type="button" onClick={onStale}>
              Reload the list
            </button>
          </p>
        </>
      )}
      <FormError message={stale ? null : form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>
          {mode.kind === 'edit' ? 'Save' : 'Create item'}
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onClose}>
          Cancel
        </button>
      </p>
    </form>
  )
}
