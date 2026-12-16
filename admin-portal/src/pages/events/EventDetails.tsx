import { useEffect, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { useLocation } from 'react-router'
import { listCatalog } from '../../api/catalog'
import type { CatalogItem } from '../../api/catalog'
import { getEvent, listEvents, listExhibits, patchEvent } from '../../api/events'
import type { EventRecord, EventPatch, Exhibit } from '../../api/events'
import { ApiError } from '../../api/errors'
import { can } from '../../auth/capabilities'
import { Dialog } from '../../components/Dialog'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { ErrorState, Loading } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { useApiForm } from '../../hooks/useApiForm'
import { toIstIso } from '../permissions/Grants'
import { ConflictNotice } from '../settings/festivalShared'
import { EventScreen, isFrozen, istLocal, loadMessage, rupees, toPaise } from './eventShared'
import type { EventContext } from './eventShared'
import { useDelayedToast } from '../../hooks/useDelayedToast'

// Plan 4.3 section 13, "Event: Details". An Admin edits; an Event Coordinator reads (O-2): the page is
// read-only for them and the server is the real control. Only changed fields are sent, with `version`.
// `description` is Markdown source: it is shown in a textarea and never rendered, so no HTML can run (E-22).

const SLUG = /^[a-z0-9]+(-[a-z0-9]+)*$/
const WHOLE = /^\d+$/
const YEARS = ['1', '2', '3', '4', '5', 'PG']
const MAX_OPTIONS = 30
const MAX_PROGRAMMES = 50
const DESCRIPTION_MAX = 10_000
const FORM_INPUTS = [
  'title', 'slug', 'exhibit_id', 'category_id', 'organising_club', 'description', 'participation_mode', 'min_team_size', 'max_team_size',
  'fee_type', 'fee_amount', 'capacity_limit', 'base_coin_reward', 'winner_coin_reward', 'registration_opens_at', 'registration_closes_at',
  'roster_lock_at', 'requires_sidequest_linkage', 'option_required', 'options', 'eligibility', 'eligibility.participant_types',
  'eligibility.years', 'eligibility.campus_ids', 'eligibility.programmes', 'eligibility.prior_event_ids', 'reason', 'version', 'confirm_slug_change',
  ...Array.from({ length: MAX_OPTIONS }, (_, i) => [`options[${i}].title`, `options[${i}].display_order`, `options[${i}].is_active`]).flat(),
  ...Array.from({ length: MAX_PROGRAMMES }, (_, i) => `eligibility.programmes[${i}]`),
]

const LABELS: Record<string, string> = {
  title: 'Title', slug: 'Slug', exhibit_id: 'Exhibit', category_id: 'Category', organising_club: 'Organising club', description: 'Description',
  participation_mode: 'Participation', min_team_size: 'Minimum team size', max_team_size: 'Maximum team size', fee_type: 'Fee type',
  fee_amount: 'Fee amount', capacity_limit: 'Capacity', base_coin_reward: 'Base coin reward', winner_coin_reward: 'Winner coin reward',
  registration_opens_at: 'Registration opens', registration_closes_at: 'Registration closes', roster_lock_at: 'Roster lock',
  requires_sidequest_linkage: 'SideQuest linkage', option_required: 'Option required', options: 'Options', eligibility: 'Eligibility',
}

interface OptionRow {
  key: number
  id?: number
  title: string
  order: string
  active: boolean
}

interface Form {
  title: string
  slug: string
  exhibit_id: string
  category_id: string
  organising_club: string
  description: string
  participation_mode: 'SOLO' | 'TEAM'
  min_team_size: string
  max_team_size: string
  fee_type: 'FREE' | 'PAID'
  fee_amount: string
  capacity_limit: string
  base_coin_reward: string
  winner_coin_reward: string
  registration_opens_at: string
  registration_closes_at: string
  roster_lock_at: string
  requires_sidequest_linkage: boolean
  option_required: boolean
  options: OptionRow[]
  types: string[]
  anyYear: boolean
  years: string[]
  campus_ids: number[]
  programmes: string
  prior: number[]
}

let optionKey = 0
const num = (n: number | null) => (n === null ? '' : String(n))

export function fromEvent(e: EventRecord): Form {
  return {
    title: e.title,
    slug: e.slug,
    exhibit_id: e.exhibit ? String(e.exhibit.id) : '',
    category_id: e.category ? String(e.category.id) : '',
    organising_club: e.organising_club,
    description: e.description,
    participation_mode: e.participation_mode,
    min_team_size: num(e.min_team_size),
    max_team_size: num(e.max_team_size),
    fee_type: e.fee_type,
    fee_amount: e.fee_type === 'PAID' ? rupees(e.fee_amount) : '',
    capacity_limit: num(e.capacity_limit),
    base_coin_reward: String(e.base_coin_reward),
    winner_coin_reward: String(e.winner_coin_reward),
    registration_opens_at: istLocal(e.registration_opens_at),
    registration_closes_at: istLocal(e.registration_closes_at),
    roster_lock_at: istLocal(e.roster_lock_at),
    requires_sidequest_linkage: e.requires_sidequest_linkage,
    option_required: e.option_required,
    options: e.options.map((o) => ({ key: ++optionKey, ...(o.id !== undefined ? { id: o.id } : {}), title: o.title, order: String(o.display_order), active: o.is_active })),
    types: [...e.eligibility.participant_types],
    anyYear: e.eligibility.years === null,
    years: [...(e.eligibility.years ?? [])],
    campus_ids: [...e.eligibility.campus_ids],
    programmes: (e.eligibility.programmes ?? []).join('\n'),
    prior: [...e.eligibility.prior_event_ids],
  }
}

const normalise = (text: string) => text.trim().replace(/\s+/g, ' ')
const programmeList = (text: string) => text.split('\n').map(normalise).filter((l) => l !== '')
const plainOptions = (rows: OptionRow[]) => JSON.stringify(rows.map(({ id, title, order, active }) => [id ?? null, title, order, active]))
const same = (a: unknown, b: unknown) => (typeof a === 'object' ? JSON.stringify(a) === JSON.stringify(b) : a === b)

/** Which of the form's fields differ between two forms, by the keys of LABELS (for the 409 notice). */
export function differingFields(a: Form, b: Form): string[] {
  const out: string[] = []
  const add = (key: string, differs: boolean) => differs && out.push(key)
  for (const k of ['title', 'slug', 'exhibit_id', 'category_id', 'organising_club', 'description', 'participation_mode', 'min_team_size', 'max_team_size', 'fee_type', 'fee_amount', 'capacity_limit', 'base_coin_reward', 'winner_coin_reward', 'registration_opens_at', 'registration_closes_at', 'roster_lock_at', 'requires_sidequest_linkage', 'option_required'] as const) add(k, a[k] !== b[k])
  add('options', plainOptions(a.options) !== plainOptions(b.options))
  add('eligibility', !same([a.types, a.anyYear, a.years, a.campus_ids, a.programmes, a.prior], [b.types, b.anyYear, b.years, b.campus_ids, b.programmes, b.prior]))
  return out
}

/** Fields the user left alone take the fresh value; edited fields are kept (the Festival screen's rule). */
function rebase(cur: Form, old: Form, fresh: Form): Form {
  const next: Record<string, unknown> = {}
  for (const k of Object.keys(cur) as Array<keyof Form>) {
    const keep = k === 'options' ? plainOptions(cur.options) !== plainOptions(old.options) : !same(cur[k], old[k])
    next[k] = keep ? cur[k] : fresh[k]
  }
  return next as unknown as Form
}

export function EventDetails() {
  return (
    <EventScreen section="Details">
      {(ctx) => <DetailsLoader ctx={ctx} />}
    </EventScreen>
  )
}

interface Support {
  campuses: CatalogItem[]
  categories: CatalogItem[]
  exhibits: Exhibit[]
  events: EventRecord[]
}
type SupportLoad = { kind: 'loading' } | { kind: 'error'; message: string; noAccess: boolean } | { kind: 'ready'; support: Support }

const EMPTY_SUPPORT: Support = { campuses: [], categories: [], exhibits: [], events: [] }

/** An Admin needs the pick lists (campuses, categories, exhibits, events for prerequisites and programme
 *  suggestions); a Coordinator reads only, so no Admin list is requested. */
function DetailsLoader({ ctx }: { ctx: EventContext }) {
  const admin = can(ctx.role, 'MANAGE_EVENTS')
  const [load, setLoad] = useState<SupportLoad>(admin ? { kind: 'loading' } : { kind: 'ready', support: EMPTY_SUPPORT })
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (!admin) return
    let cancelled = false
    setLoad({ kind: 'loading' })
    Promise.all([listCatalog('campus', { page_size: 200 }), listCatalog('category', { page_size: 200 }), listExhibits({ page_size: 200 }), listEvents({ page_size: 200 })])
      .then(([campuses, categories, exhibits, events]) => {
        if (!cancelled) setLoad({ kind: 'ready', support: { campuses: campuses.results, categories: categories.results, exhibits: exhibits.results, events: events.results } })
      })
      .catch((error: unknown) => {
        if (!cancelled) setLoad({ kind: 'error', ...loadMessage(error) })
      })
    return () => {
      cancelled = true
    }
  }, [admin, attempt])
  if (load.kind === 'loading') return <Loading />
  if (load.kind === 'error') return <ErrorState message={load.message} onRetry={load.noAccess ? undefined : () => setAttempt((n) => n + 1)} />
  return <DetailsForm ctx={ctx} support={load.support} />
}

function CheckItem({ id, label, checked, onChange }: { id: string; label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label htmlFor={id}>
      <input id={id} type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} /> {label}
    </label>
  )
}

function Group({ id, legend, error, hint, children }: { id: string; legend: string; error?: string | undefined; hint?: string; children: ReactNode }) {
  return (
    <fieldset id={id} tabIndex={-1} aria-describedby={error ? `${id}-error` : undefined}>
      <legend>{legend}</legend>
      {hint && <p className="hint">{hint}</p>}
      {children}
      {error && (
        <p id={`${id}-error`} role="alert" className="field-error">
          {error}
        </p>
      )}
    </fieldset>
  )
}

function DetailsForm({ ctx, support }: { ctx: EventContext; support: Support }) {
  const { role, setEvent } = ctx
  const admin = can(role, 'MANAGE_EVENTS')
  const [base, setBase] = useState(ctx.event)
  const [f, setF] = useState(() => fromEvent(ctx.event))
  const [reason, setReason] = useState('')
  const [local, setLocal] = useState<Record<string, string>>({})
  const [conflict, setConflict] = useState<{ n: number; keys: string[] } | null>(null)
  const [toast, notify] = useDelayedToast()
  const [confirming, setConfirming] = useState<EventPatch | null>(null)
  const form = useApiForm(FORM_INPUTS)
  const sent = useRef(0)
  const location = useLocation()

  // A readiness link from the Lifecycle screen names the field to focus.
  useEffect(() => {
    const target = (location.state as { focus?: string } | null)?.focus
    if (typeof target === 'string') window.setTimeout(() => document.getElementById(target)?.focus(), 0)
  }, [location.state])

  const archived = base.archived_at !== null
  const frozen = isFrozen(base.state)
  const locked = !admin || archived || frozen
  const lockNote = !admin
    ? 'This page is read-only for an Event Coordinator. Only an Admin edits event details.'
    : archived
      ? 'This event is archived. Restore it on the Lifecycle page to edit it.'
      : frozen
        ? 'Every edit is frozen once an event is finalised.'
        : ''

  const errorOf = (key: string) => local[key] ?? form.fieldErrors[key]
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setF((s) => ({ ...s, [k]: v }))
  const toggle = <T,>(list: T[], v: T, on: boolean) => (on ? [...list, v] : list.filter((x) => x !== v))

  const slugChanged = f.slug !== base.slug
  const askConfirmation = slugChanged && base.first_published_at !== null

  function collect(): { changes: EventPatch | null; errors: Record<string, string> } {
    const b = fromEvent(base)
    const errors: Record<string, string> = {}
    const changes: Record<string, unknown> = {}
    const int = (text: string, key: string, label: string, optional = false): number | null => {
      if (text.trim() === '') {
        if (!optional) errors[key] = `Enter ${label}.`
        return null
      }
      if (!WHOLE.test(text.trim())) {
        errors[key] = 'Enter a whole number of 0 or more.'
        return null
      }
      return Number(text.trim())
    }
    if (f.title.trim() === '') errors.title = 'Enter a title.'
    else if (f.title.trim() !== base.title) changes.title = f.title.trim()
    if (!SLUG.test(f.slug) || f.slug.length > 80) errors.slug = 'Use lower-case letters, digits and single hyphens, up to 80 characters.'
    else if (slugChanged) changes.slug = f.slug
    if (f.exhibit_id !== b.exhibit_id) changes.exhibit_id = f.exhibit_id === '' ? null : Number(f.exhibit_id)
    if (f.category_id !== b.category_id) changes.category_id = f.category_id === '' ? null : Number(f.category_id)
    if (f.organising_club !== b.organising_club) changes.organising_club = f.organising_club
    if (f.description.length > DESCRIPTION_MAX) errors.description = `Use at most ${DESCRIPTION_MAX} characters.`
    else if (f.description !== b.description) changes.description = f.description

    // Participation: mode and sizes travel together, so a TEAM event always has both sizes.
    const team = f.participation_mode === 'TEAM'
    const min = team ? int(f.min_team_size, 'min_team_size', 'a minimum team size') : null
    const max = team ? int(f.max_team_size, 'max_team_size', 'a maximum team size') : null
    if (f.participation_mode !== b.participation_mode || (team && (f.min_team_size !== b.min_team_size || f.max_team_size !== b.max_team_size))) {
      changes.participation_mode = f.participation_mode
      changes.min_team_size = min
      changes.max_team_size = max
    }
    // Fee: type and amount travel together (FREE is 0 paise).
    let paise = 0
    if (f.fee_type === 'PAID') {
      const p = toPaise(f.fee_amount)
      if (p === null || p <= 0) errors.fee_amount = 'Enter an amount in rupees, up to two decimals, more than 0.'
      else paise = p
    }
    if (f.fee_type !== b.fee_type || (f.fee_type === 'PAID' && f.fee_amount !== b.fee_amount)) {
      changes.fee_type = f.fee_type
      changes.fee_amount = paise
    }
    const capacity = int(f.capacity_limit, 'capacity_limit', 'a capacity', true)
    if (f.capacity_limit !== b.capacity_limit) changes.capacity_limit = capacity
    const base_coin = int(f.base_coin_reward, 'base_coin_reward', 'a coin reward')
    if (f.base_coin_reward !== b.base_coin_reward) changes.base_coin_reward = base_coin
    const winner = int(f.winner_coin_reward, 'winner_coin_reward', 'a coin reward')
    if (f.winner_coin_reward !== b.winner_coin_reward) changes.winner_coin_reward = winner
    // Windows. The roster lock and the registration close are independent (SD-106 (3)): no ordering check.
    for (const k of ['registration_opens_at', 'registration_closes_at', 'roster_lock_at'] as const) {
      if (f[k] === b[k]) continue
      if (f[k] === '') changes[k] = null
      else {
        const iso = toIstIso(f[k])
        if (iso === null) errors[k] = 'Enter a valid date and time.'
        else changes[k] = iso
      }
    }
    if (f.requires_sidequest_linkage !== b.requires_sidequest_linkage) changes.requires_sidequest_linkage = f.requires_sidequest_linkage
    if (f.option_required !== b.option_required) changes.option_required = f.option_required
    // Options: the full list when anything changed.
    if (plainOptions(f.options) !== plainOptions(b.options)) {
      const list = f.options.map((o, i) => {
        if (normalise(o.title) === '') errors[`options[${i}].title`] = 'Enter a title.'
        if (!WHOLE.test(o.order.trim())) errors[`options[${i}].display_order`] = 'Enter a whole number of 0 or more.'
        return { ...(o.id !== undefined ? { id: o.id } : {}), title: normalise(o.title), display_order: Number(o.order.trim()), is_active: o.active }
      })
      changes.options = list
    }
    // Eligibility: the full object when anything changed.
    const eligibilityChanged = !same([f.types, f.anyYear, f.years, f.campus_ids, f.programmes, f.prior], [b.types, b.anyYear, b.years, b.campus_ids, b.programmes, b.prior])
    if (eligibilityChanged) {
      if (f.types.length === 0) errors['eligibility.participant_types'] = 'Choose at least one participant type.'
      if (!f.anyYear && f.years.length === 0) errors['eligibility.years'] = 'Choose at least one year, or allow any year.'
      const programmes = programmeList(f.programmes)
      changes.eligibility = {
        participant_types: ['NMIMS', 'EXTERNAL'].filter((t) => f.types.includes(t)),
        years: f.anyYear ? null : YEARS.filter((y) => f.years.includes(y)),
        campus_ids: f.campus_ids,
        programmes: programmes.length === 0 ? null : programmes,
        prior_event_ids: f.prior,
      }
    }
    return { changes: Object.keys(changes).length === 0 ? null : ({ ...changes, version: base.version } as EventPatch), errors }
  }

  /** One PATCH. A 409 reloads the event and says which fields differ; the user's edits are kept. */
  async function submit(body: EventPatch): Promise<void> {
    try {
      const next = await patchEvent(base.id, body)
      setBase(next)
      setEvent(next)
      setF(fromEvent(next))
      setReason('')
      setConfirming(null)
      notify(`Event saved. Now at version ${next.version}.`)
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        try {
          const fresh = await getEvent(base.id)
          sent.current += 1
          const old = fromEvent(base)
          const freshForm = fromEvent(fresh)
          setConflict({ n: sent.current, keys: differingFields(old, freshForm) })
          setBase(fresh)
          setEvent(fresh)
          setF((cur) => rebase(cur, old, freshForm))
          setConfirming(null)
        } catch {
          /* the 409 message below still shows */
        }
      }
      throw error
    }
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    setConflict(null)
    const { changes, errors } = collect()
    setLocal(errors)
    if (Object.keys(errors).length > 0) {
      form.clearErrors()
      window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
      return
    }
    if (changes === null) {
      form.clearErrors()
      form.setFormError('Change at least one field.')
      return
    }
    if (askConfirmation) {
      // FR-API-19: a published slug change needs the Admin's confirmation and a reason.
      form.clearErrors()
      setConfirming(changes)
      return
    }
    const body = reason.trim() === '' ? changes : { ...changes, reason: reason.trim() }
    await form.run(() => submit(body))
  }

  const campusOptions = (() => {
    const known = new Map(support.campuses.map((c) => [c.id, c]))
    const rows = support.campuses.filter((c) => c.is_active || f.campus_ids.includes(c.id)).map((c) => ({ id: c.id, label: c.is_active ? c.name : `${c.name} (inactive)` }))
    for (const id of f.campus_ids) if (!known.has(id)) rows.push({ id, label: `Campus ${id}` })
    return rows
  })()
  const priorOptions = (() => {
    const rows = support.events.filter((e) => e.id !== base.id && (e.archived_at === null || f.prior.includes(e.id))).map((e) => ({ id: e.id, label: `${e.title} (${e.ref})` }))
    for (const id of f.prior) if (!rows.some((r) => r.id === id)) rows.push({ id, label: `Event ${id}` })
    return rows
  })()
  const suggestions = (() => {
    const have = new Set(programmeList(f.programmes).map((p) => p.toLowerCase()))
    const seen = new Map<string, string>()
    for (const e of support.events) for (const p of e.eligibility?.programmes ?? []) if (!have.has(p.toLowerCase())) seen.set(p.toLowerCase(), p)
    return [...seen.values()].sort()
  })()
  const categoryChoices = admin
    ? support.categories.filter((c) => c.is_active || String(c.id) === f.category_id).map((c) => ({ value: String(c.id), label: c.is_active ? c.name : `${c.name} (inactive)` }))
    : base.category
      ? [{ value: String(base.category.id), label: base.category.name }]
      : []
  const exhibitChoices = admin
    ? support.exhibits.filter((x) => x.archived_at === null || String(x.id) === f.exhibit_id).map((x) => ({ value: String(x.id), label: x.archived_at !== null ? `${x.title} (archived)` : x.title }))
    : base.exhibit
      ? [{ value: String(base.exhibit.id), label: base.exhibit.title }]
      : []
  const categoryOptions = [{ value: '', label: 'No category' }, ...categoryChoices]
  const exhibitOptions = [{ value: '', label: 'No exhibit' }, ...exhibitChoices]
  const team = f.participation_mode === 'TEAM'

  return (
    <>
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <p>
        Version {base.version}. {lockNote || 'Only the fields you change are sent, together with the version.'}
      </p>
      <fieldset disabled={locked}>
        <legend>Basics</legend>
        <Field id="ev-title" label="Title" value={f.title} onChange={(v) => set('title', v)} error={errorOf('title')} autoComplete="off" />
        <Field
          id="ev-slug"
          label="Slug"
          value={f.slug}
          onChange={(v) => set('slug', v)}
          error={errorOf('slug')}
          autoComplete="off"
          hint={base.first_published_at !== null ? 'This event has been published: changing the slug asks you to confirm and to give a reason.' : 'Free to change until the event is first published.'}
        />
        <SelectField id="ev-exhibit_id" label="Exhibit" value={f.exhibit_id} onChange={(v) => set('exhibit_id', v)} options={exhibitOptions} error={errorOf('exhibit_id')} />
        <SelectField id="ev-category_id" label="Category" value={f.category_id} onChange={(v) => set('category_id', v)} options={categoryOptions} error={errorOf('category_id')} />
        <Field id="ev-organising_club" label="Organising club" value={f.organising_club} onChange={(v) => set('organising_club', v)} error={errorOf('organising_club')} autoComplete="off" />
        <Field
          id="ev-description"
          label="Description"
          multiline
          rows={8}
          value={f.description}
          onChange={(v) => set('description', v)}
          error={errorOf('description')}
          hint={`Markdown source, not HTML (up to ${DESCRIPTION_MAX.toLocaleString('en-IN')} characters). Public pages render it with raw HTML switched off.`}
        />
        <CheckItem id="ev-requires_sidequest_linkage" label="Linked to SideQuest (needed for a Proctor scope)" checked={f.requires_sidequest_linkage} onChange={(v) => set('requires_sidequest_linkage', v)} />
      </fieldset>

      <fieldset disabled={locked}>
        <legend>Participation</legend>
        <SelectField id="ev-participation_mode" label="Participation" value={f.participation_mode} onChange={(v) => set('participation_mode', v as Form['participation_mode'])} options={[{ value: 'SOLO', label: 'Solo' }, { value: 'TEAM', label: 'Team' }]} error={errorOf('participation_mode')} />
        {team && (
          <>
            <Field id="ev-min_team_size" label="Minimum team size" value={f.min_team_size} onChange={(v) => set('min_team_size', v)} error={errorOf('min_team_size')} inputMode="numeric" autoComplete="off" />
            <Field id="ev-max_team_size" label="Maximum team size" value={f.max_team_size} onChange={(v) => set('max_team_size', v)} error={errorOf('max_team_size')} inputMode="numeric" autoComplete="off" hint="At least 2, at most 100." />
          </>
        )}
      </fieldset>

      <fieldset disabled={locked}>
        <legend>Fee and capacity</legend>
        <SelectField id="ev-fee_type" label="Fee" value={f.fee_type} onChange={(v) => set('fee_type', v as Form['fee_type'])} options={[{ value: 'FREE', label: 'Free' }, { value: 'PAID', label: 'Paid' }]} error={errorOf('fee_type')} />
        {f.fee_type === 'PAID' && <Field id="ev-fee_amount" label="Fee amount (rupees)" value={f.fee_amount} onChange={(v) => set('fee_amount', v)} error={errorOf('fee_amount')} autoComplete="off" hint="For example 200 or 199.50. It is stored in paise." />}
        <Field
          id="ev-capacity_limit"
          label="Capacity"
          value={f.capacity_limit}
          onChange={(v) => set('capacity_limit', v)}
          error={errorOf('capacity_limit')}
          inputMode="numeric"
          autoComplete="off"
          hint={`Leave empty for no limit. ${base.places_taken} taken and ${base.places_reserved} reserved: the limit cannot go below that. To stop sign-ups, close registration.`}
        />
      </fieldset>

      <fieldset disabled={locked}>
        <legend>Coins</legend>
        <Field id="ev-base_coin_reward" label="Base coin reward" value={f.base_coin_reward} onChange={(v) => set('base_coin_reward', v)} error={errorOf('base_coin_reward')} inputMode="numeric" autoComplete="off" />
        <Field id="ev-winner_coin_reward" label="Winner coin reward" value={f.winner_coin_reward} onChange={(v) => set('winner_coin_reward', v)} error={errorOf('winner_coin_reward')} inputMode="numeric" autoComplete="off" />
      </fieldset>

      <fieldset disabled={locked}>
        <legend>Windows</legend>
        <p className="hint">Indian Standard Time (UTC+05:30). The roster lock and the registration close are independent: either may come first.</p>
        <Field id="ev-registration_opens_at" label="Registration opens" type="datetime-local" value={f.registration_opens_at} onChange={(v) => set('registration_opens_at', v)} error={errorOf('registration_opens_at')} />
        <Field id="ev-registration_closes_at" label="Registration closes" type="datetime-local" value={f.registration_closes_at} onChange={(v) => set('registration_closes_at', v)} error={errorOf('registration_closes_at')} />
        <Field id="ev-roster_lock_at" label="Roster lock" type="datetime-local" value={f.roster_lock_at} onChange={(v) => set('roster_lock_at', v)} error={errorOf('roster_lock_at')} hint="Needed for a team event before registration can open." />
      </fieldset>

      <fieldset id="ev-options" tabIndex={-1} disabled={locked}>
        <legend>Options</legend>
        <p className="hint">Sub-activities a participant may choose between. Up to {MAX_OPTIONS}.</p>
        {errorOf('options') && <p role="alert" className="field-error">{errorOf('options')}</p>}
        <CheckItem id="ev-option_required" label="A participant must choose an option" checked={f.option_required} onChange={(v) => set('option_required', v)} />
        {errorOf('option_required') && <p role="alert" className="field-error">{errorOf('option_required')}</p>}
        {f.options.length === 0 && <p>No options.</p>}
        {f.options.map((o, i) => {
          const patch = (p: Partial<OptionRow>) => setF((s) => ({ ...s, options: s.options.map((x) => (x.key === o.key ? { ...x, ...p } : x)) }))
          return (
            <div key={o.key} role="group" aria-label={`Option ${i + 1}`} className="field-group">
              <Field id={`ev-options-${i}-title`} label={`Option ${i + 1} title`} value={o.title} onChange={(v) => patch({ title: v })} error={errorOf(`options[${i}].title`)} autoComplete="off" />
              <Field id={`ev-options-${i}-display_order`} label={`Option ${i + 1} order`} value={o.order} onChange={(v) => patch({ order: v })} error={errorOf(`options[${i}].display_order`)} inputMode="numeric" autoComplete="off" />
              <CheckItem id={`ev-options-${i}-is_active`} label={`Option ${i + 1} is active`} checked={o.active} onChange={(v) => patch({ active: v })} />
              {o.id === undefined || base.first_published_at === null ? (
                <button type="button" className="button-secondary" onClick={() => setF((s) => ({ ...s, options: s.options.filter((x) => x.key !== o.key) }))}>
                  Remove option {i + 1}
                </button>
              ) : (
                <p className="hint">A published event&rsquo;s option is deactivated, not removed.</p>
              )}
            </div>
          )
        })}
        <p>
          <button type="button" className="button-secondary" disabled={f.options.length >= MAX_OPTIONS} onClick={() => setF((s) => ({ ...s, options: [...s.options, { key: ++optionKey, title: '', order: String(s.options.length), active: true }] }))}>
            Add option
          </button>
        </p>
      </fieldset>

      <fieldset disabled={locked}>
        <legend>Eligibility</legend>
        <p className="hint">Every restriction must be met. A campus restriction means NMIMS students only.</p>
        <Group id="ev-eligibility-participant_types" legend="Participant types" error={errorOf('eligibility.participant_types')}>
          <CheckItem id="ev-type-nmims" label="NMIMS students" checked={f.types.includes('NMIMS')} onChange={(v) => set('types', toggle(f.types, 'NMIMS', v))} />
          <CheckItem id="ev-type-external" label="External participants" checked={f.types.includes('EXTERNAL')} onChange={(v) => set('types', toggle(f.types, 'EXTERNAL', v))} />
        </Group>
        <Group id="ev-eligibility-years" legend="Years of study" error={errorOf('eligibility.years')}>
          <CheckItem id="ev-year-any" label="Any year" checked={f.anyYear} onChange={(v) => set('anyYear', v)} />
          {!f.anyYear &&
            YEARS.map((y) => <CheckItem key={y} id={`ev-year-${y}`} label={y === 'PG' ? 'Postgraduate' : `Year ${y}`} checked={f.years.includes(y)} onChange={(v) => set('years', toggle(f.years, y, v))} />)}
        </Group>
        <Group id="ev-eligibility-campus_ids" legend="Campuses" error={errorOf('eligibility.campus_ids')} hint="Leave all unticked for any campus.">
          {campusOptions.length === 0 && <p>{admin ? 'No campuses.' : f.campus_ids.length === 0 ? 'Any campus.' : `Restricted to campus ids ${f.campus_ids.join(', ')}.`}</p>}
          {campusOptions.map((c) => (
            <CheckItem key={c.id} id={`ev-campus-${c.id}`} label={c.label} checked={f.campus_ids.includes(c.id)} onChange={(v) => set('campus_ids', toggle(f.campus_ids, c.id, v))} />
          ))}
        </Group>
        <Field
          id="ev-eligibility-programmes"
          label="Programmes (one per line)"
          multiline
          value={f.programmes}
          onChange={(v) => set('programmes', v)}
          error={errorOf('eligibility.programmes') ?? Object.entries(form.fieldErrors).find(([k]) => k.startsWith('eligibility.programmes['))?.[1]}
          hint="Leave empty for any programme. Matching ignores case and extra spaces."
        />
        {!locked && suggestions.length > 0 && (
          <p>
            Programmes in use:{' '}
            {suggestions.map((s) => (
              <button key={s} type="button" className="button-secondary" onClick={() => set('programmes', f.programmes.trim() === '' ? s : `${f.programmes.replace(/\s+$/, '')}\n${s}`)}>
                Add {s}
              </button>
            ))}
          </p>
        )}
        <Group id="ev-eligibility-prior_event_ids" legend="Prerequisite events" error={errorOf('eligibility.prior_event_ids')} hint="A participant must hold a confirmed registration in every ticked event (up to 10).">
          {priorOptions.length === 0 && <p>{admin ? 'No other events.' : f.prior.length === 0 ? 'None.' : `Requires events ${f.prior.join(', ')}.`}</p>}
          {priorOptions.map((p) => (
            <CheckItem key={p.id} id={`ev-prior-${p.id}`} label={p.label} checked={f.prior.includes(p.id)} onChange={(v) => set('prior', toggle(f.prior, p.id, v))} />
          ))}
        </Group>
        {errorOf('eligibility') && <p role="alert" className="field-error">{errorOf('eligibility')}</p>}
      </fieldset>

      {!locked && (
        <>
          <ReasonField id="ev-reason" label="Reason (optional)" value={reason} onChange={setReason} error={errorOf('reason')} lead="Optional for routine edits. It is recorded in the audit log." />
          {conflict && <ConflictNotice key={conflict.n} keys={conflict.keys} labels={LABELS} />}
          {!conflict && <FormError message={form.formError ?? form.fieldErrors.version ?? form.fieldErrors.confirm_slug_change ?? null} />}
          <RetryAfter message={form.retry.message} wait={form.retry.wait} />
          <Toast message={toast} />
          <p>
            <button type="submit" disabled={form.disabled}>
              Save event
            </button>
          </p>
        </>
      )}
    </form>
    <Dialog open={confirming !== null} title="Change a published slug?" onClose={() => setConfirming(null)}>
      {confirming !== null && (
        <SlugConfirmation
          from={base.slug}
          to={f.slug}
          initialReason={reason}
          onCancel={() => setConfirming(null)}
          onConfirm={(why) => submit({ ...confirming, confirm_slug_change: true, reason: why })}
        />
      )}
    </Dialog>
    </>
  )
}

/** FR-API-19: the Admin confirmation, with the warning and a required reason. */
function SlugConfirmation({ from, to, initialReason, onCancel, onConfirm }: { from: string; to: string; initialReason: string; onCancel: () => void; onConfirm: (reason: string) => Promise<void> }) {
  const form = useApiForm(['reason', 'slug', 'confirm_slug_change'])
  const [reason, setReason] = useState(initialReason)
  const [local, setLocal] = useState('')

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (reason.trim() === '') {
      setLocal('A reason is required.')
      form.clearErrors()
      window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
      return
    }
    setLocal('')
    await form.run(() => onConfirm(reason.trim()))
  }

  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <p role="note" className="form-error">
        This event has been published. Changing its slug from <strong>{from}</strong> to <strong>{to}</strong> changes its public address. Team A&rsquo;s pages join editorial content by slug, so the content and links
        that use the old slug can stop matching. The old slug stays reserved: no other event can take it.
      </p>
      <ReasonField id="ev-slug-reason" value={reason} onChange={setReason} error={local || form.fieldErrors.reason} lead="Required. It is recorded in the audit log." />
      <FormError message={form.formError ?? form.fieldErrors.slug ?? form.fieldErrors.confirm_slug_change ?? null} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>
          Change the slug
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onCancel}>
          Cancel
        </button>
      </p>
    </form>
  )
}
