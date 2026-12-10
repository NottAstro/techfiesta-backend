import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { createSpeaker, deleteImage, deleteSpeaker, getSpeaker, listSpeakers, patchSpeaker, putImage, SPEAKER_KINDS } from '../../api/content'
import type { Speaker, SpeakerKind } from '../../api/content'
import { listEvents } from '../../api/events'
import type { EventRecord } from '../../api/events'
import { DataTable } from '../../components/DataTable'
import { Field, SelectField } from '../../components/Field'
import { Pagination } from '../../components/Pagination'
import { Empty } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { istLocal } from '../events/eventShared'
import { toIstIso } from '../permissions/Grants'
import { ContentPageShell, DeleteDialog, EditorFooter, ImagePanel, ListStates, MARKDOWN_NOTE, RecordLoader, SPEAKER_CONSENT, useNavNotice, useRecordEditor, useRemoteList, WHOLE } from './contentShared'

// Slice 4.2a plan section 13: speakers and judges. The biography is Markdown source shown in a textarea: it is
// never rendered, so no markup in it can run. An Admin reminder about consent sits beside the Active toggle (SD-112).

const PAGE_SIZE = 25
const KIND_LABEL: Record<string, string> = Object.fromEntries(SPEAKER_KINDS.map((k) => [k.value, k.label]))
const LABELS: Record<string, string> = {
  kind: 'Kind',
  name: 'Name',
  title: 'Title',
  organisation: 'Organisation',
  biography: 'Biography',
  event_id: 'Event',
  session_title: 'Session title',
  session_time: 'Session time',
  display_order: 'Display order',
  is_active: 'Active',
}
const INPUTS = Object.keys(LABELS)

export function SpeakerList() {
  return (
    <ContentPageShell title="Speakers and judges">
      <Listing />
    </ContentPageShell>
  )
}

function Listing() {
  const [page, setPage] = useState(1)
  const [kind, setKind] = useState('')
  const [active, setActive] = useState<'' | 'true' | 'false'>('')
  const [q, setQ] = useState('')
  const [appliedQ, setAppliedQ] = useState('')
  const notice = useNavNotice()
  const list = useRemoteList(() => listSpeakers({ kind, active, q: appliedQ, page, page_size: PAGE_SIZE }), [kind, active, appliedQ, page], page, setPage)

  function onSearch(event: FormEvent) {
    event.preventDefault()
    setPage(1)
    setAppliedQ(q.trim())
  }

  return (
    <>
      <p>
        <Link to="/content/speakers/new" className="tap-link">
          Add speaker or judge
        </Link>
      </p>
      <SelectField id="speaker-filter-kind" label="Kind" value={kind} onChange={(v) => { setPage(1); setKind(v) }} options={[{ value: '', label: 'Speakers and judges' }, ...SPEAKER_KINDS.map((k) => ({ value: k.value, label: k.label }))]} />
      <SelectField
        id="speaker-filter-active"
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
      <form onSubmit={onSearch} role="search" aria-label="Search speakers">
        <Field id="speaker-search" label="Search by name" value={q} onChange={setQ} autoComplete="off" />
        <p>
          <button type="submit">Search</button>
        </p>
      </form>
      <ListStates list={list}>
        {(rows, count) => (
          <>
            {rows.length === 0 ? (
              <Empty>No speakers or judges match.</Empty>
            ) : (
              <DataTable
                caption="Speakers and judges"
                rows={rows}
                rowKey={(r) => r.id}
                busy={list.pending}
                columns={[
                  {
                    header: 'Name',
                    cell: (r) => (
                      <Link to={`/content/speakers/${r.id}`} aria-label={`Edit ${r.name}`}>
                        {r.name}
                      </Link>
                    ),
                  },
                  { header: 'Kind', cell: (r) => KIND_LABEL[r.kind] ?? r.kind },
                  { header: 'Event', cell: (r) => (r.event === null ? '—' : r.event.title) },
                  { header: 'Order', cell: (r) => String(r.display_order) },
                  { header: 'Active', cell: (r) => (r.is_active ? 'Yes' : 'No') },
                  { header: 'Photo', cell: (r) => (r.photo === null ? 'No' : 'Yes') },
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

export function SpeakerEditor() {
  const { id } = useParams()
  return (
    <ContentPageShell title={id === 'new' ? 'Add speaker or judge' : 'Speaker or judge'}>
      <RecordLoader key={id} idParam={id} noun="speaker" backTo="/content/speakers" backLabel="Back to speakers and judges" get={getSpeaker}>
        {(record) => <SpeakerForm key={record?.id ?? 'new'} initial={record} />}
      </RecordLoader>
    </ContentPageShell>
  )
}

interface SpeakerValues extends Record<string, string | boolean> {
  kind: string
  name: string
  title: string
  organisation: string
  biography: string
  event_id: string
  session_title: string
  session_time: string
  display_order: string
  is_active: boolean
}

const toForm = (s: Speaker | null): SpeakerValues => ({
  kind: s?.kind ?? 'SPEAKER',
  name: s?.name ?? '',
  title: s?.title ?? '',
  organisation: s?.organisation ?? '',
  biography: s?.biography ?? '',
  event_id: s?.event == null ? '' : String(s.event.id),
  session_title: s?.session_title ?? '',
  session_time: istLocal(s?.session_time ?? null),
  display_order: String(s?.display_order ?? 0),
  is_active: s?.is_active ?? false,
})

/** The events an Admin may link: the not-archived ones, plus the one already linked (kept if archived later). */
function useEvents(): { events: EventRecord[]; failed: boolean } {
  const [state, setState] = useState<{ events: EventRecord[]; failed: boolean }>({ events: [], failed: false })
  useEffect(() => {
    let cancelled = false
    listEvents({ page_size: 200 })
      .then((r) => {
        if (!cancelled) setState({ events: r.results, failed: false })
      })
      .catch(() => {
        if (!cancelled) setState({ events: [], failed: true })
      })
    return () => {
      cancelled = true
    }
  }, [])
  return state
}

const TEXT_FIELDS = ['title', 'organisation', 'biography', 'session_title'] as const

function SpeakerForm({ initial }: { initial: Speaker | null }) {
  const navigate = useNavigate()
  const { events, failed } = useEvents()
  const notice = useNavNotice()
  const [deleting, setDeleting] = useState(false)
  const editor = useRecordEditor<Speaker, SpeakerValues>({
    record: initial,
    noun: 'speaker',
    toForm,
    inputs: INPUTS,
    labels: LABELS,
    get: getSpeaker,
    create: createSpeaker,
    patch: patchSpeaker,
    toBody: (f, base) => {
      const errors: Record<string, string> = {}
      const body: Record<string, unknown> = {}
      const name = f.name.trim()
      if (name === '') errors.name = 'Enter a name.'
      if (!WHOLE.test(f.display_order.trim())) errors.display_order = 'Enter a whole number of 0 or more.'
      let time: string | null = null
      if (f.session_time !== '') {
        time = toIstIso(f.session_time)
        if (time === null) errors.session_time = 'Enter a valid date and time.'
      }
      const put = (key: string, value: unknown, changed: boolean, emptyOnCreate: boolean) => {
        if (base === null ? !emptyOnCreate : changed) body[key] = value
      }
      put('kind', f.kind as SpeakerKind, base === null || f.kind !== base.kind, false)
      put('name', name, base === null || f.name !== base.name, false)
      for (const key of TEXT_FIELDS) put(key, f[key], base === null || f[key] !== base[key], f[key].trim() === '')
      put('event_id', f.event_id === '' ? null : Number(f.event_id), base === null || f.event_id !== base.event_id, f.event_id === '')
      put('session_time', time, base === null || f.session_time !== base.session_time, f.session_time === '')
      put('display_order', Number(f.display_order.trim()), base === null || f.display_order !== base.display_order, false)
      put('is_active', f.is_active, base === null || f.is_active !== base.is_active, false)
      return { body, errors }
    },
    onCreated: (s) => navigate(`/content/speakers/${s.id}`, { state: { notice: `Added ${s.name}. You can now add a photo.` } }),
  })
  const { form, f, set, errorOf, record } = editor

  const linked = record?.event ?? null
  const options = [
    { value: '', label: 'No event' },
    ...events.filter((e) => e.archived_at === null).map((e) => ({ value: String(e.id), label: e.title })),
    ...(linked !== null && !events.some((e) => e.id === linked.id && e.archived_at === null) ? [{ value: String(linked.id), label: `${linked.title}${linked.archived ? ' (archived)' : ''}` }] : []),
  ]

  return (
    <>
      <Toast message={notice} />
      <form ref={form.formRef} onSubmit={editor.submit} noValidate>
        <SelectField id="speaker-kind" label="Kind" value={f.kind} onChange={(v) => set('kind', v)} error={errorOf('kind')} options={SPEAKER_KINDS.map((k) => ({ value: k.value, label: k.label }))} />
        <Field id="speaker-name" label="Name" value={f.name} onChange={(v) => set('name', v)} error={errorOf('name')} autoComplete="off" hint="1 to 200 characters." />
        <Field id="speaker-title" label="Title" value={f.title} onChange={(v) => set('title', v)} error={errorOf('title')} autoComplete="off" hint="Optional, up to 200 characters." />
        <Field id="speaker-organisation" label="Organisation" value={f.organisation} onChange={(v) => set('organisation', v)} error={errorOf('organisation')} autoComplete="off" hint="Optional, up to 200 characters." />
        <Field id="speaker-biography" label="Biography" multiline rows={8} value={f.biography} onChange={(v) => set('biography', v)} error={errorOf('biography')} hint={`Optional, up to 5,000 characters. ${MARKDOWN_NOTE}`} />
        <SelectField id="speaker-event" label="Event" value={f.event_id} onChange={(v) => set('event_id', v)} error={errorOf('event_id')} options={options} />
        {failed && <p className="hint">The event list could not be loaded.</p>}
        <Field id="speaker-session-title" label="Session title" value={f.session_title} onChange={(v) => set('session_title', v)} error={errorOf('session_title')} autoComplete="off" hint="Optional, up to 200 characters." />
        <Field id="speaker-session-time" label="Session time" type="datetime-local" value={f.session_time} onChange={(v) => set('session_time', v)} error={errorOf('session_time')} hint="Indian Standard Time (UTC+05:30)." />
        <Field id="speaker-order" label="Display order" value={f.display_order} onChange={(v) => set('display_order', v)} error={errorOf('display_order')} autoComplete="off" inputMode="numeric" hint="0 to 100000. Lower numbers come first." />
        <div className="field">
          <label htmlFor="speaker-active">
            <input id="speaker-active" type="checkbox" checked={f.is_active} onChange={(e) => set('is_active', e.target.checked)} aria-invalid={errorOf('is_active') ? true : undefined} aria-describedby="speaker-consent" /> Active (shown on the public site)
          </label>
          <p id="speaker-consent" className="hint" role="note">
            {SPEAKER_CONSENT}
          </p>
          {errorOf('is_active') && <p className="field-error">{errorOf('is_active')}</p>}
        </div>
        <EditorFooter editor={editor} labels={LABELS} reasonId="speaker-reason" />
        <p>
          <button type="submit" disabled={form.disabled}>
            {record === null ? 'Add' : 'Save'}
          </button>
          {record !== null && (
            <>
              {' '}
              <button type="button" className="button-secondary" onClick={() => setDeleting(true)}>
                Delete
              </button>
            </>
          )}
        </p>
      </form>
      {record === null ? (
        <p className="hint">Save the speaker first to add a photo.</p>
      ) : (
        <ImagePanel
          field="photo"
          ownerName={record.name}
          image={record.photo}
          version={record.version}
          upload={(file, version, reason) => putImage<{ ok: true; speaker: Speaker }>('speakers', record.id, 'photo', file, version, reason).then((r) => r.speaker)}
          remove={(version, reason) => deleteImage<{ ok: true; speaker: Speaker }>('speakers', record.id, 'photo', reason === '' ? { version } : { version, reason }).then((r) => r.speaker)}
          onRecord={editor.adopt}
          onStale={() => void editor.reloadAfterConflict().catch(() => undefined)}
        />
      )}
      {record !== null && (
        <DeleteDialog
          open={deleting}
          title={`Delete ${record.name}`}
          intro={<p>{record.name}, the biography and the photo will be deleted. This cannot be undone.</p>}
          onClose={() => setDeleting(false)}
          onDelete={(reason) => deleteSpeaker(record.id, { version: record.version, reason })}
          onDone={() => navigate('/content/speakers', { state: { notice: `Deleted ${record.name}.` } })}
          onStale={() => {
            setDeleting(false)
            void editor.reloadAfterConflict().catch(() => undefined)
          }}
        />
      )}
    </>
  )
}
