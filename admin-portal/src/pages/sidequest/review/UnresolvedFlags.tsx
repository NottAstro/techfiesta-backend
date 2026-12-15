import { useState } from 'react'
import { Link } from 'react-router'
import {
  forceSettleAttempt,
  listUnresolvedFlags,
  resolveFlag,
} from '../../../api/sidequest'
import type { FlagItem } from '../../../api/sidequest'
import { can } from '../../../auth/capabilities'
import { Field, SelectField } from '../../../components/Field'
import { FormError } from '../../../components/FormError'
import { NavGate } from '../../../components/NavGate'
import { PageHeading } from '../../../components/PageHeading'
import { Empty, ErrorState, Loading } from '../../../components/states/States'
import { useLoad } from '../../../hooks/useLoad'
import { useAction } from '../shared'

// Slice 4.8c (plan C.8): unresolved flags across FLAGGED and already-decided attempts (FR-SQ-45, IC-9).

const DECIDED = new Set(['APPROVED', 'REWARDED', 'REJECTED', 'DISQUALIFIED'])

export function UnresolvedFlags() {
  return (
    <NavGate path="/sidequest">
      {(role) =>
        can(role, 'REVIEW_ATTEMPTS') ? (
          <FlagsView canForceSettle={can(role, 'FORCE_SETTLE_FLAGS')} />
        ) : (
          <>
            <PageHeading>Unresolved flags</PageHeading>
            <p>You do not have permission to resolve SideQuest flags.</p>
          </>
        )
      }
    </NavGate>
  )
}

function FlagsView({ canForceSettle }: { canForceSettle: boolean }) {
  const [dayText, setDayText] = useState('')
  const day = /^\d+$/.test(dayText.trim()) ? Number(dayText.trim()) : undefined
  const load = useLoad(() => listUnresolvedFlags(day), [day])
  const [active, setActive] = useState<FlagItem | null>(null)
  const [mode, setMode] = useState<'RESOLVE' | 'SETTLE' | null>(null)
  const [resolution, setResolution] = useState<'DISMISS' | 'DISQUALIFY'>('DISMISS')
  const [outcome, setOutcome] = useState<'APPROVE' | 'DENY'>('DENY')
  const [reason, setReason] = useState('')
  const [confirmSettle, setConfirmSettle] = useState('')
  const [statusMsg, setStatusMsg] = useState<string | null>(null)
  const act = useAction()

  return (
    <>
      <PageHeading>Unresolved SideQuest flags</PageHeading>
      <Field id="uf-day" label="Filter by festival day" value={dayText} onChange={setDayText} inputMode="numeric" />
      {statusMsg && <p role="status">{statusMsg}</p>}
      <FormError message={act.error} />
      {load.state.kind === 'loading' && <Loading />}
      {load.state.kind === 'error' && (
        <ErrorState message={load.state.message} onRetry={() => load.reload({ quiet: false })} />
      )}
      {load.state.kind === 'ready' && load.state.data.length === 0 && (
        <Empty>No unresolved flags remain.</Empty>
      )}
      {load.state.kind === 'ready' && load.state.data.length > 0 && (
        <ul aria-label="Unresolved flags">
          {load.state.data.map((f) => (
            <li key={f.ref}>
              <strong>{f.ref}</strong> on{' '}
              <Link to={`/sidequest/attempts/${f.attempt_ref}`}>{f.attempt_ref}</Link> ({f.attempt_state},
              Day {f.day_number}) — {f.observation}: {f.reason}{' '}
              {DECIDED.has(f.attempt_state) && (
                <button
                  type="button"
                  onClick={() => {
                    setActive(f)
                    setMode('RESOLVE')
                    setReason('')
                  }}
                >
                  Resolve
                </button>
              )}
              {f.attempt_state === 'FLAGGED' && canForceSettle && (
                <button
                  type="button"
                  onClick={() => {
                    setActive(f)
                    setMode('SETTLE')
                    setReason('')
                    setConfirmSettle('')
                  }}
                >
                  Force settle
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {active && mode === 'RESOLVE' && (
        <section aria-label="Resolve decided flag">
          <h2>Resolve {active.ref}</h2>
          <SelectField
            id="res-kind"
            label="Resolution"
            value={resolution}
            onChange={(v) => setResolution(v as 'DISMISS' | 'DISQUALIFY')}
            options={[
              { value: 'DISMISS', label: 'Dismiss flag' },
              { value: 'DISQUALIFY', label: 'Disqualify attempt' },
            ]}
          />
          <Field id="res-reason" label="Reason" value={reason} onChange={setReason} multiline />
          <button
            type="button"
            disabled={act.busy || reason.trim() === ''}
            onClick={() =>
              void act.run(async () => {
                await resolveFlag(active.ref, { resolution, reason: reason.trim() })
                setStatusMsg(`Flag ${active.ref} resolved (${resolution}).`)
                setActive(null)
                setMode(null)
                load.reload()
              })
            }
          >
            Confirm resolve
          </button>{' '}
          <button type="button" onClick={() => { setActive(null); setMode(null) }}>
            Cancel
          </button>
        </section>
      )}
      {active && mode === 'SETTLE' && (
        <section aria-label="Force settle flagged attempt">
          <h2>Force-settle {active.attempt_ref}</h2>
          <SelectField
            id="uf-outcome"
            label="Outcome"
            value={outcome}
            onChange={(v) => setOutcome(v as 'APPROVE' | 'DENY')}
            options={[
              { value: 'DENY', label: 'Deny' },
              { value: 'APPROVE', label: 'Approve' },
            ]}
          />
          <Field id="uf-reason" label="Reason" value={reason} onChange={setReason} multiline />
          <Field id="uf-confirm" label="Type SETTLE to confirm" value={confirmSettle} onChange={setConfirmSettle} />
          <button
            type="button"
            disabled={act.busy || reason.trim() === '' || confirmSettle.trim() !== 'SETTLE'}
            onClick={() =>
              void act.run(async () => {
                await forceSettleAttempt(active.attempt_ref, { outcome, reason: reason.trim() })
                setStatusMsg(`Attempt ${active.attempt_ref} force-settled (${outcome}).`)
                setActive(null)
                setMode(null)
                load.reload()
              })
            }
          >
            Confirm force-settle
          </button>{' '}
          <button type="button" onClick={() => { setActive(null); setMode(null) }}>
            Cancel
          </button>
        </section>
      )}
    </>
  )
}
