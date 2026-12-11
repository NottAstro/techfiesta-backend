import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { getConfig, patchConfig, SETTING_KEYS } from '../../api/config'
import type { ConfigValues, SettingKey } from '../../api/config'
import { ApiError } from '../../api/errors'
import { presentError } from '../../api/messages'
import { formatInstant } from '../../auth/roleLabels'
import { Dialog } from '../../components/Dialog'
import { Field } from '../../components/Field'
import { ReasonField } from '../../components/ReasonField'
import { FormError } from '../../components/FormError'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { RetryAfter } from '../../components/RetryAfter'
import { ErrorState, Loading } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { useApiForm } from '../../hooks/useApiForm'
import { ConflictNotice, SettingsNav } from './festivalShared'

// Owner-accepted contract (Task 4, SD-35..SD-46). Admin only (CONFIGURE_PLATFORM).

const LABELS: Record<SettingKey | 'coin_expiry_at' | 'manual_adjustment_approval_threshold', string> = {
  otp_validity_minutes: 'One-time code validity (minutes)',
  otp_max_failed_verifications: 'Failed code checks before a lock',
  otp_cooldown_minutes: 'Code lock cooling-off (minutes)',
  otp_requests_per_window: 'Code requests per window',
  otp_request_window_minutes: 'Code request window (minutes)',
  setup_link_validity_hours: 'Setup link validity (hours)',
  temporary_password_validity_hours: 'Temporary password validity (hours)',
  reset_token_validity_minutes: 'Reset token validity (minutes)',
  session_inactivity_staff_minutes: 'Staff inactivity timeout (minutes)',
  session_inactivity_participant_minutes: 'Participant inactivity timeout (minutes)',
  login_failures_per_account: 'Login failures per account',
  login_failures_per_ip: 'Login failures per address',
  login_failure_window_minutes: 'Login failure window (minutes)',
  reset_requests_per_account: 'Reset requests per account',
  reset_requests_per_ip: 'Reset requests per address',
  reset_request_window_minutes: 'Reset request window (minutes)',
  signups_per_ip: 'Sign-ups per address',
  signup_window_minutes: 'Sign-up window (minutes)',
  id_document_max_bytes: 'ID document size limit (bytes)',
  public_reads_per_ip: 'Public data reads per address',
  public_image_reads_per_ip: 'Public image reads per address',
  public_read_window_minutes: 'Public read window (minutes)',
  redemption_hold_expiry_minutes: 'Redemption hold expiry (minutes)',
  registration_hold_minutes: 'Unpaid registration hold (minutes)',
  accommodation_submissions_per_account: 'Accommodation applications per account',
  accommodation_submission_window_minutes: 'Accommodation application window (minutes)',
  redemption_scans_per_participant: 'Stall scans per participant',
  redemption_starts_per_participant: 'Redemptions started per participant',
  redemption_code_misses_per_stall: 'Unknown codes per stall',
  redemption_limit_window_minutes: 'Redemption limit window (minutes)',
  payment_pending_timeout_minutes: 'Payment pending timeout (minutes)',
  topup_initiations_per_participant: 'Top-ups started per participant',
  topup_initiation_window_minutes: 'Top-up limit window (minutes)',
  announcement_emails_per_minute: 'Announcement emails per minute (1 to 100)',
  coin_expiry_at: 'Coin expiry',
  manual_adjustment_approval_threshold: 'Approval threshold (coins)',
}

// The "Coins" group (slice 4.4a, plan 4.4 section 13) is rendered by hand below: it also holds the coin expiry.
const COIN_GROUP_KEYS: SettingKey[] = ['redemption_hold_expiry_minutes']

const GROUPS: Array<{ title: string; keys: SettingKey[]; hint?: string }> = [
  { title: 'One-time codes', keys: ['otp_validity_minutes', 'otp_max_failed_verifications', 'otp_cooldown_minutes', 'otp_requests_per_window', 'otp_request_window_minutes'] },
  { title: 'Credentials', keys: ['setup_link_validity_hours', 'temporary_password_validity_hours', 'reset_token_validity_minutes'] },
  { title: 'Sessions', keys: ['session_inactivity_staff_minutes', 'session_inactivity_participant_minutes'] },
  { title: 'Login limits', keys: ['login_failures_per_account', 'login_failures_per_ip', 'login_failure_window_minutes'] },
  { title: 'Password reset limits', keys: ['reset_requests_per_account', 'reset_requests_per_ip', 'reset_request_window_minutes'] },
  { title: 'Sign-up', keys: ['signups_per_ip', 'signup_window_minutes', 'id_document_max_bytes'] },
  { title: 'Public site limits', keys: ['public_reads_per_ip', 'public_image_reads_per_ip', 'public_read_window_minutes'] },
  // Slice 4.12a: the redemption limits (FR-RDM; adoption H-2).
  { title: 'Redemption limits', keys: ['redemption_scans_per_participant', 'redemption_starts_per_participant', 'redemption_code_misses_per_stall', 'redemption_limit_window_minutes'] },
  // Slice 4.6a1 (CK-13, FR-REG-13): 5 to 1,440 minutes; the server refuses anything else.
  {
    title: 'Registration',
    keys: ['registration_hold_minutes'],
    hint: 'How long places stay reserved while a participant pays. Unpaid orders then expire and their places return (FR-REG-13).',
  },
  // Slice 4.13a (AC-16, NFR-SEC-8): how often one account may submit accommodation applications.
  { title: 'Accommodation limits', keys: ['accommodation_submissions_per_account', 'accommodation_submission_window_minutes'] },
  // Slice 4.5 (PY-18, FR-PAY-11): 5 to 1,440 minutes; the server refuses anything else.
  { title: 'Payments', keys: ['payment_pending_timeout_minutes'] },
  // Slice 4.11a1a (TU-15, NFR-SEC-8): how often one participant may start a top-up. The rate and the amount limits are 4.11a1b's.
  { title: 'Top-up limits', keys: ['topup_initiations_per_participant', 'topup_initiation_window_minutes'] },
  // Slice 4.7b1 (AN-9, FR-CNT-11): the rate at which an announcement email is queued; 1 to 100 a minute.
  { title: 'Email', keys: ['announcement_emails_per_minute'] },
]

const WHOLE_NUMBER = /^-?\d+$/

// Slice 4.4a: the coin expiry is entered as an India Standard Time wall clock (datetime-local) and sent with
// its +05:30 offset, because the API requires an offset (plan 4.4 section 7). "No expiry" sends null.
const IST_OFFSET = '+05:30'
const IST_INPUT = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/
const NO_EXPIRY_WARNING = 'No coin expiry is set: coins stay spendable indefinitely. Set one to stop spending at a chosen moment (FR-TOP-19b).'

interface CoinInput {
  none: boolean
  at: string
}
/** The wall-clock text (IST) of a stored instant, to the minute. */
function toIstInput(iso: string | null): string {
  const ms = iso === null ? NaN : Date.parse(iso)
  return Number.isNaN(ms) ? '' : new Date(ms + 330 * 60_000).toISOString().slice(0, 16)
}
const toCoinInput = (iso: string | null): CoinInput => ({ none: iso === null, at: toIstInput(iso) })
const fromCoinInput = (c: CoinInput): string | null => (c.none ? null : `${c.at}:00${IST_OFFSET}`)

// Slice 4.4b (plan 3.4, 12): the Coin Manager approval threshold, an integer from 0 to 1,000,000,000 or none (null).
interface ThresholdInput {
  none: boolean
  value: string
}
const toThreshold = (n: number | null | undefined): ThresholdInput => ({ none: n === null || n === undefined, value: n === null || n === undefined ? '' : String(n) })
const NO_THRESHOLD_WARNING = 'No approval threshold is set: every Coin Manager adjustment waits for Admin approval.'
const isPast = (iso: string | null) => iso !== null && Date.parse(iso) < Date.now()

type Loaded = { values: ConfigValues; version: number }
type Load = { kind: 'loading' } | { kind: 'error'; message: string; noAccess: boolean } | { kind: 'ready'; loaded: Loaded }

export function Settings() {
  return <NavGate path="/settings">{() => <SettingsPage />}</NavGate>
}

function SettingsPage() {
  const [load, setLoad] = useState<Load>({ kind: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let cancelled = false
    setLoad({ kind: 'loading' })
    getConfig()
      .then((r) => {
        if (!cancelled) setLoad({ kind: 'ready', loaded: { values: r.config, version: r.version } })
      })
      .catch((error: unknown) => {
        if (cancelled) return
        if (!(error instanceof ApiError)) return setLoad({ kind: 'error', message: 'Something went wrong. Try again.', noAccess: false })
        const shown = presentError(error)
        setLoad({ kind: 'error', message: shown.action === 'no-access' ? error.message : shown.message, noAccess: shown.action === 'no-access' })
      })
    return () => {
      cancelled = true
    }
  }, [attempt])

  return (
    <>
      <PageHeading>Settings</PageHeading>
      <SettingsNav />
      {load.kind === 'loading' && <Loading />}
      {load.kind === 'error' && <ErrorState message={load.message} onRetry={load.noAccess ? undefined : () => setAttempt((n) => n + 1)} />}
      {load.kind === 'ready' && <SettingsForm key={`${attempt}`} loaded={load.loaded} />}
    </>
  )
}

const toText = (values: ConfigValues): Record<SettingKey, string> =>
  Object.fromEntries(SETTING_KEYS.map((k) => [k, String(values[k])])) as Record<SettingKey, string>

function SettingsForm({ loaded: initial }: { loaded: Loaded }) {
  const [loaded, setLoaded] = useState(initial)
  const [text, setText] = useState(() => toText(initial.values))
  const [coin, setCoin] = useState(() => toCoinInput(initial.values.coin_expiry_at))
  const [thr, setThr] = useState(() => toThreshold(initial.values.manual_adjustment_approval_threshold))
  const [reason, setReason] = useState('')
  const [local, setLocal] = useState<Record<string, string>>({})
  const [conflict, setConflict] = useState<{ n: number; keys: string[] } | null>(null)
  const [confirming, setConfirming] = useState<Partial<ConfigValues> | null>(null)
  const [toast, setToast] = useState('')
  const form = useApiForm([...SETTING_KEYS, 'coin_expiry_at', 'manual_adjustment_approval_threshold', 'reason', 'version'])
  const sent = useRef(0)

  /** Parse the inputs and return only the keys that differ from what was loaded. */
  function collect(): { changes: Partial<ConfigValues>; errors: Record<string, string> } {
    const changes: Partial<ConfigValues> = {}
    const errors: Record<string, string> = {}
    for (const key of SETTING_KEYS) {
      const raw = text[key].trim()
      if (!WHOLE_NUMBER.test(raw) || !Number.isSafeInteger(Number(raw))) {
        errors[key] = 'Enter a whole number.'
        continue
      }
      if (Number(raw) !== loaded.values[key]) changes[key] = Number(raw)
    }
    if (!coin.none && !IST_INPUT.test(coin.at)) errors.coin_expiry_at = 'Enter a date and time, or choose No expiry.'
    else {
      const base = toCoinInput(loaded.values.coin_expiry_at)
      if (coin.none !== base.none || (!coin.none && coin.at !== base.at)) changes.coin_expiry_at = fromCoinInput(coin)
    }
    const thrBase = toThreshold(loaded.values.manual_adjustment_approval_threshold)
    if (!thr.none && !(/^\d{1,10}$/.test(thr.value.trim()) && Number(thr.value) <= 1_000_000_000)) errors.manual_adjustment_approval_threshold = 'Enter a whole number from 0 to 1,000,000,000, or choose No threshold.'
    else if (thr.none !== thrBase.none || (!thr.none && Number(thr.value) !== Number(thrBase.value))) changes.manual_adjustment_approval_threshold = thr.none ? null : Number(thr.value)
    return { changes, errors }
  }

  async function save(changes: Partial<ConfigValues>) {
    let saved: Loaded | null = null
    const ok = await form.run(async () => {
      try {
        const r = await patchConfig(loaded.version, reason.trim(), changes)
        saved = { values: r.config, version: r.version }
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          // Reload the current values and say which settings someone else changed; the user's edits are kept.
          try {
            const fresh = await getConfig()
            sent.current += 1
            setConflict({ n: sent.current, keys: differingKeys(loaded.values, fresh.config) })
            setLoaded({ values: fresh.config, version: fresh.version })
            // Fields the user did not edit adopt the fresh values; edited ones are kept.
            setText((cur) => rebaseText(cur, toText(loaded.values), toText(fresh.config)))
            setCoin((cur) => rebaseCoin(cur, toCoinInput(loaded.values.coin_expiry_at), toCoinInput(fresh.config.coin_expiry_at)))
            setThr((cur) => (cur.none === toThreshold(loaded.values.manual_adjustment_approval_threshold).none && cur.value === toThreshold(loaded.values.manual_adjustment_approval_threshold).value ? toThreshold(fresh.config.manual_adjustment_approval_threshold) : cur))
          } catch {
            /* the 409 message below still shows */
          }
        }
        throw error
      }
    })
    if (ok && saved !== null) {
      const next: Loaded = saved
      setLoaded(next)
      setText(toText(next.values))
      setCoin(toCoinInput(next.values.coin_expiry_at))
      setThr(toThreshold(next.values.manual_adjustment_approval_threshold))
      setReason('')
      setToast('')
      window.setTimeout(() => setToast(`Settings saved. Now at version ${next.version}.`), 50)
    }
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    setConflict(null)
    const { changes, errors } = collect()
    if (reason.trim() === '') errors.reason = 'A reason is required.'
    if (Object.keys(errors).length === 0 && Object.keys(changes).length === 0) {
      form.clearErrors()
      setLocal({})
      form.setFormError('Change at least one setting.')
      return
    }
    setLocal(errors)
    if (Object.keys(errors).length > 0) {
      form.clearErrors()
      window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
      return
    }
    // Saving an instant that has already passed closes spending at once (FR-TOP-19b): ask first.
    if (typeof changes.coin_expiry_at === 'string' && isPast(changes.coin_expiry_at)) {
      setConfirming(changes)
      return
    }
    await save(changes)
  }

  const errorOf = (key: string) => local[key] ?? form.fieldErrors[key]
  const closed = isPast(loaded.values.coin_expiry_at)
  const draftPast = !coin.none && IST_INPUT.test(coin.at) && isPast(fromCoinInput(coin))

  return (
    <>
      <form ref={form.formRef} onSubmit={onSubmit} noValidate>
        <p>Version {loaded.version}. Only the settings you change are sent, together with the reason.</p>
        {GROUPS.map((group) => (
          <fieldset key={group.title}>
            <legend>{group.title}</legend>
            {group.hint && <p className="hint">{group.hint}</p>}
            {group.keys.map((key) => (
              <Field key={key} id={`setting-${key}`} label={LABELS[key]} value={text[key]} onChange={(v) => setText((t) => ({ ...t, [key]: v }))} error={errorOf(key)} autoComplete="off" inputMode="numeric" />
            ))}
          </fieldset>
        ))}
        <fieldset>
          <legend>Coins</legend>
          <Field
            id="setting-coin_expiry_at"
            label={LABELS.coin_expiry_at}
            type="datetime-local"
            value={coin.at}
            onChange={(v) => setCoin((c) => ({ ...c, at: v }))}
            error={errorOf('coin_expiry_at')}
            disabled={coin.none}
            hint={`India Standard Time (UTC${IST_OFFSET}). Spending stops at this moment.${loaded.values.coin_expiry_at === null ? '' : ` Saved: ${formatInstant(loaded.values.coin_expiry_at)} (${loaded.values.coin_expiry_at}).`}`}
          />
          <div className="field">
            <label htmlFor="setting-coin_expiry_none">
              <input id="setting-coin_expiry_none" type="checkbox" checked={coin.none} onChange={(e) => setCoin((c) => ({ ...c, none: e.target.checked }))} /> No expiry
            </label>
          </div>
          <div role="status">
            {coin.none && <p className="form-error">{NO_EXPIRY_WARNING}</p>}
            {closed && <p className="form-error">Coin spending is closed</p>}
            {draftPast && <p className="hint">This time has already passed: saving it closes spending immediately.</p>}
          </div>
          <Field
            id="setting-manual_adjustment_approval_threshold"
            label={LABELS.manual_adjustment_approval_threshold}
            value={thr.value}
            onChange={(v) => setThr((t) => ({ ...t, value: v }))}
            error={errorOf('manual_adjustment_approval_threshold')}
            disabled={thr.none}
            autoComplete="off"
            inputMode="numeric"
            hint="A Coin Manager adjustment above this many coins waits for Admin approval; at or below it applies at once. 0 makes every one wait. Reversals always wait."
          />
          <div className="field">
            <label htmlFor="setting-threshold_none">
              <input id="setting-threshold_none" type="checkbox" checked={thr.none} onChange={(e) => setThr((t) => ({ ...t, none: e.target.checked }))} /> No threshold
            </label>
          </div>
          <div role="status">{thr.none && <p className="form-error">{NO_THRESHOLD_WARNING}</p>}</div>
          {COIN_GROUP_KEYS.map((key) => (
            <Field key={key} id={`setting-${key}`} label={LABELS[key]} value={text[key]} onChange={(v) => setText((t) => ({ ...t, [key]: v }))} error={errorOf(key)} autoComplete="off" inputMode="numeric" />
          ))}
        </fieldset>
        <ReasonField id="setting-reason" value={reason} onChange={setReason} error={errorOf('reason')} lead="Required. It is recorded in the audit log." />
        {conflict && <ConflictNotice key={conflict.n} keys={conflict.keys} labels={LABELS} />}
        {!conflict && <FormError message={form.formError ?? form.fieldErrors.version ?? null} />}
        <RetryAfter message={form.retry.message} wait={form.retry.wait} />
        <Toast message={toast} />
        <p>
          <button type="submit" disabled={form.disabled}>
            Save settings
          </button>
        </p>
      </form>
      <Dialog open={confirming !== null} title="Spending closes immediately" onClose={() => setConfirming(null)}>
        <p role="note" className="form-error">
          The coin expiry you entered has already passed. Saving it stops every new coin spend straight away.
        </p>
        <p>
          <button
            type="button"
            onClick={() => {
              const changes = confirming
              setConfirming(null)
              if (changes !== null) void save(changes)
            }}
          >
            Save and close spending
          </button>{' '}
          <button type="button" className="button-secondary" onClick={() => setConfirming(null)}>
            Cancel
          </button>
        </p>
      </Dialog>
    </>
  )
}

/** The settings whose values differ between two loads (shown after a 409). */
function differingKeys(a: ConfigValues, b: ConfigValues): string[] {
  return [...SETTING_KEYS, 'coin_expiry_at' as const, 'manual_adjustment_approval_threshold' as const].filter((k) => (a[k] ?? null) !== (b[k] ?? null))
}

function rebaseText(cur: Record<SettingKey, string>, old: Record<SettingKey, string>, fresh: Record<SettingKey, string>) {
  return Object.fromEntries(SETTING_KEYS.map((k) => [k, cur[k] === old[k] ? fresh[k] : cur[k]])) as Record<SettingKey, string>
}
function rebaseCoin(cur: CoinInput, old: CoinInput, fresh: CoinInput): CoinInput {
  return cur.none === old.none && cur.at === old.at ? fresh : cur
}
