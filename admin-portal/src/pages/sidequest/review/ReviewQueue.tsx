import { useState } from 'react'
import { Link } from 'react-router'
import { bulkApprove, listReviewQueue } from '../../../api/sidequest'
import type { BulkApproveOutcome, ReviewQueueItem } from '../../../api/sidequest'
import { can } from '../../../auth/capabilities'
import { DataTable } from '../../../components/DataTable'
import { FormError } from '../../../components/FormError'
import { NavGate } from '../../../components/NavGate'
import { PageHeading } from '../../../components/PageHeading'
import { Empty, ErrorState, Loading } from '../../../components/states/States'
import { useLoad } from '../../../hooks/useLoad'
import { useAction } from '../shared'

// Slice 4.8c (plan C.8): SideQuest review queue. Rows show refs, tier, accuracy and time; NEVER a participant
// name in the list (the name appears on Attempt detail only). Clean SUBMITTED rows may be bulk approved.

type Chip = 'ALL' | 'CLEAN' | 'NEEDS_REVIEW' | 'FLAGGED' | 'ESCALATED'

export function ReviewQueue() {
  return (
    <NavGate path="/sidequest">
      {(role) =>
        can(role, 'REVIEW_ATTEMPTS') ? (
          <Queue />
        ) : (
          <>
            <PageHeading>Review queue</PageHeading>
            <p>You do not have permission to review SideQuest attempts.</p>
          </>
        )
      }
    </NavGate>
  )
}

function Queue() {
  const [chip, setChip] = useState<Chip>('ALL')
  const [questType, setQuestType] = useState<'ALL' | 'TYPING' | 'MYSTERY'>('ALL')
  const [confirmBulk, setConfirmBulk] = useState(false)
  const [bulkReport, setBulkReport] = useState<BulkApproveOutcome[] | null>(null)
  const act = useAction()
  const baseFilters =
    chip === 'CLEAN'
      ? { state: 'SUBMITTED', flagged: false }
      : chip === 'NEEDS_REVIEW'
        ? { state: 'UNDER_REVIEW' }
        : chip === 'FLAGGED'
          ? { state: 'FLAGGED' }
          : {}
  const filters = questType === 'ALL' ? baseFilters : { ...baseFilters, quest_type: questType }
  const load = useLoad(() => listReviewQueue(filters), [chip, questType])
  const rawRows = load.state.kind === 'ready' ? load.state.data : []
  const rows = chip === 'ESCALATED' ? rawRows.filter((r) => r.escalated) : rawRows
  const cleanRefs = rows
    .filter((r) => r.state === 'SUBMITTED' && !r.review_reason && r.open_flags === 0)
    .map((r) => r.ref)
    .slice(0, 50)

  return (
    <>
      <PageHeading>SideQuest review queue</PageHeading>
      <div role="group" aria-label="Queue filters">
        {(
          [
            ['ALL', 'All pending'],
            ['CLEAN', 'Submitted & clean'],
            ['NEEDS_REVIEW', 'Needs review'],
            ['FLAGGED', 'Flagged'],
            ['ESCALATED', 'Escalated'],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            aria-pressed={chip === key}
            onClick={() => {
              setChip(key)
              setConfirmBulk(false)
            }}
          >
            {label}
          </button>
        ))}
      </div>
      <div role="group" aria-label="Quest type filters">
        {(
          [
            ['ALL', 'All quests'],
            ['TYPING', 'Typing Quest'],
            ['MYSTERY', 'Mystery Quest'],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            aria-pressed={questType === key}
            onClick={() => {
              setQuestType(key)
              setConfirmBulk(false)
            }}
          >
            {label}
          </button>
        ))}
      </div>
      {cleanRefs.length > 0 && (
        <div>
          {!confirmBulk ? (
            <button type="button" onClick={() => setConfirmBulk(true)}>
              Bulk approve clean ({cleanRefs.length})
            </button>
          ) : (
            <div role="region" aria-label="Confirm bulk approve">
              <p>Approve {cleanRefs.length} clean submitted attempt(s) and issue their configured rewards?</p>
              <button
                type="button"
                disabled={act.busy}
                onClick={() =>
                  void act.run(async () => {
                    const res = await bulkApprove(cleanRefs)
                    setBulkReport(res.results)
                    setConfirmBulk(false)
                    load.reload()
                  })
                }
              >
                Confirm approve ({cleanRefs.length})
              </button>{' '}
              <button type="button" onClick={() => setConfirmBulk(false)} disabled={act.busy}>
                Cancel
              </button>
            </div>
          )}
        </div>
      )}
      <FormError message={act.error} />
      {bulkReport && (
        <ul aria-label="Bulk approve summary">
          {bulkReport.map((o) => (
            <li key={o.ref}>
              {o.ref}: {o.status}
              {o.reason ? ` (${o.reason})` : ''}
            </li>
          ))}
        </ul>
      )}
      {load.state.kind === 'loading' && <Loading />}
      {load.state.kind === 'error' && (
        <ErrorState message={load.state.message} onRetry={() => load.reload({ quiet: false })} />
      )}
      {load.state.kind === 'ready' && rows.length === 0 && <Empty>No attempts match this filter.</Empty>}
      {load.state.kind === 'ready' && rows.length > 0 && (
        <DataTable<ReviewQueueItem>
          caption="Attempts awaiting review"
          rowKey={(r) => r.ref}
          rows={rows}
          columns={[
            { header: 'Attempt', cell: (r) => <Link to={`/sidequest/attempts/${r.ref}`}>{r.ref}</Link> },
            { header: 'Tier', cell: (r) => r.tier_label || r.tier },
            { header: 'State', cell: (r) => r.state },
            { header: 'Reason', cell: (r) => r.review_reason ?? (r.escalated ? 'ESCALATED' : 'Clean') },
            { header: 'Accuracy', cell: (r) => (r.accuracy !== null ? `${r.accuracy}%` : '—') },
            { header: 'Time (ms)', cell: (r) => (r.time_taken_ms !== null ? String(r.time_taken_ms) : '—') },
          ]}
        />
      )}
    </>
  )
}
