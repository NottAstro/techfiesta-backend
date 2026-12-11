import { useState } from 'react'
import type { FormEvent } from 'react'
import { getStock, listItems, listMovements, listVendors, updateItem } from '../../api/redemption'
import type { InventoryItem, StockFilters } from '../../api/redemption'
import { can } from '../../auth/capabilities'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { SelectField } from '../../components/Field'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { Pagination } from '../../components/Pagination'
import { ReasonDialog } from '../../components/ReasonDialog'
import { Toast } from '../../components/Toast'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { useLoad } from '../../hooks/useLoad'
import { AdjustDialog } from './AdjustDialog'
import { AssignDialog } from './AssignDialog'
import { ItemFormDialog } from './ItemForm'
import { CATEGORIES, KIND_LABELS, categoryLabel } from './shared'
import type { AdjustmentKind } from '../../api/redemption'

// Slice 4.12a (plan 4.12 sections 8, 9 and 14): live stock, items, adjustments and movements, for Admin and Coin
// Manager (MANAGE_INVENTORY). The scope, the threshold and the stall assignment need MANAGE_VENDORS (Admin).

const PAGE_SIZE = 25
type Tab = 'stock' | 'items' | 'movements'

export function Inventory() {
  return <NavGate path="/inventory">{(role) => <InventoryPage isAdmin={can(role, 'MANAGE_VENDORS')} />}</NavGate>
}

type Dialog =
  | { kind: 'form'; item: InventoryItem | null }
  | { kind: 'adjust'; item: InventoryItem }
  | { kind: 'assign'; item: InventoryItem }
  | { kind: 'archive'; item: InventoryItem }
  | null

function InventoryPage({ isAdmin }: { isAdmin: boolean }) {
  const [tab, setTab] = useState<Tab>('stock')
  const [movementsOf, setMovementsOf] = useState<InventoryItem | null>(null)
  const [dialog, setDialog] = useState<Dialog>(null)
  const [toast, setToast] = useState('')
  const [version, setVersion] = useState(0) // bumps after a write so the stock and item lists refetch
  const stalls = useLoad(() => listVendors(1, 100), [])

  function notify(text: string) {
    setToast('')
    window.setTimeout(() => setToast(text), 50)
  }
  const wrote = () => setVersion((n) => n + 1)
  const close = () => setDialog(null)
  const stallList = stalls.state.kind === 'ready' ? stalls.state.data.results : []

  return (
    <>
      <PageHeading>Inventory</PageHeading>
      <Toast message={toast} />
      <nav aria-label="Inventory views" className="inline-list">
        {(['stock', 'items', 'movements'] as Tab[]).map((t) => (
          <button key={t} type="button" className={tab === t ? '' : 'button-secondary'} aria-pressed={tab === t} onClick={() => setTab(t)}>
            {t === 'stock' ? 'Stock' : t === 'items' ? 'Items' : 'Movements'}
          </button>
        ))}
      </nav>
      {tab === 'stock' && <StockTab stalls={stallList} version={version} />}
      {tab === 'items' && (
        <ItemsTab
          isAdmin={isAdmin}
          version={version}
          onNew={() => setDialog({ kind: 'form', item: null })}
          onAction={(kind, item) => {
            if (kind === 'movements') {
              setMovementsOf(item)
              setTab('movements')
            } else setDialog({ kind, item })
          }}
        />
      )}
      {tab === 'movements' && <MovementsTab item={movementsOf} version={version} />}

      <ItemFormDialog
        mode={dialog?.kind === 'form' ? (dialog.item ? { kind: 'edit', item: dialog.item } : { kind: 'create' }) : null}
        canScope={isAdmin}
        onClose={close}
        onSaved={(item, created) => {
          notify(created ? `Item created: ${item.name}.` : `Saved ${item.name}. Now at version ${item.version}.`)
          wrote()
        }}
        onStale={() => {
          close()
          wrote()
        }}
      />
      <AdjustDialog
        item={dialog?.kind === 'adjust' ? dialog.item : null}
        onClose={close}
        onDone={(text) => {
          notify(text)
          wrote()
        }}
      />
      <AssignDialog
        item={dialog?.kind === 'assign' ? dialog.item : null}
        stalls={stallList}
        onClose={close}
        onDone={(text) => {
          notify(text)
          wrote()
        }}
      />
      <ReasonDialog
        open={dialog?.kind === 'archive'}
        title={dialog?.kind === 'archive' ? `${dialog.item.archived ? 'Restore' : 'Archive'} ${dialog.item.name}` : ''}
        submitLabel={dialog?.kind === 'archive' && dialog.item.archived ? 'Restore item' : 'Archive item'}
        onClose={close}
        extraFields={['version']}
        onSubmit={async (reason) => {
          if (dialog?.kind !== 'archive') return
          const it = dialog.item
          await updateItem(it.ref, { archived: !it.archived, reason, version: it.version })
          notify(it.archived ? `${it.name} restored.` : `${it.name} archived.`)
          wrote()
        }}
      >
        <p>{dialog?.kind === 'archive' && dialog.item.archived ? 'The item can be offered again.' : 'An archived item is no longer offered. Its history stays.'}</p>
      </ReasonDialog>
    </>
  )
}

function StockTab({ stalls, version }: { stalls: Array<{ ref: string; stall_name: string }>; version: number }) {
  const [draft, setDraft] = useState<{ low: boolean; out: boolean; archived: boolean; vendor: string; category: string }>({ low: false, out: false, archived: false, vendor: '', category: '' })
  const [applied, setApplied] = useState<StockFilters>({})
  const [page, setPage] = useState(1)
  const stock = useLoad(() => getStock(applied, page), [applied, page, version])

  function apply(event: FormEvent) {
    event.preventDefault()
    setPage(1)
    setApplied({ low: draft.low, out: draft.out, archived: draft.archived, vendor: draft.vendor, category: draft.category })
  }
  const filterErrors = stock.state.kind === 'error' ? (stock.state.error?.errors ?? {}) : {}

  return (
    <section aria-labelledby="stock-h">
      <h2 id="stock-h">Live stock</h2>
      {stock.state.kind === 'ready' && (
        <p role="status" className={stock.state.data.summary.low_stock + stock.state.data.summary.out_of_stock > 0 ? 'form-error' : ''} data-testid="stock-banner">
          {stock.state.data.summary.low_stock + stock.state.data.summary.out_of_stock === 0
            ? 'No stock warnings.'
            : `${stock.state.data.summary.low_stock} low on stock, ${stock.state.data.summary.out_of_stock} out of stock.`}
        </p>
      )}
      <form onSubmit={apply} noValidate aria-label="Stock filters">
        <fieldset>
          <legend>Filters</legend>
          <label>
            <input type="checkbox" checked={draft.low} onChange={(e) => setDraft({ ...draft, low: e.target.checked })} />
            Low stock only
          </label>
          <label>
            <input type="checkbox" checked={draft.out} onChange={(e) => setDraft({ ...draft, out: e.target.checked })} />
            Out of stock only
          </label>
          <label>
            <input type="checkbox" checked={draft.archived} onChange={(e) => setDraft({ ...draft, archived: e.target.checked })} />
            Include archived items
          </label>
          <SelectField id="stock-vendor" label="Stall" value={draft.vendor} onChange={(v) => setDraft({ ...draft, vendor: v })} error={filterErrors.vendor} options={[{ value: '', label: 'All stalls' }, ...stalls.map((s) => ({ value: s.ref, label: s.stall_name }))]} />
          <SelectField id="stock-category" label="Category" value={draft.category} onChange={(v) => setDraft({ ...draft, category: v })} error={filterErrors.category} options={[{ value: '', label: 'All categories' }, ...CATEGORIES.map((c) => ({ value: c.value, label: c.label }))]} />
          <p>
            <button type="submit">Apply filters</button>
          </p>
        </fieldset>
      </form>
      {stock.state.kind === 'loading' && <Loading />}
      {stock.state.kind === 'error' && <ErrorState message={stock.state.message} onRetry={() => stock.reload({ quiet: false })} />}
      {stock.state.kind === 'ready' &&
        (stock.state.data.results.length === 0 ? (
          <Empty>No stock matches these filters.</Empty>
        ) : (
          <>
            <DataTable
              caption="Stock by pool"
              rows={stock.state.data.results}
              rowKey={(r) => `${r.item.ref}/${r.vendor?.ref ?? 'shared'}`}
              columns={[
                { header: 'Item', cell: (r) => r.item.name },
                { header: 'Category', cell: (r) => categoryLabel(r.item.category) },
                { header: 'Pool', cell: (r) => (r.vendor ? r.vendor.stall_name : 'Shared by all stalls') },
                { header: 'Free', cell: (r) => r.stock_remaining },
                { header: 'Reserved', cell: (r) => r.reserved },
                { header: 'Threshold', cell: (r) => r.low_stock_threshold },
                { header: 'Level', cell: (r) => (r.out_of_stock ? <span className="badge badge-warn">Out of stock</span> : r.low_stock ? <span className="badge badge-warn">Low stock</span> : <span className="badge">OK</span>) },
              ]}
            />
            <Pagination page={page} pageSize={PAGE_SIZE} count={stock.state.data.count} onPage={setPage} />
          </>
        ))}
    </section>
  )
}

function ItemsTab({ isAdmin, version, onNew, onAction }: { isAdmin: boolean; version: number; onNew: () => void; onAction: (kind: 'form' | 'adjust' | 'assign' | 'archive' | 'movements', item: InventoryItem) => void }) {
  const [page, setPage] = useState(1)
  const items = useLoad(() => listItems(page, PAGE_SIZE), [page, version])
  return (
    <section aria-labelledby="items-h">
      <h2 id="items-h">Items</h2>
      <p>
        <button type="button" onClick={onNew}>
          New item
        </button>
      </p>
      {items.state.kind === 'loading' && <Loading />}
      {items.state.kind === 'error' && <ErrorState message={items.state.message} onRetry={() => items.reload({ quiet: false })} />}
      {items.state.kind === 'ready' &&
        (items.state.data.results.length === 0 ? (
          <Empty>No items yet.</Empty>
        ) : (
          <>
            <DataTable
              caption="Items"
              rows={items.state.data.results}
              rowKey={(i) => i.ref}
              columns={[
                { header: 'Item', cell: (i) => (i.archived ? `${i.name} (archived)` : i.name) },
                { header: 'Category', cell: (i) => categoryLabel(i.category) },
                { header: 'Price', cell: (i) => `${i.price_coins} coins` },
                { header: 'Scope', cell: (i) => (i.stock_scope === 'PLATFORM' ? 'Shared' : 'Per stall') },
                { header: 'Free', cell: (i) => i.stock_remaining },
                { header: 'Stalls', cell: (i) => i.vendors.filter((v) => v.active).map((v) => v.stall_name).join(', ') || '—' },
                {
                  header: 'Actions',
                  cell: (i) => (
                    <span className="inline-list">
                      <button type="button" aria-label={`Edit ${i.name}`} onClick={() => onAction('form', i)}>Edit</button>{' '}
                      <button type="button" className="button-secondary" aria-label={`Adjust stock of ${i.name}`} onClick={() => onAction('adjust', i)}>Adjust stock</button>{' '}
                      <button type="button" className="button-secondary" aria-label={`Movements of ${i.name}`} onClick={() => onAction('movements', i)}>Movements</button>{' '}
                      {isAdmin && (
                        <>
                          <button type="button" className="button-secondary" aria-label={`Stalls for ${i.name}`} onClick={() => onAction('assign', i)}>Stalls</button>{' '}
                        </>
                      )}
                      <button type="button" className="button-secondary" aria-label={`${i.archived ? 'Restore' : 'Archive'} ${i.name}`} onClick={() => onAction('archive', i)}>{i.archived ? 'Restore' : 'Archive'}</button>
                    </span>
                  ),
                },
              ]}
            />
            <Pagination page={page} pageSize={PAGE_SIZE} count={items.state.data.count} onPage={setPage} />
          </>
        ))}
    </section>
  )
}

function MovementsTab({ item, version }: { item: InventoryItem | null; version: number }) {
  const [page, setPage] = useState(1)
  const moves = useLoad(() => (item ? listMovements(item.ref, page, PAGE_SIZE) : Promise.resolve(null)), [item?.ref, page, version])
  if (item === null) {
    return (
      <section aria-labelledby="moves-h">
        <h2 id="moves-h">Movements</h2>
        <p>Choose an item on the Items tab and select Movements.</p>
      </section>
    )
  }
  const label = (k: string) => KIND_LABELS[k as AdjustmentKind] ?? k.charAt(0) + k.slice(1).toLowerCase().replace('_', ' ')
  return (
    <section aria-labelledby="moves-h">
      <h2 id="moves-h">Movements: {item.name}</h2>
      {moves.state.kind === 'loading' && <Loading />}
      {moves.state.kind === 'error' && <ErrorState message={moves.state.message} onRetry={() => moves.reload({ quiet: false })} />}
      {moves.state.kind === 'ready' && moves.state.data !== null &&
        (moves.state.data.results.length === 0 ? (
          <Empty>No movements yet.</Empty>
        ) : (
          <>
            <DataTable
              caption={`Movements of ${item.name}`}
              rows={moves.state.data.results}
              rowKey={(m) => m.ref}
              columns={[
                { header: 'When', cell: (m) => formatInstant(m.created_at) },
                { header: 'Kind', cell: (m) => label(m.kind) },
                { header: 'Quantity', cell: (m) => (m.direction === 'DOWN' ? `-${m.quantity}` : m.direction === 'UP' ? `+${m.quantity}` : m.quantity) },
                { header: 'Stall', cell: (m) => m.vendor?.stall_name ?? 'Shared' },
                { header: 'Reason', cell: (m) => m.reason ?? '—' },
              ]}
            />
            <Pagination page={page} pageSize={PAGE_SIZE} count={moves.state.data.count} onPage={setPage} />
          </>
        ))}
    </section>
  )
}
