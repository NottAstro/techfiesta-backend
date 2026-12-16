import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import {
  getAdminTeam,
  getEventTeamsAtRisk,
  HELD_REASONS,
  listEventTeams,
  TEAM_STATES,
} from '../../api/teams'
import type { AdminTeam, AdminTeamMember, AtRiskTeam } from '../../api/teams'
import { can } from '../../auth/capabilities'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { Dialog } from '../../components/Dialog'
import { SelectField } from '../../components/Field'
import { Pagination } from '../../components/Pagination'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { EventScreen, loadMessage } from './eventShared'
import type { EventContext } from './eventShared'
import { CancelTeamDialog, RemoveMemberDialog, TransferLeaderDialog } from './TeamInterventions'

// Slice 4.6c2 (plan §21; FR-TEAM-45, FR-TEAM-52, ED-08): Event Teams tab (paged roster, detail dialog,
// pre-lock at-risk panel with reason chips). Read-only for Event Coordinators; Admin gains intervention dialogs.

const PAGE_SIZE = 25

export function EventTeams() {
  return <EventScreen section="Teams">{(ctx) => <Body ctx={ctx} />}</EventScreen>
}

function Body({ ctx }: { ctx: EventContext }) {
  const allowed = can(ctx.role, 'VIEW_TEAM_ROSTERS')
  const [teamState, setTeamState] = useState('')
  const [heldReason, setHeldReason] = useState('')
  const [page, setPage] = useState(1)
  const [reload, setReload] = useState(0)

  const [listState, setListState] = useState<
    | { kind: 'loading' }
    | { kind: 'error'; message: string; noAccess: boolean }
    | { kind: 'ready'; rows: AdminTeam[]; count: number }
  >({ kind: 'loading' })
  const [riskState, setRiskState] = useState<
    | { kind: 'loading' }
    | { kind: 'error'; message: string; noAccess: boolean }
    | { kind: 'ready'; rosterLocked: boolean; rows: AtRiskTeam[] }
  >({ kind: 'loading' })

  const [detailRef, setDetailRef] = useState<string | null>(null)
  const [detailLoad, setDetailLoad] = useState<
    { kind: 'idle' } | { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; team: AdminTeam }
  >({ kind: 'idle' })
  const [removing, setRemoving] = useState<AdminTeamMember | null>(null)
  const [transferring, setTransferring] = useState(false)
  const [cancelling, setCancelling] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)

  useEffect(() => {
    if (!allowed) return
    let cancelled = false
    setListState({ kind: 'loading' })
    listEventTeams(ctx.event.id, { state: teamState, held_reason: heldReason, page, page_size: PAGE_SIZE })
      .then((res) => {
        if (!cancelled) setListState({ kind: 'ready', rows: res.results, count: res.count })
      })
      .catch((err: unknown) => {
        if (!cancelled) setListState({ kind: 'error', ...loadMessage(err) })
      })
    return () => {
      cancelled = true
    }
  }, [allowed, ctx.event.id, teamState, heldReason, page, reload])

  useEffect(() => {
    if (!allowed) return
    let cancelled = false
    setRiskState({ kind: 'loading' })
    getEventTeamsAtRisk(ctx.event.id)
      .then((res) => {
        if (!cancelled) setRiskState({ kind: 'ready', rosterLocked: res.roster_locked, rows: res.results })
      })
      .catch((err: unknown) => {
        if (!cancelled) setRiskState({ kind: 'error', ...loadMessage(err) })
      })
    return () => {
      cancelled = true
    }
  }, [allowed, ctx.event.id, reload])

  useEffect(() => {
    if (detailRef === null) {
      setDetailLoad({ kind: 'idle' })
      return
    }
    let cancelled = false
    setDetailLoad({ kind: 'loading' })
    getAdminTeam(detailRef)
      .then((team) => {
        if (!cancelled) setDetailLoad({ kind: 'ready', team })
      })
      .catch((err: unknown) => {
        if (!cancelled) setDetailLoad({ kind: 'error', message: loadMessage(err).message })
      })
    return () => {
      cancelled = true
    }
  }, [detailRef])

  if (!allowed) return <p>You do not have access to team rosters.</p>

  const activeTeam = detailLoad.kind === 'ready' ? detailLoad.team : null
  const isAdminRoster = can(ctx.role, 'MANAGE_TEAM_ROSTERS')

  return (
    <>
      {can(ctx.role, 'MANAGE_TEAM_ROSTERS') && (
        <p>
          <Link to="/registrations/review-flags" className="tap-link">
            Eligibility flags
          </Link>
        </p>
      )}
      {notice !== null && <p role="status">{notice}</p>}

      <section aria-labelledby="at-risk-heading">
        <h3 id="at-risk-heading">At risk</h3>
        {riskState.kind === 'loading' && <Loading />}
        {riskState.kind === 'error' && (
          <ErrorState
            message={riskState.message}
            onRetry={riskState.noAccess ? undefined : () => setReload((n) => n + 1)}
          />
        )}
        {riskState.kind === 'ready' && riskState.rosterLocked && (
          <p>The roster lock has passed for this event.</p>
        )}
        {riskState.kind === 'ready' && !riskState.rosterLocked && riskState.rows.length === 0 && (
          <Empty>No pending teams at risk before the roster lock.</Empty>
        )}
        {riskState.kind === 'ready' && !riskState.rosterLocked && riskState.rows.length > 0 && (
          <DataTable
            caption="At-risk pending teams"
            rows={riskState.rows}
            rowKey={(r) => r.team_id}
            columns={[
              { header: 'Team', cell: (r) => `${r.name} (${r.team_id})` },
              { header: 'State', cell: (r) => r.state },
              { header: 'Accepted', cell: (r) => `${r.size.accepted} / ${r.size.min}` },
              {
                header: 'Reasons',
                cell: (r) => (
                  <ul aria-label={`Reasons for ${r.team_id}`} className="inline-list">
                    {r.reasons.map((reason) => (
                      <li key={reason.code} className="inline-item">
                        <span className="badge">{reason.code}</span> {reason.message}
                      </li>
                    ))}
                  </ul>
                ),
              },
              {
                header: 'Details',
                cell: (r) => (
                  <button type="button" onClick={() => setDetailRef(r.team_id)}>
                    Inspect {r.name}
                  </button>
                ),
              },
            ]}
          />
        )}
      </section>

      <section aria-labelledby="teams-roster-heading">
        <h3 id="teams-roster-heading">Teams roster</h3>
        <SelectField
          id="teams-state"
          label="Team state"
          value={teamState}
          onChange={(v) => {
            setTeamState(v)
            setPage(1)
          }}
          options={[{ value: '', label: 'All states' }, ...TEAM_STATES.map((s) => ({ value: s, label: s }))]}
        />
        <SelectField
          id="teams-held-reason"
          label="Held reason"
          value={heldReason}
          onChange={(v) => {
            setHeldReason(v)
            setPage(1)
          }}
          options={[
            { value: '', label: 'All held reasons' },
            ...HELD_REASONS.map((r) => ({ value: r, label: r })),
          ]}
        />
        {listState.kind === 'loading' && <Loading />}
        {listState.kind === 'error' && (
          <ErrorState
            message={listState.message}
            onRetry={listState.noAccess ? undefined : () => setReload((n) => n + 1)}
          />
        )}
        {listState.kind === 'ready' && listState.rows.length === 0 && <Empty>No teams to show.</Empty>}
        {listState.kind === 'ready' && listState.rows.length > 0 && (
          <>
            <DataTable
              caption="Event teams"
              rows={listState.rows}
              rowKey={(r) => r.team_id}
              columns={[
                { header: 'Ref', cell: (r) => r.team_id },
                { header: 'Team', cell: (r) => r.name },
                { header: 'State', cell: (r) => r.state },
                { header: 'Held reason', cell: (r) => r.held_reason ?? '—' },
                {
                  header: 'Size',
                  cell: (r) =>
                    r.size ? `${r.size.current} (${r.size.min}–${r.size.max})` : String(r.members.length),
                },
                {
                  header: 'Roster',
                  cell: (r) => (
                    <button type="button" onClick={() => setDetailRef(r.team_id)}>
                      Details for {r.name}
                    </button>
                  ),
                },
              ]}
            />
            <Pagination page={page} pageSize={PAGE_SIZE} count={listState.count} onPage={setPage} />
          </>
        )}
      </section>

      <Dialog
        open={detailRef !== null}
        title={activeTeam ? `${activeTeam.name} (${activeTeam.team_id})` : `Team ${detailRef ?? ''}`}
        onClose={() => setDetailRef(null)}
      >
        {detailLoad.kind === 'loading' && <Loading />}
        {detailLoad.kind === 'error' && <ErrorState message={detailLoad.message} />}
        {detailLoad.kind === 'ready' && (
          <>
            <p>
              State: <strong>{detailLoad.team.state}</strong>
              {detailLoad.team.held_reason ? ` · Held: ${detailLoad.team.held_reason}` : ''}
              {detailLoad.team.roster_lock_at
                ? ` · Lock: ${formatInstant(detailLoad.team.roster_lock_at)}`
                : ''}
            </p>
            <DataTable
              caption="Team members"
              rows={detailLoad.team.members}
              rowKey={(m) => m.member_id}
              columns={[
                {
                  header: 'Member',
                  cell: (m) => (m.account_state === 'NOT_ACTIVATED' ? 'Awaiting sign-up' : (m.name ?? '—')),
                },
                { header: 'Unique User ID', cell: (m) => m.unique_user_id ?? '—' },
                { header: 'Role', cell: (m) => (m.is_leader ? 'LEADER' : m.role) },
                { header: 'Invitation', cell: (m) => m.invitation_state },
                { header: 'Account', cell: (m) => m.account_state },
                ...(isAdminRoster
                  ? [
                      {
                        header: 'Admin',
                        cell: (m: AdminTeamMember) =>
                          !m.is_leader &&
                          m.role !== 'LEADER' &&
                          (m.invitation_state === 'INVITED' || m.invitation_state === 'ACCEPTED') ? (
                            <button type="button" onClick={() => setRemoving(m)}>
                              Remove
                            </button>
                          ) : null,
                      },
                    ]
                  : []),
              ]}
            />
            {isAdminRoster && detailLoad.team.state !== 'ENDED' && (
              <p>
                <button type="button" onClick={() => setTransferring(true)}>
                  Transfer leader
                </button>{' '}
                <button type="button" className="button-danger" onClick={() => setCancelling(true)}>
                  Cancel team
                </button>
              </p>
            )}
          </>
        )}
      </Dialog>

      {activeTeam !== null && (
        <>
          <RemoveMemberDialog
            role={ctx.role}
            team={activeTeam}
            member={removing}
            open={removing !== null}
            onClose={() => setRemoving(null)}
            onDone={(out) => {
              setDetailLoad({ kind: 'ready', team: out.team })
              setNotice(`Updated ${out.team.team_id}.`)
              setReload((n) => n + 1)
            }}
          />
          <TransferLeaderDialog
            role={ctx.role}
            team={activeTeam}
            open={transferring}
            onClose={() => setTransferring(false)}
            onDone={(out) => {
              setDetailLoad({ kind: 'ready', team: out.team })
              setNotice(`Updated leader on ${out.team.team_id}.`)
              setReload((n) => n + 1)
            }}
          />
          <CancelTeamDialog
            role={ctx.role}
            team={activeTeam}
            open={cancelling}
            onClose={() => setCancelling(false)}
            onDone={(out) => {
              setDetailLoad({ kind: 'ready', team: out.team })
              setNotice(`Cancelled ${out.team.team_id}.`)
              setReload((n) => n + 1)
            }}
          />
        </>
      )}
    </>
  )
}
