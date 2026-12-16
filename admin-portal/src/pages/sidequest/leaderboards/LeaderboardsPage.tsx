import { useState } from 'react'
import { Link } from 'react-router'
import { getDayAmendments, getStaffLeaderboards } from '../../../api/sidequestLeaderboards'
import type { BoardEntry } from '../../../api/sidequestLeaderboards'
import { can } from '../../../auth/capabilities'
import { DataTable } from '../../../components/DataTable'
import { Field } from '../../../components/Field'
import { NavGate } from '../../../components/NavGate'
import { PageHeading } from '../../../components/PageHeading'
import { Empty, ErrorState, Loading } from '../../../components/states/States'
import { useLoad } from '../../../hooks/useLoad'

// Slice 4.8d (plan §1.8): SideQuest daily leaderboards — Live / Provisional / Settled + Amendments.

export function LeaderboardsPage() {
  return (
    <NavGate path="/sidequest">
      {(role) =>
        can(role, 'VIEW_SIDEQUEST_BOARDS') ? (
          <LeaderboardsView canConfigure={can(role, 'CONFIGURE_LEADERBOARD_REWARDS')} canSettle={can(role, 'SETTLE_SIDEQUEST_DAY')} />
        ) : (
          <>
            <PageHeading>SideQuest leaderboards</PageHeading>
            <p>You do not have permission to view SideQuest leaderboards.</p>
          </>
        )
      }
    </NavGate>
  )
}

function LeaderboardsView({ canConfigure, canSettle }: { canConfigure: boolean; canSettle: boolean }) {
  const [dayText, setDayText] = useState('1')
  const day = /^\d+$/.test(dayText.trim()) && Number(dayText.trim()) >= 1 ? Number(dayText.trim()) : 1
  const [viewMode, setViewMode] = useState<'LIVE' | 'PROVISIONAL' | 'AMENDMENTS'>('LIVE')
  const load = useLoad(() => getStaffLeaderboards(day), [day])
  const amendments = useLoad(
    () => (canSettle && viewMode === 'AMENDMENTS' ? getDayAmendments(day) : Promise.resolve(null)),
    [day, viewMode, canSettle],
  )

  return (
    <>
      <PageHeading>SideQuest leaderboards</PageHeading>
      <p>
        {canSettle && <Link to="/sidequest/leaderboards/settlement">Day settlement</Link>}{' '}
        {canConfigure && <Link to="/sidequest/leaderboards/config">Configure prizes</Link>}
      </p>
      <Field id="sq-lb-day" label="Festival day" value={dayText} onChange={setDayText} inputMode="numeric" />
      <div role="group" aria-label="Leaderboard view mode">
        <button type="button" onClick={() => setViewMode('LIVE')} aria-pressed={viewMode === 'LIVE'}>
          Live / Settled
        </button>{' '}
        <button type="button" onClick={() => setViewMode('PROVISIONAL')} aria-pressed={viewMode === 'PROVISIONAL'}>
          Provisional
        </button>{' '}
        {canSettle && (
          <button type="button" onClick={() => setViewMode('AMENDMENTS')} aria-pressed={viewMode === 'AMENDMENTS'}>
            Amendments
          </button>
        )}
      </div>

      {viewMode === 'AMENDMENTS' && canSettle ? (
        <>
          {amendments.state.kind === 'loading' && <Loading />}
          {amendments.state.kind === 'error' && (
            <ErrorState message={amendments.state.message} onRetry={() => amendments.reload({ quiet: false })} />
          )}
          {amendments.state.kind === 'ready' && amendments.state.data !== null && (
            amendments.state.data.amendments.length === 0 ? (
              <Empty>{`No post-settlement amendments derived for Day ${day}.`}</Empty>
            ) : (
              <ul aria-label="Day amendments">
                {amendments.state.data.amendments.map((a, idx) => (
                  <li key={`${a.attempt_ref}-${a.kind}-${idx}`}>
                    <strong>{a.kind}</strong> — {a.attempt_ref} ({a.activity_title}
                    {a.tier_code ? ` · ${a.tier_code}` : ''})
                    {a.entry_ref ? ` · Entry ${a.entry_ref}` : ''}
                    {a.reversal_request_ref ? ` · Request ${a.reversal_request_ref}` : ''}
                  </li>
                ))}
              </ul>
            )
          )}
        </>
      ) : (
        <>
          {load.state.kind === 'loading' && <Loading />}
          {load.state.kind === 'error' && (
            <ErrorState message={load.state.message} onRetry={() => load.reload({ quiet: false })} />
          )}
          {load.state.kind === 'ready' && (() => {
        const boardData = load.state.data
        return (
          <>
            <p role="status">
              Day {boardData.day}:{' '}
              {boardData.settled && boardData.settlement
                ? `Settled (${boardData.settlement.ref}, ${boardData.settlement.payout_coins} coins paid)`
                : 'Unsettled (live rankings)'}
              {' · '}Name display: {boardData.name_display}
            </p>
            {boardData.boards.length === 0 ? (
              <Empty>No SideQuest boards configured yet.</Empty>
            ) : (
              boardData.boards.map((board) => {
                const rows: BoardEntry[] =
                  viewMode === 'PROVISIONAL' && !boardData.settled
                    ? (board.provisional_entries ?? board.entries)
                    : board.entries
                const heading = `${board.activity_title} — ${board.tier_label ?? 'Combined'}`
                return (
                  <section key={`${board.activity_id}-${board.scope}-${board.tier_id ?? 'all'}`}>
                    <h2>{heading}</h2>
                    {rows.length === 0 ? (
                      <Empty>No qualifying attempts on this board.</Empty>
                    ) : (
                      <DataTable<BoardEntry>
                        caption={heading}
                        rowKey={(r) => `${r.rank}-${r.attempt_ref}`}
                        rows={rows}
                        columns={[
                          { header: 'Rank', cell: (r) => `#${r.rank}${r.tied_count > 1 ? ` (tied ${r.tied_count})` : ''}` },
                          { header: 'Participant', cell: (r) => r.participant_name ?? r.display_name },
                          { header: 'Attempt', cell: (r) => r.attempt_ref },
                          { header: 'Accuracy', cell: (r) => `${r.accuracy}%` },
                          { header: 'Time (ms)', cell: (r) => r.time_taken_ms },
                          { header: 'Reward', cell: (r) => r.reward_coins },
                          {
                            header: 'Status',
                            cell: (r) => (r.provisional ? 'Provisional' : r.amended ? 'Amended' : 'Ranked'),
                          },
                        ]}
                      />
                    )}
                  </section>
                )
              })
            )}
          </>
        )
      })()}
        </>
      )}
    </>
  )
}
