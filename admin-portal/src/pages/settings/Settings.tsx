import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { getConfig, patchConfig, SETTING_KEYS } from '../../api/config'
import type { SettingKey, Settings as SettingsValues } from '../../api/config'
import { ApiError } from '../../api/errors'
import { presentError } from '../../api/messages'
import { Field } from '../../components/Field'
import { ReasonField } from '../../components/ReasonField'
import { FormError } from '../../components/FormError'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { RetryAfter } from '../../components/RetryAfter'
import { ErrorState, Loading } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { useApiForm } from '../../hooks/useApiForm'
import { SettingsNav } from './festivalShared'

// Owner-accepted contract (Task 4, SD-35..SD-46). Admin only (CONFIGURE_PLATFORM).

const LABELS: Record<SettingKey, string> = {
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
}

const GROUPS: Array<{ title: string; keys: SettingKey[] }> = [
  { title: 'One-time codes', keys: ['otp_validity_minutes', 'otp_max_failed_verifications', 'otp_cooldown_minutes', 'otp_requests_per_window', 'otp_request_window_minutes'] },
  { title: 'Credentials', keys: ['setup_link_validity_hours', 'temporary_password_validity_hours', 'reset_token_validity_minutes'] },
  { title: 'Sessions', keys: ['session_inactivity_staff_minutes', 'session_inactivity_participant_minutes'] },
  { title: 'Login limits', keys: ['login_failures_per_account', 'login_failures_per_ip', 'login_failure_window_minutes'] },
  { title: 'Password reset limits', keys: ['reset_requests_per_account', 'reset_requests_per_ip', 'reset_request_window_minutes'] },
  { title: 'Sign-up', keys: ['signups_per_ip', 'signup_window_minutes', 'id_document_max_bytes'] },
  { title: 'Public site limits', keys: ['public_reads_per_ip', 'public_image_reads_per_ip', 'public_read_window_minutes'] },
]

const WHOLE_NUMBER = /^-?\d+$/

type Loaded = { values: SettingsValues; version: number }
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
      {load.kind === 'ready' && <SettingsForm key={`${attempt}`} loaded={load.loaded} onReload={() => setAttempt((n) => n + 1)} />}
    </>
  )
}

const toText = (values: SettingsValues): Record<SettingKey, string> =>
  Object.fromEntries(SETTING_KEYS.map((k) => [k, String(values[k])])) as Record<SettingKey, string>

function SettingsForm({ loaded: initial, onReload }: { loaded: Loaded; onReload: () => void }) {
  const [loaded, setLoaded] = useState(initial)
  const [text, setText] = useState(() => toText(initial.values))
  const [reason, setReason] = useState('')
  const [local, setLocal] = useState<Record<string, string>>({})
  const [stale, setStale] = useState(false)
  const [toast, setToast] = useState('')
  const form = useApiForm([...SETTING_KEYS, 'reason', 'version'])
  const staleRef = useRef<HTMLParagraphElement>(null)

  useEffect(() => {
    if (stale) staleRef.current?.focus()
  }, [stale])

  /** Parse the inputs and return only the keys that differ from what was loaded. */
  function collect(): { changes: Partial<SettingsValues>; errors: Record<string, string> } {
    const changes: Partial<SettingsValues> = {}
    const errors: Record<string, string> = {}
    for (const key of SETTING_KEYS) {
      const raw = text[key].trim()
      if (!WHOLE_NUMBER.test(raw) || !Number.isSafeInteger(Number(raw))) {
        errors[key] = 'Enter a whole number.'
        continue
      }
      if (Number(raw) !== loaded.values[key]) changes[key] = Number(raw)
    }
    return { changes, errors }
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    setStale(false)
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
    let saved: { values: SettingsValues; version: number } | null = null
    const ok = await form.run(async () => {
      try {
        const r = await patchConfig(loaded.version, reason.trim(), changes)
        saved = { values: r.config, version: r.version }
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) setStale(true)
        throw error
      }
    })
    if (ok && saved !== null) {
      const next: Loaded = saved
      setLoaded(next)
      setText(toText(next.values))
      setReason('')
      setToast('')
      window.setTimeout(() => setToast(`Settings saved. Now at version ${next.version}.`), 50)
    }
  }

  const errorOf = (key: string) => local[key] ?? form.fieldErrors[key]

  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <p>Version {loaded.version}. Only the settings you change are sent, together with the reason.</p>
      {GROUPS.map((group) => (
        <fieldset key={group.title}>
          <legend>{group.title}</legend>
          {group.keys.map((key) => (
            <Field key={key} id={`setting-${key}`} label={LABELS[key]} value={text[key]} onChange={(v) => setText((t) => ({ ...t, [key]: v }))} error={errorOf(key)} autoComplete="off" inputMode="numeric" />
          ))}
        </fieldset>
      ))}
      <ReasonField id="setting-reason" value={reason} onChange={setReason} error={errorOf('reason')} lead="Required. It is recorded in the audit log." />
      {stale && (
        <div role="alert" className="form-error">
          <p ref={staleRef} tabIndex={-1}>
            Changed elsewhere — reload to see the current settings. Your edits on this screen will be discarded.
          </p>
          <button type="button" onClick={onReload}>
            Reload
          </button>
        </div>
      )}
      {!stale && <FormError message={form.formError} />}
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <Toast message={toast} />
      <p>
        <button type="submit" disabled={form.disabled}>
          Save settings
        </button>
      </p>
    </form>
  )
}
