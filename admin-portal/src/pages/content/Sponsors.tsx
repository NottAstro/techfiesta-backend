import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { createSponsor, deleteImage, deleteSponsor, getSponsor, listSponsors, listTiers, patchSponsor, putImage } from '../../api/content'
import type { Sponsor, SponsorTier } from '../../api/content'
import { DataTable } from '../../components/DataTable'
import { Field, SelectField } from '../../components/Field'
import { Pagination } from '../../components/Pagination'
import { Empty } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { ContentPageShell, DeleteDialog, EditorFooter, ImagePanel, ListStates, RecordLoader, useNavNotice, useRecordEditor, useRemoteList, WHOLE } from './contentShared'

// Slice 4.2a plan section 13: the sponsor list and the sponsor editor, with its logo panel.

const PAGE_SIZE = 25
const HTTPS = /^https:\/\//i
const LABELS: Record<string, string> = { name: 'Name', tier_id: 'Tier', website_url: 'Website', display_order: 'Display order', is_active: 'Active' }
const INPUTS = ['name', 'tier_id', 'website_url', 'display_order', 'is_active'] as const

/** The tiers for a picker (at most 30 exist, CS-21). A failure leaves the picker with what it has. */
function useTiers(): SponsorTier[] | null {
  const [tiers, setTiers] = useState<SponsorTier[] | null>(null)
  useEffect(() => {
    let cancelled = false
    listTiers({ page_size: 200 })
      .then((r) => {
        if (!cancelled) setTiers(r.results)
      })
      .catch(() => {
        if (!cancelled) setTiers([])
      })
    return () => {
      cancelled = true
    }
  }, [])
  return tiers
}

export function SponsorList() {
  return (
    <ContentPageShell title="Sponsors">
      <Listing />
    </ContentPageShell>
  )
}

function Listing() {
  const [page, setPage] = useState(1)
  const [tier, setTier] = useState('')
  const [active, setActive] = useState<'' | 'true' | 'false'>('')
  const [q, setQ] = useState('')
  const [appliedQ, setAppliedQ] = useState('')
  const tiers = useTiers()
  const notice = useNavNotice()
  const list = useRemoteList(() => listSponsors({ tier, active, q: appliedQ, page, page_size: PAGE_SIZE }), [tier, active, appliedQ, page], page, setPage)

  function onSearch(event: FormEvent) {
    event.preventDefault()
    setPage(1)
    setAppliedQ(q.trim())
  }

  return (
    <>
      <p>
        <Link to="/content/sponsors/new" className="tap-link">
          Add sponsor
        </Link>
      </p>
      <SelectField id="sponsor-filter-tier" label="Tier" value={tier} onChange={(v) => { setPage(1); setTier(v) }} options={[{ value: '', label: 'All tiers' }, ...(tiers ?? []).map((t) => ({ value: String(t.id), label: t.name }))]} />
      <SelectField
        id="sponsor-filter-active"
        label="Show"
        value={active}
        onChange={(v) => {
          setPage(1)
          setActive(v as '' | 'true' | 'false')
        }}
        options={[
          { value: '', label: 'All' },
          { value: 'true', label: 'Active only' },
          { value: 'false', label: 'Inactive only' },
        ]}
      />
      <form onSubmit={onSearch} role="search" aria-label="Search sponsors">
        <Field id="sponsor-search" label="Search by name" value={q} onChange={setQ} autoComplete="off" />
        <p>
          <button type="submit">Search</button>
        </p>
      </form>
      <ListStates list={list}>
        {(rows, count) => (
          <>
            {rows.length === 0 ? (
              <Empty>No sponsors match.</Empty>
            ) : (
              <DataTable
                caption="Sponsors"
                rows={rows}
                rowKey={(r) => r.id}
                busy={list.pending}
                columns={[
                  {
                    header: 'Name',
                    cell: (r) => (
                      <Link to={`/content/sponsors/${r.id}`} aria-label={`Edit ${r.name}`}>
                        {r.name}
                      </Link>
                    ),
                  },
                  { header: 'Tier', cell: (r) => r.tier.name },
                  { header: 'Order', cell: (r) => String(r.display_order) },
                  { header: 'Active', cell: (r) => (r.is_active ? 'Yes' : 'No') },
                  { header: 'Logo', cell: (r) => (r.logo === null ? 'No' : 'Yes') },
                ]}
              />
            )}
            <Pagination page={page} pageSize={PAGE_SIZE} count={count} busy={list.pending} onPage={setPage} />
          </>
        )}
      </ListStates>
      <Toast message={notice} />
    </>
  )
}

export function SponsorEditor() {
  const { id } = useParams()
  return (
    <ContentPageShell title={id === 'new' ? 'Add sponsor' : 'Sponsor'}>
      <RecordLoader key={id} idParam={id} noun="sponsor" backTo="/content/sponsors" backLabel="Back to sponsors" get={getSponsor}>
        {(record) => <SponsorForm key={record?.id ?? 'new'} initial={record} />}
      </RecordLoader>
    </ContentPageShell>
  )
}

interface SponsorValues extends Record<string, string | boolean> {
  name: string
  tier_id: string
  website_url: string
  display_order: string
  is_active: boolean
}

const toForm = (s: Sponsor | null): SponsorValues => ({
  name: s?.name ?? '',
  tier_id: s === null ? '' : String(s.tier.id),
  website_url: s?.website_url ?? '',
  display_order: String(s?.display_order ?? 0),
  is_active: s?.is_active ?? false,
})

function SponsorForm({ initial }: { initial: Sponsor | null }) {
  const navigate = useNavigate()
  const tiers = useTiers()
  const notice = useNavNotice()
  const [deleting, setDeleting] = useState(false)
  const editor = useRecordEditor<Sponsor, SponsorValues>({
    record: initial,
    noun: 'sponsor',
    toForm,
    inputs: INPUTS,
    labels: LABELS,
    get: getSponsor,
    create: createSponsor,
    patch: patchSponsor,
    toBody: (f, base) => {
      const errors: Record<string, string> = {}
      const body: Record<string, unknown> = {}
      const name = f.name.trim()
      const url = f.website_url.trim()
      if (name === '') errors.name = 'Enter a name.'
      if (f.tier_id === '') errors.tier_id = 'Choose a tier.'
      if (!WHOLE.test(f.display_order.trim())) errors.display_order = 'Enter a whole number of 0 or more.'
      if (url !== '' && !HTTPS.test(url)) errors.website_url = 'Enter an https:// address.'
      if (base === null) {
        Object.assign(body, { name, tier_id: Number(f.tier_id), display_order: Number(f.display_order.trim()), is_active: f.is_active })
        if (url !== '') body.website_url = url
      } else {
        if (f.name !== base.name) body.name = name
        if (f.tier_id !== base.tier_id) body.tier_id = Number(f.tier_id)
        if (f.website_url !== base.website_url) body.website_url = url === '' ? null : url
        if (f.display_order !== base.display_order) body.display_order = Number(f.display_order.trim())
        if (f.is_active !== base.is_active) body.is_active = f.is_active
      }
      return { body, errors }
    },
    onCreated: (s) => navigate(`/content/sponsors/${s.id}`, { state: { notice: `Added ${s.name}. You can now add a logo.` } }),
  })
  const { form, f, set, errorOf, record } = editor

  return (
    <>
      <Toast message={notice} />
      <form ref={form.formRef} onSubmit={editor.submit} noValidate>
        <Field id="sponsor-name" label="Name" value={f.name} onChange={(v) => set('name', v)} error={errorOf('name')} autoComplete="off" hint="1 to 200 characters, unique ignoring case." />
        <SelectField
          id="sponsor-tier"
          label="Tier"
          value={f.tier_id}
          onChange={(v) => set('tier_id', v)}
          error={errorOf('tier_id')}
          options={[
            { value: '', label: 'Choose a tier' },
            ...(tiers ?? []).map((t) => ({ value: String(t.id), label: t.name })),
            ...(record !== null && !(tiers ?? []).some((t) => t.id === record.tier.id) ? [{ value: String(record.tier.id), label: record.tier.name }] : []),
          ]}
        />
        <Field id="sponsor-website" label="Website" type="url" value={f.website_url} onChange={(v) => set('website_url', v)} error={errorOf('website_url')} autoComplete="off" hint="Optional. An https:// address." />
        <Field id="sponsor-order" label="Display order" value={f.display_order} onChange={(v) => set('display_order', v)} error={errorOf('display_order')} autoComplete="off" inputMode="numeric" hint="0 to 100000. Lower numbers come first." />
        <div className="field">
          <label htmlFor="sponsor-active">
            <input id="sponsor-active" type="checkbox" checked={f.is_active} onChange={(e) => set('is_active', e.target.checked)} aria-invalid={errorOf('is_active') ? true : undefined} /> Active (shown on the public site)
          </label>
          {errorOf('is_active') && <p className="field-error">{errorOf('is_active')}</p>}
        </div>
        <EditorFooter editor={editor} labels={LABELS} reasonId="sponsor-reason" />
        <p>
          <button type="submit" disabled={form.disabled}>
            {record === null ? 'Add sponsor' : 'Save sponsor'}
          </button>
          {record !== null && (
            <>
              {' '}
              <button type="button" className="button-secondary" onClick={() => setDeleting(true)}>
                Delete sponsor
              </button>
            </>
          )}
        </p>
      </form>
      {record === null ? (
        <p className="hint">Save the sponsor first to add a logo.</p>
      ) : (
        <ImagePanel
          field="logo"
          ownerName={record.name}
          image={record.logo}
          version={record.version}
          upload={(file, version, reason) => putImage<{ ok: true; sponsor: Sponsor }>('sponsors', record.id, 'logo', file, version, reason).then((r) => r.sponsor)}
          remove={(version, reason) => deleteImage<{ ok: true; sponsor: Sponsor }>('sponsors', record.id, 'logo', reason === '' ? { version } : { version, reason }).then((r) => r.sponsor)}
          onRecord={editor.adopt}
          onStale={() => void editor.reloadAfterConflict().catch(() => undefined)}
        />
      )}
      {record !== null && (
        <DeleteDialog
          open={deleting}
          title={`Delete ${record.name}`}
          intro={<p>{record.name} and its logo will be deleted. This cannot be undone.</p>}
          onClose={() => setDeleting(false)}
          onDelete={(reason) => deleteSponsor(record.id, { version: record.version, reason })}
          onDone={() => navigate('/content/sponsors', { state: { notice: `Deleted ${record.name}.` } })}
          onStale={() => {
            setDeleting(false)
            void editor.reloadAfterConflict().catch(() => undefined)
          }}
        />
      )}
    </>
  )
}
