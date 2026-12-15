import { api, API_BASE, download } from './client'
import { buildQuery } from './query'
import type { Page } from './types'

// Slice 4.12a contract: docs/phase-4/4.12-REDEMPTION-CP0-PLAN.md sections 8 and 11. Vendor and staff routes only:
// the participant routes (scan, start, cancel) belong to Team A's website. The stall QR is shown with a plain
// <img src={STALL_QR_URL}>: the backend draws it (SD-120), so the portal has no QR library and injects no SVG markup.
// No type here has a balance, e-mail, phone, SAP ID or Unique User ID (FR-RDM-17).

// ---- Shared bounds (plan section 11; client-side hints only, the server enforces) -------------------------------
export const CODE_PATTERN = /^[0-9A-HJKMNP-TV-Z]{6}$/
export const KEY_PATTERN = /^[A-Za-z0-9_-]{8,64}$/
export const REF_PATTERN = /^(RD|IT|VN|MV|SO)-[0-9A-HJKMNP-TV-Z]{8}$/
export const NAME_MAX = 120
export const DESCRIPTION_MAX = 2000
export const LOCATION_MAX = 200
export const QUANTITY_MAX = 100_000
export const PRICE_MAX = 1_000_000
export const THRESHOLD_MAX = 100_000

/** A ref goes into a path only after this pattern check. */
export function safeRef(ref: string, prefix: 'RD' | 'IT' | 'VN' | 'SO'): string {
  if (!REF_PATTERN.test(ref) || !ref.startsWith(`${prefix}-`)) throw new Error('Invalid reference')
  return ref
}

// ---- Vendor (stall) routes: OPERATE_STALL ----------------------------------------------------------------------
export type StallState = 'ACTIVE' | 'SUSPENDED'

export interface StallView {
  ref: string
  stall_name: string
  location: string
  operating_hours: string
  state: StallState
  qr_rotated_at: string | null
}

export interface ItemRef {
  ref: string
  name: string
  category: string
}

/** A row of the holds list and the lookup answer: the participant's name and the item only (FR-RDM-17). */
export interface HoldRow {
  redemption: string
  participant_name: string
  item: ItemRef
  price_coins: number
  created_at: string
  expires_at: string
}
export type LookupView = { ok: true } & HoldRow

export interface ConfirmedRedemption {
  ref?: string
  state: 'CONFIRMED'
  confirmed_at: string
  method: 'CODE' | 'SELECTION'
  [extra: string]: unknown
}

export interface StallStockRow {
  item: ItemRef
  scope: 'PLATFORM' | 'PER_VENDOR'
  stock_remaining: number
  reserved: number
  low_stock: boolean
  out_of_stock: boolean
}

/** The stall's own QR image (image/svg+xml, no-store), same-origin with the session cookie. */
export const STALL_QR_URL = `${API_BASE}/vendor/stall/qr.svg`
export const getStall = () => api.get<{ ok: true; stall: StallView }>('/vendor/stall')
export const listHolds = () => api.get<{ ok: true; results: HoldRow[]; count?: number }>('/vendor/holds')
export const lookupCode = (code: string) => api.post<LookupView>('/vendor/redemptions/lookup', { code })
export const getStallInventory = () => api.get<{ ok: true; results: StallStockRow[] }>('/vendor/inventory')

export interface ConfirmBody {
  redemption: string
  /** Present only when the vendor typed the code; absent on a selection from the holds list (RD-10). */
  code?: string
}

/** `idempotencyKey` is required (FR-API-6): one per card, reused for a retry of the same body, new after an edit. */
export const confirmHandover = (body: ConfirmBody, idempotencyKey: string) =>
  api.post<{ ok: true; redemption: ConfirmedRedemption; replayed: boolean }>('/vendor/redemptions/confirm', body, {
    'Idempotency-Key': idempotencyKey,
  })

// ---- Admin and Coin Manager: stalls ----------------------------------------------------------------------------
export interface VendorRecord {
  ref: string
  stall_name: string
  location: string
  operating_hours: string
  state: StallState
  account: { id: number; full_name: string; state: string }
  item_count: number
  qr_rotated_at: string | null
  version: number
}

export interface VendorCreateBody {
  account_id: number
  stall_name: string
  location: string
  operating_hours: string
}
export interface VendorPatchBody {
  stall_name?: string
  location?: string
  operating_hours?: string
  version: number
}

/** The stall object may be keyed `vendor` or `stall` in a write answer; one place reads both. */
interface VendorAnswer {
  ok: true
  vendor?: VendorRecord
  stall?: VendorRecord
}
export const vendorOf = (answer: VendorAnswer): VendorRecord => {
  const v = answer.vendor ?? answer.stall
  if (v === undefined) throw new Error('The answer carried no stall')
  return v
}

export const listVendors = (page: number, pageSize: number) =>
  api.get<Page<VendorRecord>>(`/admin/vendors${buildQuery([['page', page], ['page_size', pageSize]])}`)
export const createVendor = (body: VendorCreateBody) => api.post<VendorAnswer>('/admin/vendors', body)
export const updateVendor = (ref: string, body: VendorPatchBody) => api.patch<VendorAnswer>(`/admin/vendors/${safeRef(ref, 'VN')}`, body)
export const setVendorState = (ref: string, state: StallState, reason: string) =>
  api.post<VendorAnswer>(`/admin/vendors/${safeRef(ref, 'VN')}/state`, { state, reason })
export const rotateVendorQr = (ref: string, reason: string) =>
  api.post<VendorAnswer>(`/admin/vendors/${safeRef(ref, 'VN')}/qr/rotate`, { reason })

// ---- Admin and Coin Manager: inventory -------------------------------------------------------------------------
export type Category = 'MERCHANDISE' | 'SWAG' | 'FOOD_COUPON' | 'OTHER'
export type StockScope = 'PLATFORM' | 'PER_VENDOR'

export interface ItemVendor {
  ref: string
  stall_name: string
  active: boolean
  counters?: { stock_total: number; stock_remaining: number; reserved: number; dispensed: number }
}

export interface InventoryItem {
  ref: string
  name: string
  description: string
  category: Category
  price_coins: number
  stock_scope: StockScope
  low_stock_threshold: number
  stock_total: number
  stock_remaining: number
  reserved: number
  dispensed: number
  vendors: ItemVendor[]
  archived: boolean
  version: number
}

export interface ItemCreateBody {
  name: string
  description: string
  category: Category
  price_coins: number
  /** Admin only (MANAGE_VENDORS): a Coin Manager must not send these two; the server answers 403 per field. */
  stock_scope?: StockScope
  low_stock_threshold?: number
}
export interface ItemPatchBody {
  name?: string
  description?: string
  category?: Category
  price_coins?: number
  stock_scope?: StockScope
  low_stock_threshold?: number
  archived?: boolean
  /** Required when `archived` changes (archive and restore). */
  reason?: string
  version: number
}

export interface ItemAnswer {
  ok: true
  item: InventoryItem
}

export const listItems = (page: number, pageSize: number) =>
  api.get<Page<InventoryItem>>(`/admin/inventory/items${buildQuery([['page', page], ['page_size', pageSize]])}`)
export const createItem = (body: ItemCreateBody) => api.post<ItemAnswer>('/admin/inventory/items', body)
export const updateItem = (ref: string, body: ItemPatchBody) => api.patch<ItemAnswer>(`/admin/inventory/items/${safeRef(ref, 'IT')}`, body)
export const setItemVendors = (ref: string, vendors: string[], reason?: string) =>
  api.put<ItemAnswer>(`/admin/inventory/items/${safeRef(ref, 'IT')}/vendors`, reason ? { vendors, reason } : { vendors })

export type AdjustmentKind = 'RESTOCK' | 'WRITE_OFF' | 'CORRECTION'
export interface AdjustmentBody {
  kind: AdjustmentKind
  quantity: number
  /** CORRECTION only: UP or DOWN (the movement's direction). */
  direction?: 'UP' | 'DOWN'
  /** The stall ref, required for a PER_VENDOR item. */
  vendor?: string
  reason: string
}

export interface StockMovement {
  ref: string
  kind: string
  direction: 'UP' | 'DOWN' | null
  quantity: number
  vendor: { ref: string; stall_name: string } | null
  reason: string | null
  created_at: string
  actor?: string | { name: string } | null
}

export const adjustStock = (ref: string, body: AdjustmentBody, idempotencyKey: string) =>
  api.post<{ ok: true; movement: StockMovement; item?: InventoryItem; replayed?: boolean }>(
    `/admin/inventory/items/${safeRef(ref, 'IT')}/adjustments`,
    body,
    { 'Idempotency-Key': idempotencyKey },
  )
export const listMovements = (ref: string, page: number, pageSize: number) =>
  api.get<Page<StockMovement>>(`/admin/inventory/items/${safeRef(ref, 'IT')}/adjustments${buildQuery([['page', page], ['page_size', pageSize]])}`)

export interface PoolRow {
  item: ItemRef
  scope: StockScope
  vendor: { ref: string; stall_name: string } | null
  stock_remaining: number
  reserved: number
  low_stock_threshold: number
  low_stock: boolean
  out_of_stock: boolean
}
export interface StockFilters {
  low?: boolean
  out?: boolean
  archived?: boolean
  vendor?: string
  category?: string
}
export type StockPage = Page<PoolRow> & { summary: { low_stock: number; out_of_stock: number } }

/** Only the five accepted filters, each once; a boolean filter is sent as `true` only when set. */
export const stockQuery = (f: StockFilters, page: number) =>
  buildQuery([
    ['low', f.low ? 'true' : undefined],
    ['out', f.out ? 'true' : undefined],
    ['vendor', f.vendor],
    ['category', f.category],
    ['archived', f.archived ? 'true' : undefined],
    ['page', page],
  ])
export const getStock = (f: StockFilters, page: number) => api.get<StockPage>(`/admin/inventory/stock${stockQuery(f, page)}`)

// ---- Settlement, reconciliation and exports (slice 4.12b1; docs/phase-4/4.12b1-SETTLEMENT-CP0-PLAN.md section 4) --
// Read-only. A stall reads only its own figures (OPERATE_STALL); Admin and Coin Manager read every stall and the
// reconciliation (MANAGE_INVENTORY); the two CSV exports are Admin only (MANAGE_VENDORS). No participant value.
export interface ItemsDispensed {
  total: number
  by_category: Array<{ category: string; units: number }>
  by_item: Array<{ item: { ref: string; name: string }; units: number }>
}
export interface SettlementFigures {
  redemptions_completed: number
  coins_redeemed: number
  coins_reversed: number
  items_dispensed: ItemsDispensed
}
export interface OwnSettlement extends SettlementFigures {
  stall: { ref: string; stall_name: string }
  stock: StallStockRow[]
}
export interface StallSettlement extends SettlementFigures {
  stall: { ref: string; stall_name: string; state: StallState }
}
export type ReconFlag = 'COINS_WITHOUT_STOCK' | 'STOCK_WITHOUT_COINS' | 'AMOUNT_MISMATCH' | 'STOCK_ADJUSTED'
export interface ReconRow {
  stall: { ref: string; stall_name: string } | null
  item: { ref: string; name: string; category: string }
  redemptions_completed: number
  coins_redeemed: number
  coins_debited: number
  coins_reversed: number
  coins_net: number
  units_dispensed: number
  expected_coins: number
  difference_coins: number
  written_off_units: number
  corrected_down_units: number
  corrected_up_units: number
  flags: ReconFlag[]
  divergent: boolean
  adjusted: boolean
}
export interface ReconSummary {
  stalls: number
  rows: number
  divergent_rows: number
  adjusted_rows: number
  unattributed_debits: number | null
}
export const getOwnSettlement = () => api.get<{ ok: true; settlement: OwnSettlement }>('/vendor/settlement')
export const getAllSettlement = () =>
  api.get<{ ok: true; results: StallSettlement[]; totals: SettlementFigures }>('/admin/redemption/settlement')
export const getReconciliation = (divergentOnly: boolean) =>
  api.get<{ ok: true; results: ReconRow[]; summary: ReconSummary }>(
    `/admin/redemption/reconciliation${divergentOnly ? '?divergent=true' : ''}`,
  )
export const SETTLEMENT_EXPORT_FILENAME = 'vendor-settlement.csv'
export const INVENTORY_EXPORT_FILENAME = 'inventory.csv'
export const exportSettlement = () => download('/admin/redemption/export/settlement')
export const exportInventoryReport = () => download('/admin/redemption/export/inventory')

// ---- Stall operators & redemptions history (slice 4.12b2; §D.3, §D.8; ED-C16, O-2, O-5a) -------------------
export interface VendorOperatorRecord {
  ref: string
  account: { id: number; full_name: string; state: string }
  assigned_at: string
  ended_at: string | null
}

export interface VendorRedemptionRow {
  redemption: string
  participant_name: string
  item: ItemRef
  price_coins: number
  state: 'PENDING' | 'CONFIRMED' | 'CANCELLED' | 'EXPIRED'
  created_at: string
  confirmed_at: string | null
  method: 'CODE' | 'SELECTION' | null
  operator?: { name: string } | null
}

export const listVendorOperators = (vendorRef: string) =>
  api.get<{ ok: true; operators: VendorOperatorRecord[] }>(`/admin/vendors/${safeRef(vendorRef, 'VN')}/operators`)

export const assignVendorOperator = (vendorRef: string, body: { account_id: number; reason: string }) =>
  api.post<{ ok: true; operator: VendorOperatorRecord }>(`/admin/vendors/${safeRef(vendorRef, 'VN')}/operators`, body)

export const endVendorOperator = (vendorRef: string, operatorRef: string, reason: string) =>
  api.post<{ ok: true; operator: VendorOperatorRecord; replayed: boolean }>(
    `/admin/vendors/${safeRef(vendorRef, 'VN')}/operators/${safeRef(operatorRef, 'SO')}/end`,
    { reason },
  )

export const listVendorRedemptions = (params: { state?: string; method?: string; page: number }) =>
  api.get<Page<VendorRedemptionRow>>(
    `/vendor/redemptions${buildQuery([
      ['state', params.state],
      ['method', params.method],
      ['page', params.page],
    ])}`,
  )
