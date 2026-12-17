import { useState } from 'react'
import type { FormEvent } from 'react'
import * as sq from '../../api/sidequest'
import { listEvents } from '../../api/events'
import { can } from '../../auth/capabilities'
import { DataTable } from '../../components/DataTable'
import { Dialog } from '../../components/Dialog'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import type { Role } from '../../api/types'
import { useLoad } from '../../hooks/useLoad'
import { nullableWhole, useAction, whole } from './shared'
import { TierEditForm } from './TierEdit'

// Slice 4.8a (plan A.8): SideQuest setup, for an Admin, a SideQuest Manager and an Event Coordinator holding
// SIDEQUEST_MANAGE. Reward values and thresholds are read-only to everyone but an Admin (SQB-3). The 09:00 to 17:00
// times are a pre-fill only, never a stored default (SQ-4): no window row means the lab is closed that day.

const TABS = ['Activities and tiers', 'Terminals', 'Days and windows', 'Limits', 'Sessions', 'Handles', 'Settings'] as const
type Tab = (typeof TABS)[number]

export function Setup() {
  return <NavGate path="/sidequest">{(role) => <Tabs role={role} />}</NavGate>
}

function Tabs({ role }: { role: Role }) {
  const [tab, setTab] = useState<Tab>('Activities and tiers')
  if (!can(role, 'CONFIGURE_SIDEQUEST')) {
    return (
      <>
        <PageHeading>SideQuest setup</PageHeading>
        <p>You do not have access to this page.</p>
      </>
    )
  }
  const admin = role === 'ADMIN'
  return (
    <>
      <PageHeading>SideQuest setup</PageHeading>
      <div role="tablist" aria-label="Setup sections">
        {TABS.map((t) => (
          <button key={t} role="tab" type="button" aria-selected={tab === t} onClick={() => setTab(t)}>
            {t}
          </button>
        ))}
      </div>
      <div role="tabpanel" aria-label={tab}>
        {tab === 'Activities and tiers' && <ActivitiesTiers admin={admin} />}
        {tab === 'Terminals' && <Terminals />}
        {tab === 'Days and windows' && <Windows />}
        {tab === 'Limits' && <Limits admin={admin} />}
        {tab === 'Sessions' && <Sessions />}
        {tab === 'Handles' && <Handles />}
        {tab === 'Settings' && <Settings admin={admin} />}
      </div>
    </>
  )
}

function Loaded<T>({ state, reload, children }: { state: ReturnType<typeof useLoad<T>>['state']; reload: () => void; children: (data: T) => React.ReactNode }) {
  if (state.kind === 'loading') return <Loading />
  if (state.kind === 'error') return <ErrorState message={state.message} onRetry={state.noAccess ? undefined : reload} />
  return <>{children(state.data)}</>
}

function ActivitiesTiers({ admin }: { admin: boolean }) {
  const acts = useLoad(sq.listActivities, [])
  const tiers = useLoad(sq.listTiers, [])
  const events = useLoad(() => listEvents({ page: 1, page_size: 100 }), [])
  const [title, setTitle] = useState('Typing Quest')
  const [eventId, setEventId] = useState('')
  const [code, setCode] = useState('')
  const [label, setLabel] = useState('')
  const [actId, setActId] = useState('')
  const [reward, setReward] = useState('')
  const [editing, setEditing] = useState<sq.Tier | null>(null)
  const a = useAction()
  const t = useAction()
  const eventOptions = events.state.kind === 'ready' ? events.state.data.results.filter((e) => e.requires_sidequest_linkage) : []

  return (
    <>
      <h2>Activities</h2>
      <Loaded state={acts.state} reload={() => acts.reload({ quiet: false })}>
        {(rows) =>
          rows.length === 0 ? (
            <Empty>No activity yet.</Empty>
          ) : (
            <DataTable<sq.Activity>
              caption="SideQuest activities"
              rowKey={(r) => r.id}
              rows={rows}
              columns={[
                { header: 'Title', cell: (r) => r.title },
                { header: 'Type', cell: (r) => r.quest_type },
                { header: 'Event', cell: (r) => r.event_ref },
                { header: 'Active', cell: (r) => (r.active ? 'Yes' : 'No') },
              ]}
            />
          )
        }
      </Loaded>
      <form
        aria-label="Add the Typing activity"
        onSubmit={(e: FormEvent) => {
          e.preventDefault()
          void a.run(async () => {
            await sq.createActivity({ quest_type: 'TYPING', event_id: Number(eventId), title })
            acts.reload()
          })
        }}
      >
        <Field id="sq-act-title" label="Title" value={title} onChange={setTitle} />
        <SelectField id="sq-act-event" label="SideQuest event" value={eventId} onChange={setEventId} options={[{ value: '', label: 'Choose an event' }, ...eventOptions.map((e) => ({ value: String(e.id), label: `${e.title} (${e.ref})` }))]} />
        <FormError message={a.error} />
        <button type="submit" disabled={a.busy || eventId === ''}>Add activity</button>
      </form>
      <h2>Tiers</h2>
      <Loaded state={tiers.state} reload={() => tiers.reload({ quiet: false })}>
        {(rows) =>
          rows.length === 0 ? (
            <Empty>No tier yet.</Empty>
          ) : (
            <DataTable<sq.Tier>
              caption="Difficulty tiers"
              rowKey={(r) => r.id}
              rows={rows}
              columns={[
                { header: 'Code', cell: (r) => r.code },
                { header: 'Label', cell: (r) => r.label },
                { header: 'Reward coins', cell: (r) => r.reward_coins },
                { header: 'Daily limit', cell: (r) => r.daily_limit ?? 'None' },
                { header: 'Thresholds', cell: (r) => [r.min_score, r.min_speed, r.min_accuracy].some((x) => x !== null) ? 'Set' : 'None' },
                { header: 'Active', cell: (r) => (r.active ? 'Yes' : 'No') },
                ...(admin
                  ? [{ header: 'Action', cell: (r: sq.Tier) => <button type="button" className="button-secondary" aria-label={`Edit tier ${r.code}`} onClick={() => setEditing(r)}>Edit</button> }]
                  : []),
              ]}
            />
          )
        }
      </Loaded>
      <Dialog open={editing !== null} title={editing === null ? '' : `Edit tier ${editing.label}`} onClose={() => setEditing(null)} dismissOnBackdrop={false}>
        {editing !== null && (
          <TierEditForm
            key={`${editing.id}-${editing.version}`}
            tier={editing}
            onCancel={() => setEditing(null)}
            onSaved={() => {
              setEditing(null)
              tiers.reload()
            }}
          />
        )}
      </Dialog>
      <form
        aria-label="Add a tier"
        onSubmit={(e: FormEvent) => {
          e.preventDefault()
          void t.run(async () => {
            const body: Record<string, unknown> = { activity_id: Number(actId), code: code.trim().toUpperCase(), label }
            if (admin && reward.trim() !== '') body.reward_coins = whole(reward)
            await sq.createTier(body)
            tiers.reload()
          })
        }}
      >
        <SelectField id="sq-tier-act" label="Activity" value={actId} onChange={setActId} options={[{ value: '', label: 'Choose an activity' }, ...(acts.state.kind === 'ready' ? acts.state.data.map((x) => ({ value: String(x.id), label: x.title })) : [])]} />
        <Field id="sq-tier-code" label="Code" value={code} onChange={setCode} hint="Capital letters, for example EASY." />
        <Field id="sq-tier-label" label="Label" value={label} onChange={setLabel} />
        {admin ? (
          <Field id="sq-tier-reward" label="Reward coins" value={reward} onChange={setReward} inputMode="numeric" />
        ) : (
          <p className="hint">The reward and thresholds are set by an Admin. A new tier starts at 0.</p>
        )}
        <FormError message={t.error} />
        <button type="submit" disabled={t.busy || actId === '' || code.trim() === '' || label.trim() === ''}>Add tier</button>
      </form>
    </>
  )
}

function Terminals() {
  const load = useLoad(sq.listTerminals, [])
  const [code, setCode] = useState('')
  const [label, setLabel] = useState('')
  const act = useAction()
  return (
    <>
      <Loaded state={load.state} reload={() => load.reload({ quiet: false })}>
        {(rows) =>
          rows.length === 0 ? (
            <Empty>No terminal yet.</Empty>
          ) : (
            <DataTable<sq.Terminal>
              caption="Lab terminals"
              rowKey={(r) => r.id}
              rows={rows}
              columns={[
                { header: 'Code', cell: (r) => r.code },
                { header: 'Label', cell: (r) => r.label },
                { header: 'State', cell: (r) => (r.status === 'OUT_OF_SERVICE' ? 'Out of service' : r.occupied ? 'In use' : 'Available') },
                {
                  header: 'Action',
                  cell: (r) => (
                    <button type="button" disabled={act.busy} onClick={() => void act.run(async () => { await sq.patchTerminal(r.id, { version: r.version, status: r.status === 'AVAILABLE' ? 'OUT_OF_SERVICE' : 'AVAILABLE' }); load.reload() })}>
                      {r.status === 'AVAILABLE' ? 'Take out of service' : 'Return to service'}
                    </button>
                  ),
                },
              ]}
            />
          )
        }
      </Loaded>
      <form aria-label="Add a terminal" onSubmit={(e: FormEvent) => { e.preventDefault(); void act.run(async () => { await sq.createTerminal({ code: code.trim(), label }); setCode(''); setLabel(''); load.reload() }) }}>
        <Field id="sq-term-code" label="Terminal code" value={code} onChange={setCode} hint="For example LAB-A-07." />
        <Field id="sq-term-label" label="Label (optional)" value={label} onChange={setLabel} />
        <FormError message={act.error} />
        <button type="submit" disabled={act.busy || code.trim() === ''}>Add terminal</button>
      </form>
    </>
  )
}

function Windows() {
  const load = useLoad(sq.listWindows, [])
  const [day, setDay] = useState('')
  const [opens, setOpens] = useState('09:00')
  const [closes, setCloses] = useState('17:00')
  const act = useAction()
  const known = load.state.kind === 'ready' ? load.state.data.find((w) => String(w.day_number) === day) : undefined
  return (
    <>
      <p className="hint">A day with no window is closed: nobody can start an attempt. 09:00 and 17:00 are only suggestions to start from.</p>
      <Loaded state={load.state} reload={() => load.reload({ quiet: false })}>
        {(rows) =>
          rows.length === 0 ? (
            <Empty>No operating window yet: the lab is closed on every day.</Empty>
          ) : (
            <DataTable<sq.DayWindow> caption="Operating windows (Asia/Kolkata)" rowKey={(r) => r.day_number} rows={rows} columns={[
              { header: 'Day', cell: (r) => r.day_number },
              { header: 'Opens', cell: (r) => r.opens_local },
              { header: 'Closes', cell: (r) => r.closes_local },
            ]} />
          )
        }
      </Loaded>
      <form aria-label="Set a window" onSubmit={(e: FormEvent) => { e.preventDefault(); void act.run(async () => { const body: { opens_local: string; closes_local: string; version?: number } = { opens_local: opens, closes_local: closes }; if (known) body.version = known.version; await sq.putWindow(Number(day), body); load.reload() }) }}>
        <Field id="sq-win-day" label="Festival day number" value={day} onChange={setDay} inputMode="numeric" />
        <Field id="sq-win-open" label="Opens (HH:MM)" value={opens} onChange={setOpens} />
        <Field id="sq-win-close" label="Closes (HH:MM)" value={closes} onChange={setCloses} />
        <FormError message={act.error} />
        <button type="submit" disabled={act.busy || day.trim() === ''}>Save window</button>
      </form>
    </>
  )
}

function Limits({ admin }: { admin: boolean }) {
  const rules = useLoad(sq.listLimits, [])
  const [dimension, setDimension] = useState<sq.Dimension>('DAY')
  const [day, setDay] = useState('')
  const [activityId, setActivityId] = useState('')
  const [tierId, setTierId] = useState('')
  const [limit, setLimit] = useState('')
  const [reason, setReason] = useState('')
  const act = useAction()
  return (
    <>
      <p className="hint">{admin ? 'Your limit applies at once.' : 'A limit you propose takes effect only when an Admin approves it.'}</p>
      <Loaded state={rules.state} reload={() => rules.reload({ quiet: false })}>
        {(rows) =>
          rows.length === 0 ? (
            <Empty>No limit rule yet. The default is one attempt per participant per day.</Empty>
          ) : (
            <DataTable<sq.LimitRule> caption="Attempt-limit rules" rowKey={(r) => r.id} rows={rows} columns={[
              { header: 'Dimension', cell: (r) => r.dimension },
              { header: 'Day', cell: (r) => r.day_number ?? 'Any' },
              { header: 'Limit', cell: (r) => r.limit },
              { header: 'State', cell: (r) => r.state },
              { header: 'Reason', cell: (r) => r.proposal_reason },
            ]} />
          )
        }
      </Loaded>
      <form aria-label="Propose a limit" onSubmit={(e: FormEvent) => { e.preventDefault(); void act.run(async () => { await sq.proposeLimit({ dimension, day_number: dimension === 'DAY' ? Number(day) : null, activity_id: dimension === 'ACTIVITY' || dimension === 'FESTIVAL_TOTAL' ? (activityId === '' ? null : Number(activityId)) : null, tier_id: dimension === 'TIER' ? Number(tierId) : null, limit: whole(limit), reason }); rules.reload() }) }}>
        <SelectField id="sq-lim-dim" label="Dimension" value={dimension} onChange={(v) => setDimension(v as sq.Dimension)} options={sq.DIMENSIONS.map((d) => ({ value: d, label: d }))} />
        {dimension === 'DAY' && <Field id="sq-lim-day" label="Festival day number" value={day} onChange={setDay} inputMode="numeric" />}
        {(dimension === 'ACTIVITY' || dimension === 'FESTIVAL_TOTAL') && <Field id="sq-lim-act" label="Activity id (blank for every activity)" value={activityId} onChange={setActivityId} inputMode="numeric" />}
        {dimension === 'TIER' && <Field id="sq-lim-tier" label="Tier id" value={tierId} onChange={setTierId} inputMode="numeric" />}
        <Field id="sq-lim-limit" label="Attempts allowed" value={limit} onChange={setLimit} inputMode="numeric" />
        <Field id="sq-lim-reason" label="Reason" multiline value={reason} onChange={setReason} />
        <FormError message={act.error} />
        <button type="submit" disabled={act.busy || limit.trim() === '' || reason.trim() === ''}>Propose limit</button>
      </form>
      <Overrides />
    </>
  )
}

function Overrides() {
  const [key, setKey] = useState('')
  const [activityId, setActivityId] = useState('')
  const [day, setDay] = useState('')
  const [extra, setExtra] = useState('1')
  const [reason, setReason] = useState('')
  const [done, setDone] = useState<sq.Override | null>(null)
  const act = useAction()
  return (
    <form aria-label="Request an override" onSubmit={(e: FormEvent) => { e.preventDefault(); const t = key.trim(); const who = /^\d{8,12}$/.test(t) ? { sap_id: t } : { unique_user_id: t.toUpperCase() }; void act.run(async () => { setDone((await sq.requestOverride({ ...who, activity_id: Number(activityId), day_number: Number(day), extra_attempts: whole(extra), reason })).override) }) }}>
      <h3>One participant, one day</h3>
      <Field id="sq-ovr-key" label="SAP ID or Unique User ID" value={key} onChange={setKey} autoComplete="off" />
      <Field id="sq-ovr-act" label="Activity id" value={activityId} onChange={setActivityId} inputMode="numeric" />
      <Field id="sq-ovr-day" label="Festival day number" value={day} onChange={setDay} inputMode="numeric" />
      <Field id="sq-ovr-extra" label="Extra attempts (1 to 3)" value={extra} onChange={setExtra} inputMode="numeric" />
      <Field id="sq-ovr-reason" label="Reason (the documented technical failure)" multiline value={reason} onChange={setReason} />
      {done !== null && <p role="status">Override {done.state === 'APPROVED' ? 'applied' : 'sent for approval'}.</p>}
      <FormError message={act.error} />
      <button type="submit" disabled={act.busy || key.trim() === '' || reason.trim() === '' || activityId === '' || day === ''}>Request override</button>
    </form>
  )
}

function Sessions() {
  const load = useLoad(sq.listSessions, [])
  const acts = useLoad(sq.listActivities, [])
  const [activityId, setActivityId] = useState('')
  const [day, setDay] = useState('')
  const [label, setLabel] = useState('')
  const act = useAction()
  return (
    <>
      <Loaded state={load.state} reload={() => load.reload({ quiet: false })}>
        {(rows) =>
          rows.length === 0 ? (
            <Empty>No open session.</Empty>
          ) : (
            <DataTable<sq.LabSession> caption="Lab sessions" rowKey={(r) => r.ref} rows={rows} columns={[
              { header: 'Reference', cell: (r) => r.ref },
              { header: 'Label', cell: (r) => r.label },
              { header: 'Day', cell: (r) => r.day_number },
              { header: 'State', cell: (r) => (r.is_open ? 'Open' : 'Closed') },
              { header: 'Action', cell: (r) => (r.is_open ? <button type="button" disabled={act.busy} onClick={() => void act.run(async () => { await sq.closeSession(r.ref); load.reload() })}>Close session</button> : '') },
            ]} />
          )
        }
      </Loaded>
      <form aria-label="Open a session" onSubmit={(e: FormEvent) => { e.preventDefault(); void act.run(async () => { await sq.openSession({ activity_id: Number(activityId), day_number: Number(day), label }); load.reload() }) }}>
        <SelectField id="sq-ses-act" label="Activity" value={activityId} onChange={setActivityId} options={[{ value: '', label: 'Choose an activity' }, ...(acts.state.kind === 'ready' ? acts.state.data.map((x) => ({ value: String(x.id), label: x.title })) : [])]} />
        <Field id="sq-ses-day" label="Festival day number" value={day} onChange={setDay} inputMode="numeric" />
        <Field id="sq-ses-label" label="Label" value={label} onChange={setLabel} hint="For example: Day 2, Lab A, morning." />
        <FormError message={act.error} />
        <button type="submit" disabled={act.busy || activityId === '' || day === '' || label.trim() === ''}>Open session</button>
      </form>
    </>
  )
}

function Handles() {
  const [uid, setUid] = useState('')
  const [handle, setHandle] = useState('')
  const [saved, setSaved] = useState(false)
  const act = useAction()
  return (
    <form aria-label="Set an external handle" onSubmit={(e: FormEvent) => { e.preventDefault(); setSaved(false); void act.run(async () => { await sq.putHandle(uid.trim().toUpperCase(), handle.trim()); setSaved(true) }) }}>
      <Field id="sq-h-uid" label="Unique User ID" value={uid} onChange={setUid} autoComplete="off" />
      <Field id="sq-h-handle" label="External platform handle" value={handle} onChange={setHandle} autoComplete="off" hint="One handle per participant; no two participants may share one, in any letter case." />
      {saved && <p role="status">Handle saved.</p>}
      <FormError message={act.error} />
      <button type="submit" disabled={act.busy || uid.trim() === '' || handle.trim() === ''}>Save handle</button>
    </form>
  )
}

function Settings({ admin }: { admin: boolean }) {
  const load = useLoad(sq.getSettings, [])
  return (
    <Loaded state={load.state} reload={() => load.reload({ quiet: false })}>
      {(s) => <SettingsForm s={s} admin={admin} onSaved={() => load.reload()} />}
    </Loaded>
  )
}

function SettingsForm({ s, admin, onSaved }: { s: sq.SideQuestSettings; admin: boolean; onSaved: () => void }) {
  const [daily, setDaily] = useState(String(s.default_daily_limit))
  const [cap, setCap] = useState(s.festival_total_cap === null ? '' : String(s.festival_total_cap))
  const [upload, setUpload] = useState(String(s.result_upload_window_minutes))
  const [lookups, setLookups] = useState(String(s.lookup_limit_per_window))
  const [firstReward, setFirstReward] = useState(String(s.first_completion_reward_coins ?? 0))
  const act = useAction()
  // The limits, the upload window, first-completion bonus and the lookup limit are the Admin's (SQB-5, ED-C17, SQ-8, SQC-3):
  // a SideQuest Manager sees them and proposes a limit on the Limits tab.
  return (
    <form aria-label="SideQuest settings" onSubmit={(e: FormEvent) => { e.preventDefault(); void act.run(async () => { await sq.patchSettings({ version: s.version, default_daily_limit: whole(daily), result_upload_window_minutes: whole(upload), lookup_limit_per_window: whole(lookups), festival_total_cap: nullableWhole(cap), first_completion_reward_coins: whole(firstReward) }); onSaved() }) }}>
      <Field id="sq-set-daily" label="Default attempts per participant per day" value={daily} onChange={setDaily} inputMode="numeric" readOnly={!admin} />
      <Field id="sq-set-cap" label="Festival total cap (blank for none)" value={cap} onChange={setCap} inputMode="numeric" readOnly={!admin} />
      <Field id="sq-set-upload" label="Result upload window after a session closes (minutes)" value={upload} onChange={setUpload} inputMode="numeric" readOnly={!admin} />
      <Field id="sq-set-lookups" label="Lookups per operator per window" value={lookups} onChange={setLookups} inputMode="numeric" readOnly={!admin} />
      <Field id="sq-set-first" label="First-completion bonus (Base Coins)" value={firstReward} onChange={setFirstReward} inputMode="numeric" readOnly={!admin} />
      <p className="hint">{admin ? `Configuration version ${s.config_version}.` : 'Only an Admin changes these. Propose a limit on the Limits tab.'}</p>
      <FormError message={act.error} />
      {admin && <button type="submit" disabled={act.busy}>Save settings</button>}
    </form>
  )
}
