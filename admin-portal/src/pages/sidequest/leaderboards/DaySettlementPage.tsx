import { useState } from 'react'
import { Link } from 'react-router'
import { getDaySettlementPreview, settleDay } from '../../../api/sidequestLeaderboards'
import { failure } from '../shared'
import { can } from '../../../auth/capabilities'
import { DataTable } from '../../../components/DataTable'
import { Dialog } from '../../../components/Dialog'
import { Field } from '../../../components/Field'
import { FormError } from '../../../components/FormError'
import { NavGate } from '../../../components/NavGate'
import { PageHeading } from '../../../components/PageHeading'
import { ErrorState, Loading } from '../../../components/states/States'
import { Toast } from '../../../components/Toast'
import { useLoad } from '../../../hooks/useLoad'

// Slice 4.8d (plan §1.8, FR-SQ-45, LB-05..LB-07): Dry-run blockers, payout preview & confirmation dialog.

export function DaySettlementPage() {
  return (
    <NavGate path="/sidequest">
      {(role) =>
        can(role, 'SETTLE_SIDEQUEST_DAY') ? (
          <SettlementView />
        ) : (
          <>
            <PageHeading>Day settlement</PageHeading>
            <p>You do not have permission to settle SideQuest days.</p>
          </>
        )
      }
    </NavGate>
  )
}

function SettlementView() {
  const [dayText, setDayText] = useState('1')
  const day = /^\d+$/.test(dayText.trim()) && Number(dayText.trim()) >= 1 ? Number(dayText.trim()) : 1
  const load = useLoad(() => getDaySettlementPreview(day), [day])
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [confirmTotalText, setConfirmTotalText] = useState('')
  const [reason, setReason] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [toast, setToast] = useState('')
  const [settling, setSettling] = useState(false)

  async function onConfirmSettle() {
    if (!/^\d+$/.test(confirmTotalText.trim())) {
      setError('Enter the exact projected coin payout total shown above.')
      return
    }
    setError(null)
    setSettling(true)
    try {
      const res = await settleDay(day, {
        confirm_total: Number(confirmTotalText.trim()),
        reason: reason.trim(),
      })
      setConfirmOpen(false)
      setToast(
        `Day ${res.settlement.day} settled (${res.settlement.ref}): ${res.settlement.payout_coins} coins across ${res.settlement.payout_count} payouts.`,
      )
      load.reload()
    } catch (err) {
      setError(failure(err))
    } finally {
      setSettling(false)
    }
  }

  return (
    <>
      <PageHeading>SideQuest day settlement</PageHeading>
      <p>
        <Link to="/sidequest/leaderboards">Back to leaderboards</Link>
      </p>
      <Field id="sq-settle-day" label="Festival day" value={dayText} onChange={setDayText} inputMode="numeric" />
      {toast && <Toast message={toast} />}
      <FormError message={error} />
      {load.state.kind === 'loading' && <Loading />}
      {load.state.kind === 'error' && (
        <ErrorState message={load.state.message} onRetry={() => load.reload({ quiet: false })} />
      )}
      {load.state.kind === 'ready' && (
        <>
          <p role="status">
            {load.state.data.preview.settled
              ? `Already settled (${load.state.data.preview.settlement_ref}).`
              : load.state.data.preview.can_settle
                ? `Ready to settle Day ${load.state.data.preview.day}: ${load.state.data.preview.totals.payout_coins} coins (${load.state.data.preview.totals.payout_count} payouts across ${load.state.data.preview.totals.standings} standings).`
                : 'Blocked from settlement until open items are resolved.'}
          </p>

          {(load.state.data.preview.blockers.unresolved_flags.length > 0 ||
            load.state.data.preview.blockers.flagged_attempts.length > 0 ||
            load.state.data.preview.blockers.unreviewed_submitted.length > 0 ||
            load.state.data.preview.blockers.recent_incomplete.length > 0) && (
            <section aria-label="Settlement blockers">
              <h2>Blockers</h2>
              <ul>
                {load.state.data.preview.blockers.unresolved_flags.length > 0 && (
                  <li>
                    Unresolved flags: {load.state.data.preview.blockers.unresolved_flags.join(', ')} —{' '}
                    <Link to="/sidequest/flags/unresolved">Resolve flags</Link>
                  </li>
                )}
                {load.state.data.preview.blockers.flagged_attempts.length > 0 && (
                  <li>
                    Flagged / under-review attempts: {load.state.data.preview.blockers.flagged_attempts.join(', ')} —{' '}
                    <Link to="/sidequest/review">Open review queue</Link>
                  </li>
                )}
                {load.state.data.preview.blockers.unreviewed_submitted.length > 0 && (
                  <li>
                    Unreviewed submitted attempts: {load.state.data.preview.blockers.unreviewed_submitted.join(', ')} —{' '}
                    <Link to="/sidequest/review">Open review queue</Link>
                  </li>
                )}
                {load.state.data.preview.blockers.recent_incomplete.length > 0 && (
                  <li>
                    Recent incomplete attempts: {load.state.data.preview.blockers.recent_incomplete.join(', ')}
                  </li>
                )}
              </ul>
            </section>
          )}

          {load.state.data.preview.boards.length > 0 && (
            <DataTable
              caption="Projected board payouts"
              rowKey={(b) => `${b.activity_id}-${b.scope}-${b.tier_id ?? 'all'}`}
              rows={load.state.data.preview.boards}
              columns={[
                { header: 'Activity', cell: (b) => b.activity_title },
                { header: 'Tier', cell: (b) => b.tier_code ?? 'Combined' },
                { header: 'Entries', cell: (b) => b.entry_count },
                { header: 'Payouts', cell: (b) => b.payout_count },
                { header: 'Coins', cell: (b) => b.payout_coins },
              ]}
            />
          )}

          {!load.state.data.preview.settled && load.state.data.preview.can_settle && (
            <p>
              <button
                type="button"
                onClick={() => {
                  setConfirmTotalText('')
                  setReason('')
                  setError(null)
                  setConfirmOpen(true)
                }}
              >
                Settle day {load.state.data.preview.day}
              </button>
            </p>
          )}

          <Dialog open={confirmOpen} title={`Confirm Day ${day} settlement`} onClose={() => setConfirmOpen(false)}>
            <p>
              Projected coin payout total: <strong>{load.state.data.preview.totals.payout_coins}</strong>. Retype that
              exact total to settle Day {day} permanently.
            </p>
            <Field
              id="sq-confirm-total"
              label="Confirm projected coin total"
              value={confirmTotalText}
              onChange={setConfirmTotalText}
              inputMode="numeric"
            />
            <Field id="sq-settle-reason" label="Note (optional)" value={reason} onChange={setReason} />
            <FormError message={error} />
            <p>
              <button type="button" disabled={settling} onClick={() => void onConfirmSettle()}>
                Confirm and settle
              </button>{' '}
              <button type="button" className="button-secondary" onClick={() => setConfirmOpen(false)}>
                Cancel
              </button>
            </p>
          </Dialog>
        </>
      )}
    </>
  )
}
