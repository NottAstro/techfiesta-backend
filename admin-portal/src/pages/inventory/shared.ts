import type { AdjustmentKind, Category, InventoryItem } from '../../api/redemption'

export const CATEGORIES: ReadonlyArray<{ value: Category; label: string }> = [
  { value: 'MERCHANDISE', label: 'Merchandise' },
  { value: 'SWAG', label: 'Swag' },
  { value: 'FOOD_COUPON', label: 'Food coupon' },
  { value: 'OTHER', label: 'Other' },
]
export const categoryLabel = (c: string) => CATEGORIES.find((x) => x.value === c)?.label ?? c

export const KIND_LABELS: Record<AdjustmentKind, string> = { RESTOCK: 'Restock', WRITE_OFF: 'Write off', CORRECTION: 'Correction' }

/** Why a Coin Manager cannot edit the stock scope and the low-stock threshold (plan 4.12 section 8.1, 9). */
export const ADMIN_ONLY_REASON = 'Only an Admin can change the stock scope and the low-stock threshold.'

/** A whole number within [min, max], written in digits only; else null. */
export function parseBounded(text: string, min: number, max: number): number | null {
  const t = text.trim()
  if (!/^[0-9]{1,9}$/.test(t)) return null
  const n = Number(t)
  return n >= min && n <= max ? n : null
}

/** Free units that a write-off or a downward correction can remove, for the chosen stall (PER_VENDOR) or the shared
 *  pool (PLATFORM). Null when the stall's counters are not in the item. */
export function freeUnits(item: InventoryItem, vendorRef: string): number | null {
  if (item.stock_scope === 'PLATFORM') return item.stock_remaining
  const v = item.vendors.find((x) => x.ref === vendorRef)
  return v?.counters?.stock_remaining ?? null
}
