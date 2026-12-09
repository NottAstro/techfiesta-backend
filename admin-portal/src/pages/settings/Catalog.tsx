import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { createCatalogItem, listCatalog, patchCatalogItem } from '../../api/catalog'
import type { CatalogItem, CatalogKind } from '../../api/catalog'
import { ApiError } from '../../api/errors'
import { DataTable } from '../../components/DataTable'
import { Dialog } from '../../components/Dialog'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { Pagination } from '../../components/Pagination'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { useApiForm } from '../../hooks/useApiForm'
import { errorMessage, SettingsPageShell } from './festivalShared'

// Plan 4.1 section 11.1: Campuses and Event categories. Same screen, two labels. No delete (DP-16).

const PAGE_SIZE = 25
const WHOLE = /^\d+$/

interface Copy {
  title: string
  noun: string // "campus"
  inactiveNote: string
}
const COPY: Record<CatalogKind, Copy> = {
  campus: { title: 'Campuses', noun: 'campus', inactiveNote: 'Not offered at signup' },
  category: { title: 'Event categories', noun: 'event category', inactiveNote: 'Not offered for new events' },
}

type Dialogue = { kind: 'add' } | { kind: 'edit'; item: CatalogItem } | { kind: 'toggle'; item: CatalogItem }
type Load = { kind: 'loading' } | { kind: 'error'; message: string; noAccess: boolean } | { kind: 'ready'; rows: CatalogItem[]; count: number }

export const Campuses = () => <CatalogPage kind="campus" />
export const EventCategories = () => <CatalogPage kind="category" />

function CatalogPage({ kind }: { kind: CatalogKind }) {
  const copy = COPY[kind]
  return (
    <SettingsPageShell title={copy.title}>
      <CatalogList kind={kind} />
    </SettingsPageShell>
  )
}

function CatalogList({ kind }: { kind: CatalogKind }) {
  const copy = COPY[kind]
  const [page, setPage] = useState(1)
  const [active, setActive] = useState<'' | 'true' | 'false'>('')
  const [load, setLoad] = useState<Load>({ kind: 'loading' })
  const [reload, setReload] = useState(0)
  const [quiet, setQuiet] = useState(false)
  const [pending, setPending] = useState(false)
  const [dialogue, setDialogue] = useState<Dialogue | null>(null)
  const [busy, setBusy] = useState(false)
  const [toast, setToast] = useState('')

  useEffect(() => {
    let cancelled = false
    if (!quiet) setLoad({ kind: 'loading' })
    setPending(true)
    listCatalog(kind, { page, page_size: PAGE_SIZE, active })
      .then((r) => {
        if (cancelled) return
        setPending(false)
        setLoad({ kind: 'ready', rows: r.results, count: r.count })
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setPending(false)
        if (error instanceof ApiError && error.code === 'NOT_FOUND' && page > 1) return setPage(1)
        setLoad({ kind: 'error', ...errorMessage(error) })
      })
    return () => {
      cancelled = true
    }
    // `quiet` only says how to show a reload; it must not trigger one.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, page, active, reload])

  const refetch = useCallback(() => {
    setQuiet(true)
    setReload((n) => n + 1)
  }, [])

  function notify(text: string) {
    setToast('')
    window.setTimeout(() => setToast(text), 50)
  }
  const close = () => setDialogue(null)

  return (
    <>
      <p>
        <button type="button" onClick={() => setDialogue({ kind: 'add' })}>
          Add {copy.noun}
        </button>
      </p>
      <SelectField
        id="catalog-active"
        label="Show"
        value={active}
        onChange={(v) => {
          setQuiet(false)
          setPage(1)
          setActive(v as '' | 'true' | 'false')
        }}
        options={[
          { value: '', label: 'All' },
          { value: 'true', label: 'Active only' },
          { value: 'false', label: 'Inactive only' },
        ]}
      />
      {load.kind === 'loading' && <Loading />}
      {load.kind === 'error' && <ErrorState message={load.message} onRetry={load.noAccess ? undefined : () => { setQuiet(false); setReload((n) => n + 1) }} />}
      {load.kind === 'ready' && (
        <>
          {load.rows.length === 0 ? (
            <Empty>{`No ${copy.title.toLowerCase()} yet.`}</Empty>
          ) : (
            <DataTable
              caption={copy.title}
              rows={load.rows}
              rowKey={(r) => r.id}
              busy={pending}
              columns={[
                {
                  header: 'Name',
                  cell: (r) =>
                    r.is_active ? (
                      r.name
                    ) : (
                      <span className="inactive-row">
                        {r.name} <span>({copy.inactiveNote})</span>
                      </span>
                    ),
                },
                { header: 'Order', cell: (r) => String(r.display_order) },
                { header: 'Active', cell: (r) => (r.is_active ? 'Yes' : 'No') },
                {
                  header: 'Actions',
                  cell: (r) => (
                    <>
                      <button type="button" className="button-secondary" aria-label={`Edit ${r.name}`} onClick={() => setDialogue({ kind: 'edit', item: r })}>
                        Edit
                      </button>{' '}
                      <button type="button" className="button-secondary" aria-label={`${r.is_active ? 'Deactivate' : 'Reactivate'} ${r.name}`} onClick={() => setDialogue({ kind: 'toggle', item: r })}>
                        {r.is_active ? 'Deactivate' : 'Reactivate'}
                      </button>
                    </>
                  ),
                },
              ]}
            />
          )}
          <Pagination page={page} pageSize={PAGE_SIZE} count={load.count} busy={pending} onPage={(p) => { setQuiet(true); setPage(p) }} />
        </>
      )}
      <Toast message={toast} />
      <Dialog
        open={dialogue !== null}
        title={dialogue === null ? '' : dialogue.kind === 'add' ? `Add ${copy.noun}` : dialogue.kind === 'edit' ? `Edit ${dialogue.item.name}` : `${dialogue.item.is_active ? 'Deactivate' : 'Reactivate'} ${dialogue.item.name}`}
        onClose={() => !busy && close()}
        dismissOnEscape={!busy}
      >
        {dialogue !== null && (
          <ItemForm
            key={dialogue.kind === 'add' ? 'add' : `${dialogue.kind}-${dialogue.item.id}`}
            kind={kind}
            dialogue={dialogue}
            onBusy={setBusy}
            onCancel={close}
            onDone={(msg) => {
              close()
              notify(msg)
              refetch()
            }}
          />
        )}
      </Dialog>
    </>
  )
}

function ItemForm({ kind, dialogue, onBusy, onCancel, onDone }: { kind: CatalogKind; dialogue: Dialogue; onBusy: (b: boolean) => void; onCancel: () => void; onDone: (message: string) => void }) {
  const copy = COPY[kind]
  const item = dialogue.kind === 'add' ? null : dialogue.item
  const form = useApiForm(['name', 'display_order', 'is_active', 'reason'])
  const [name, setName] = useState(item?.name ?? '')
  const [order, setOrder] = useState(String(item?.display_order ?? 0))
  const [reason, setReason] = useState('')
  const [local, setLocal] = useState<Record<string, string>>({})

  useEffect(() => {
    onBusy(form.busy)
    return () => onBusy(false)
  }, [form.busy, onBusy])

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    const errors: Record<string, string> = {}
    const toggle = dialogue.kind === 'toggle'
    if (!toggle) {
      if (name.trim() === '') errors.name = 'Enter a name.'
      if (!WHOLE.test(order.trim())) errors.display_order = 'Enter a whole number of 0 or more.'
    }
    if (reason.trim() === '') errors.reason = 'A reason is required.'
    setLocal(errors)
    if (Object.keys(errors).length > 0) {
      form.clearErrors()
      window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
      return
    }
    if (dialogue.kind === 'edit' && name.trim() === dialogue.item.name && Number(order.trim()) === dialogue.item.display_order) {
      form.clearErrors()
      form.setFormError('Change the name or the order.')
      return
    }
    let message = ''
    const ok = await form.run(async () => {
      const r = reason.trim()
      if (dialogue.kind === 'add') {
        await createCatalogItem(kind, { name: name.trim(), display_order: Number(order.trim()), reason: r })
        message = `Added ${name.trim()}.`
      } else if (dialogue.kind === 'toggle') {
        await patchCatalogItem(kind, dialogue.item.id, { reason: r, is_active: !dialogue.item.is_active })
        message = `${dialogue.item.name} ${dialogue.item.is_active ? 'deactivated' : 'reactivated'}.`
      } else {
        const body: { reason: string; name?: string; display_order?: number } = { reason: r }
        if (name.trim() !== dialogue.item.name) body.name = name.trim()
        if (Number(order.trim()) !== dialogue.item.display_order) body.display_order = Number(order.trim())
        await patchCatalogItem(kind, dialogue.item.id, body)
        message = `Saved ${body.name ?? dialogue.item.name}.`
      }
    })
    if (ok) onDone(message)
  }

  const errorOf = (k: string) => local[k] ?? form.fieldErrors[k]
  const toggle = dialogue.kind === 'toggle'

  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      {toggle ? (
        <p>
          {dialogue.item.is_active ? `${dialogue.item.name} will no longer be offered. ${copy.inactiveNote}.` : `${dialogue.item.name} will be offered again.`}
        </p>
      ) : (
        <>
          <Field id="item-name" label="Name" value={name} onChange={setName} error={errorOf('name')} autoComplete="off" hint="1 to 100 characters, unique ignoring case." />
          <Field id="item-order" label="Display order" value={order} onChange={setOrder} error={errorOf('display_order')} autoComplete="off" inputMode="numeric" hint="0 to 100000. Lower numbers come first." />
        </>
      )}
      <ReasonField id="item-reason" value={reason} onChange={setReason} error={errorOf('reason')} lead="Required. It is recorded in the audit log." />
      <FormError message={form.formError ?? form.fieldErrors.is_active ?? null} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>
          {dialogue.kind === 'add' ? 'Add' : toggle ? (dialogue.item.is_active ? 'Deactivate' : 'Reactivate') : 'Save'}
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onCancel}>
          Cancel
        </button>
      </p>
    </form>
  )
}
