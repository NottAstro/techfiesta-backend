import { useEffect, useState } from 'react'
import { createTier, getTier, listTiers, patchTier, deleteTier } from '../../api/content'
import type { SponsorTier } from '../../api/content'
import { DataTable } from '../../components/DataTable'
import { Dialog } from '../../components/Dialog'
import { Field } from '../../components/Field'
import { Pagination } from '../../components/Pagination'
import { Empty } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { DeleteDialog, EditorFooter, ListStates, useRecordEditor, useRemoteList, WHOLE, ContentPageShell } from './contentShared'

// Slice 4.2a plan section 13: sponsor tiers. A table with the sponsor count, an add and edit dialog, and a delete
// dialog with a required reason, which is unavailable while sponsors remain (CS-11), as Catalog.tsx does.

const PAGE_SIZE = 25
const LABELS: Record<string, string> = { name: 'Name', description: 'Description', display_order: 'Display order' }
const INPUTS = ['name', 'description', 'display_order'] as const

type Dialogue = { kind: 'add' } | { kind: 'edit'; tier: SponsorTier } | { kind: 'delete'; tier: SponsorTier }

export function SponsorTiers() {
  return (
    <ContentPageShell title="Sponsor tiers">
      <TierList />
    </ContentPageShell>
  )
}

function TierList() {
  const [page, setPage] = useState(1)
  const list = useRemoteList(() => listTiers({ page, page_size: PAGE_SIZE }), [page], page, setPage)
  const [dialogue, setDialogue] = useState<Dialogue | null>(null)
  const [toast, setToast] = useState('')
  const [busy, setBusy] = useState(false)

  function notify(text: string) {
    setToast('')
    window.setTimeout(() => setToast(text), 50)
  }
  const close = () => setDialogue(null)
  const title = dialogue === null ? '' : dialogue.kind === 'add' ? 'Add sponsor tier' : dialogue.kind === 'edit' ? `Edit ${dialogue.tier.name}` : `Delete ${dialogue.tier.name}`

  return (
    <>
      <p>
        <button type="button" onClick={() => setDialogue({ kind: 'add' })}>
          Add sponsor tier
        </button>
      </p>
      <ListStates list={list}>
        {(rows, count) => (
          <>
            {rows.length === 0 ? (
              <Empty>No sponsor tiers yet.</Empty>
            ) : (
              <DataTable
                caption="Sponsor tiers"
                rows={rows}
                rowKey={(r) => r.id}
                busy={list.pending}
                columns={[
                  { header: 'Name', cell: (r) => r.name },
                  { header: 'Order', cell: (r) => String(r.display_order) },
                  { header: 'Sponsors', cell: (r) => String(r.sponsor_count) },
                  {
                    header: 'Actions',
                    cell: (r) => (
                      <>
                        <button type="button" className="button-secondary" aria-label={`Edit ${r.name}`} onClick={() => setDialogue({ kind: 'edit', tier: r })}>
                          Edit
                        </button>{' '}
                        <button type="button" className="button-secondary" aria-label={`Delete ${r.name}`} aria-describedby={r.sponsor_count > 0 ? `tier-keep-${r.id}` : undefined} disabled={r.sponsor_count > 0} onClick={() => setDialogue({ kind: 'delete', tier: r })}>
                          Delete
                        </button>
                        {r.sponsor_count > 0 && (
                          <span id={`tier-keep-${r.id}`} className="hint">
                            {' '}
                            Move or delete its {r.sponsor_count} {r.sponsor_count === 1 ? 'sponsor' : 'sponsors'} first.
                          </span>
                        )}
                      </>
                    ),
                  },
                ]}
              />
            )}
            <Pagination page={page} pageSize={PAGE_SIZE} count={count} busy={list.pending} onPage={setPage} />
          </>
        )}
      </ListStates>
      <Toast message={toast} />
      <Dialog open={dialogue !== null && dialogue.kind !== 'delete'} title={title} onClose={() => !busy && close()} dismissOnEscape={!busy}>
        {dialogue !== null && dialogue.kind !== 'delete' && (
          <TierForm
            key={dialogue.kind === 'add' ? 'add' : `edit-${dialogue.tier.id}`}
            tier={dialogue.kind === 'edit' ? dialogue.tier : null}
            onBusy={setBusy}
            onCancel={close}
            onDone={(text) => {
              close()
              notify(text)
              list.reload()
            }}
          />
        )}
      </Dialog>
      <DeleteDialog
        open={dialogue !== null && dialogue.kind === 'delete'}
        title={title}
        intro={dialogue !== null && dialogue.kind === 'delete' ? <p>{dialogue.tier.name} will be deleted. This cannot be undone.</p> : null}
        onClose={close}
        onDelete={(reason) => (dialogue !== null && dialogue.kind === 'delete' ? deleteTier(dialogue.tier.id, { version: dialogue.tier.version, reason }) : Promise.resolve())}
        onDone={() => {
          const name = dialogue !== null && dialogue.kind === 'delete' ? dialogue.tier.name : 'The tier'
          close()
          notify(`Deleted ${name}.`)
          list.reload()
        }}
        onStale={() => {
          close()
          notify('Changed by someone else. The list was reloaded; check the tier and try again.')
          list.reload()
        }}
      />
    </>
  )
}

interface TierValues extends Record<string, string> {
  name: string
  description: string
  display_order: string
}

const toForm = (t: SponsorTier | null): TierValues => ({ name: t?.name ?? '', description: t?.description ?? '', display_order: String(t?.display_order ?? 0) })

function TierForm({ tier, onBusy, onCancel, onDone }: { tier: SponsorTier | null; onBusy: (b: boolean) => void; onCancel: () => void; onDone: (message: string) => void }) {
  const editor = useRecordEditor<SponsorTier, TierValues>({
    record: tier,
    noun: 'sponsor tier',
    toForm,
    inputs: INPUTS,
    labels: LABELS,
    get: getTier,
    create: createTier,
    patch: patchTier,
    toBody: (f, base) => {
      const errors: Record<string, string> = {}
      const body: Record<string, unknown> = {}
      const name = f.name.trim()
      if (name === '') errors.name = 'Enter a name.'
      if (!WHOLE.test(f.display_order.trim())) errors.display_order = 'Enter a whole number of 0 or more.'
      if (base === null) {
        Object.assign(body, { name, description: f.description, display_order: Number(f.display_order.trim()) })
      } else {
        if (f.name !== base.name) body.name = name
        if (f.description !== base.description) body.description = f.description
        if (f.display_order !== base.display_order) body.display_order = Number(f.display_order.trim())
      }
      return { body, errors }
    },
    onCreated: (t) => onDone(`Added ${t.name}.`),
    onSaved: (t) => onDone(`Saved ${t.name}.`),
  })
  const { form, f, set, errorOf } = editor
  useEffect(() => {
    onBusy(form.busy)
    return () => onBusy(false)
  }, [form.busy, onBusy])

  return (
    <form ref={form.formRef} onSubmit={editor.submit} noValidate>
      <Field id="tier-name" label="Name" value={f.name} onChange={(v) => set('name', v)} error={errorOf('name')} autoComplete="off" hint="1 to 100 characters, unique ignoring case." />
      <Field id="tier-description" label="Description" multiline value={f.description} onChange={(v) => set('description', v)} error={errorOf('description')} hint="Plain text, up to 1,000 characters. Line breaks are allowed." />
      <Field id="tier-order" label="Display order" value={f.display_order} onChange={(v) => set('display_order', v)} error={errorOf('display_order')} autoComplete="off" inputMode="numeric" hint="0 to 100000. Lower numbers come first." />
      <EditorFooter editor={editor} labels={LABELS} reasonId="tier-reason" />
      <p>
        <button type="submit" disabled={form.disabled}>
          {tier === null ? 'Add' : 'Save'}
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onCancel}>
          Cancel
        </button>
      </p>
    </form>
  )
}
