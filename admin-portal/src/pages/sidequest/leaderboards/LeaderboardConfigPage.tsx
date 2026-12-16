import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router'
import { listLeaderboardConfigs, saveLeaderboardConfig } from '../../../api/sidequestLeaderboards'
import type { BoardScope, LeaderboardConfigItem, RankReward, TieBreaker, TiePayout, UnconfiguredTier } from '../../../api/sidequestLeaderboards'
import { failure } from '../shared'
import { can } from '../../../auth/capabilities'
import { Field, SelectField } from '../../../components/Field'
import { FormError } from '../../../components/FormError'
import { NavGate } from '../../../components/NavGate'
import { PageHeading } from '../../../components/PageHeading'
import { ReasonField } from '../../../components/ReasonField'
import { Empty, ErrorState, Loading } from '../../../components/states/States'
import { Toast } from '../../../components/Toast'
import { useLoad } from '../../../hooks/useLoad'

// Slice 4.8d (plan §1.8, FR-SQ-63a, LB-13): Admin configures prize table, tie-breaking, minimum participation
// and local settlement time per board. SideQuest Manager may inspect read-only.

export function LeaderboardConfigPage() {
  return (
    <NavGate path="/sidequest">
      {(role) =>
        can(role, 'SETTLE_SIDEQUEST_DAY') ? (
          <ConfigView canEdit={can(role, 'CONFIGURE_LEADERBOARD_REWARDS')} />
        ) : (
          <>
            <PageHeading>Leaderboard configuration</PageHeading>
            <p>You do not have permission to view leaderboard configuration.</p>
          </>
        )
      }
    </NavGate>
  )
}

interface DraftBoard {
  activity_id: number
  activity_title: string
  scope: BoardScope
  tier_id: number | null
  tier_label: string | null
  prizes_enabled: boolean
  rewardsText: string
  tie_breaker: TieBreaker
  tie_payout: TiePayout
  min_participation: string
  settlement_local_time: string
  version: number | null
}

function fromExisting(c: LeaderboardConfigItem): DraftBoard {
  return {
    activity_id: c.activity_id,
    activity_title: c.activity_title,
    scope: c.scope,
    tier_id: c.tier_id,
    tier_label: c.tier_label,
    prizes_enabled: c.prizes_enabled,
    rewardsText: c.rewards.map((r) => `${r.coins}`).join(', '),
    tie_breaker: c.tie_breaker,
    tie_payout: c.tie_payout,
    min_participation: String(c.min_participation),
    settlement_local_time: c.settlement_local_time ?? '',
    version: c.version,
  }
}

function fromUnconfigured(u: UnconfiguredTier): DraftBoard {
  return {
    activity_id: u.activity_id,
    activity_title: u.activity_title,
    scope: 'PER_TIER',
    tier_id: u.tier_id,
    tier_label: u.tier_label,
    prizes_enabled: false,
    rewardsText: '',
    tie_breaker: 'EARLIER_COMPLETION',
    tie_payout: 'SHARE',
    min_participation: '1',
    settlement_local_time: '',
    version: null,
  }
}

function parseRewards(raw: string): RankReward[] | null {
  const parts = raw
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)
  const out: RankReward[] = []
  for (let i = 0; i < parts.length; i += 1) {
    if (!/^\d+$/.test(parts[i] ?? '')) return null
    const coins = Number(parts[i])
    if (coins < 1 || coins > 1_000_000) return null
    out.push({ rank: i + 1, coins })
  }
  return out
}

function ConfigView({ canEdit }: { canEdit: boolean }) {
  const load = useLoad(() => listLeaderboardConfigs(), [])
  const [draft, setDraft] = useState<DraftBoard | null>(null)
  const [dayText, setDayText] = useState('')
  const [reason, setReason] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [toast, setToast] = useState('')
  const [saving, setSaving] = useState(false)

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (!draft) return
    setError(null)
    setToast('')
    const parsedRewards = draft.prizes_enabled ? parseRewards(draft.rewardsText) : []
    if (draft.prizes_enabled && (!parsedRewards || parsedRewards.length === 0)) {
      setError('Enter comma-separated positive coin prizes (e.g. 30, 20, 10).')
      return
    }
    if (!/^\d+$/.test(draft.min_participation.trim()) || Number(draft.min_participation) < 1) {
      setError('Minimum participation must be at least 1.')
      return
    }
    if (reason.trim() === '') {
      setError('A reason is required.')
      return
    }
    const dayNum = /^\d+$/.test(dayText.trim()) ? Number(dayText.trim()) : undefined
    setSaving(true)
    try {
      const saved = await saveLeaderboardConfig({
        activity_id: draft.activity_id,
        scope: draft.scope,
        tier_id: draft.tier_id,
        prizes_enabled: draft.prizes_enabled,
        rewards: parsedRewards ?? [],
        tie_breaker: draft.tie_breaker,
        tie_payout: draft.tie_payout,
        min_participation: Number(draft.min_participation),
        settlement_local_time: draft.settlement_local_time.trim() || null,
        reason: reason.trim(),
        version: draft.version,
        ...(dayNum !== undefined ? { day: dayNum } : {}),
      })
      setDraft(fromExisting(saved.config))
      setReason('')
      setToast(`Saved board config ${saved.config.ref} (v${saved.config.version}).`)
      load.reload()
    } catch (err) {
      setError(failure(err))
    } finally {
      setSaving(false)
    }
  }

  return (
    <>
      <PageHeading>Leaderboard configuration</PageHeading>
      <p>
        <Link to="/sidequest/leaderboards">Back to leaderboards</Link>
      </p>
      <p className="hint">
        Ranking method is fixed by policy: higher accuracy first, then faster completion time (FR-SQ-63a). Only Admins
        can edit rewards.
      </p>
      {toast && <Toast message={toast} />}
      {load.state.kind === 'loading' && <Loading />}
      {load.state.kind === 'error' && (
        <ErrorState message={load.state.message} onRetry={() => load.reload({ quiet: false })} />
      )}
      {load.state.kind === 'ready' && (
        <>
          {load.state.data.configs.length === 0 && load.state.data.unconfigured_tiers.length === 0 && (
            <Empty>No active SideQuest activities or tiers exist yet.</Empty>
          )}
          <ul aria-label="Configured and available boards">
            {load.state.data.configs.map((c) => (
              <li key={c.ref}>
                <strong>
                  {c.activity_title} ({c.tier_label ?? 'Combined'})
                </strong>{' '}
                — {c.prizes_enabled ? `Prizes: ${c.rewards.map((r) => `#${r.rank}=${r.coins}`).join(', ')}` : 'No prizes'}{' '}
                · v{c.version}{' '}
                {canEdit && (
                  <button type="button" onClick={() => { setDraft(fromExisting(c)); setError(null) }}>
                    Edit
                  </button>
                )}
              </li>
            ))}
            {load.state.data.unconfigured_tiers.map((u) => (
              <li key={`${u.activity_id}-${u.tier_id}`}>
                {u.activity_title} ({u.tier_label}) — Default (no prizes){' '}
                {canEdit && (
                  <button type="button" onClick={() => { setDraft(fromUnconfigured(u)); setError(null) }}>
                    Configure
                  </button>
                )}
              </li>
            ))}
          </ul>

          {draft && canEdit && (
            <form onSubmit={onSubmit} noValidate>
              <h2>
                Editing: {draft.activity_title} ({draft.tier_label ?? 'Combined'})
              </h2>
              <div className="field">
                <label htmlFor="lb-prizes-enabled">
                  <input
                    id="lb-prizes-enabled"
                    type="checkbox"
                    checked={draft.prizes_enabled}
                    onChange={(e) => setDraft((d) => (d ? { ...d, prizes_enabled: e.target.checked } : d))}
                  />{' '}
                  Enable coin prizes
                </label>
              </div>
              <Field
                id="lb-rewards"
                label="Rank coin rewards (comma-separated, rank 1..N)"
                value={draft.rewardsText}
                onChange={(v) => setDraft((d) => (d ? { ...d, rewardsText: v } : d))}
                disabled={!draft.prizes_enabled}
              />
              <SelectField
                id="lb-tie-breaker"
                label="Tie breaker"
                value={draft.tie_breaker}
                onChange={(v) => setDraft((d) => (d ? { ...d, tie_breaker: v as TieBreaker } : d))}
                options={[
                  { value: 'EARLIER_COMPLETION', label: 'Earlier completion time' },
                  { value: 'SHARED_RANK', label: 'Shared competition rank' },
                ]}
              />
              <SelectField
                id="lb-tie-payout"
                label="Tie payout (when Shared rank)"
                value={draft.tie_payout}
                onChange={(v) => setDraft((d) => (d ? { ...d, tie_payout: v as TiePayout } : d))}
                options={[
                  { value: 'SHARE', label: 'Split reward evenly (rounded up)' },
                  { value: 'DUPLICATE', label: 'Full reward to each tied entrant' },
                ]}
              />
              <Field
                id="lb-min-part"
                label="Minimum ranked participants"
                value={draft.min_participation}
                onChange={(v) => setDraft((d) => (d ? { ...d, min_participation: v } : d))}
                inputMode="numeric"
              />
              <Field
                id="lb-settle-time"
                label="Auto-settlement local time (HH:MM IST, optional)"
                value={draft.settlement_local_time}
                onChange={(v) => setDraft((d) => (d ? { ...d, settlement_local_time: v } : d))}
              />
              <Field
                id="lb-day-guard"
                label="Check against festival day settlement (optional day number)"
                value={dayText}
                onChange={setDayText}
                inputMode="numeric"
              />
              <ReasonField id="lb-reason" value={reason} onChange={setReason} lead="Audit reason (required)" />
              <FormError message={error} />
              <p>
                <button type="submit" disabled={saving}>
                  Save configuration
                </button>{' '}
                <button type="button" className="button-secondary" onClick={() => setDraft(null)}>
                  Cancel
                </button>
              </p>
            </form>
          )}
        </>
      )}
    </>
  )
}
