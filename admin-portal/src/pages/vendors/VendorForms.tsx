import { useState } from 'react'
import type { FormEvent } from 'react'
import { createVendor, updateVendor, vendorOf, LOCATION_MAX, NAME_MAX } from '../../api/redemption'
import type { VendorRecord } from '../../api/redemption'
import type { AccountSummary } from '../../api/accounts'
import { Dialog } from '../../components/Dialog'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { RetryAfter } from '../../components/RetryAfter'
import { useApiForm } from '../../hooks/useApiForm'
import { StaleNotice } from '../coins/coinShared'

interface Props {
  /** Open for a new stall (no `vendor`) or to edit one. */
  mode: { kind: 'create'; accounts: AccountSummary[] } | { kind: 'edit'; vendor: VendorRecord } | null
  onClose: () => void
  onSaved: (vendor: VendorRecord, created: boolean) => void
  onStale: () => void
}

/** Create a stall for a VENDOR account that has none, or edit one. An edit sends only the changed fields plus the
 *  `version` it was opened at; a 409 on `version` means another Admin saved first and is shown inline. */
export function VendorFormDialog({ mode, onClose, onSaved, onStale }: Props) {
  const [busy, setBusy] = useState(false)
  return (
    <Dialog
      open={mode !== null}
      title={mode?.kind === 'edit' ? `Edit ${mode.vendor.stall_name}` : 'Create a stall'}
      onClose={() => { if (!busy) onClose() }}
      dismissOnBackdrop={!busy}
      dismissOnEscape={!busy}
    >
      {mode && <VendorForm mode={mode} onClose={onClose} onSaved={onSaved} onStale={onStale} onBusy={setBusy} />}
    </Dialog>
  )
}

function VendorForm({ mode, onClose, onSaved, onStale, onBusy }: { mode: NonNullable<Props['mode']>; onClose: () => void; onSaved: Props['onSaved']; onStale: () => void; onBusy: (b: boolean) => void }) {
  const form = useApiForm(['account_id', 'stall_name', 'location', 'operating_hours', 'version'])
  const base = mode.kind === 'edit' ? mode.vendor : null
  const [account, setAccount] = useState('')
  const [name, setName] = useState(base?.stall_name ?? '')
  const [location, setLocation] = useState(base?.location ?? '')
  const [hours, setHours] = useState(base?.operating_hours ?? '')
  const [errors, setErrors] = useState<Record<string, string>>({})
  const stale = form.fieldErrors.version !== undefined // 409 on `version`: another Admin saved first

  async function submit(event: FormEvent) {
    event.preventDefault()
    const next: Record<string, string> = {}
    if (mode.kind === 'create' && account === '') next.account_id = 'Choose the Vendor account for this stall.'
    if (name.trim() === '' || name.trim().length > NAME_MAX) next.stall_name = `Enter a stall name of 1 to ${NAME_MAX} characters.`
    if (location.trim().length > LOCATION_MAX) next.location = `At most ${LOCATION_MAX} characters.`
    if (hours.trim().length > LOCATION_MAX) next.operating_hours = `At most ${LOCATION_MAX} characters.`
    setErrors(next)
    if (Object.keys(next).length > 0) {
      form.clearErrors()
      window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
      return
    }
    const changes: { stall_name?: string; location?: string; operating_hours?: string } = {}
    if (mode.kind === 'edit') {
      const v = mode.vendor
      if (name.trim() !== v.stall_name) changes.stall_name = name.trim()
      if (location.trim() !== v.location) changes.location = location.trim()
      if (hours.trim() !== v.operating_hours) changes.operating_hours = hours.trim()
      if (Object.keys(changes).length === 0) {
        form.clearErrors()
        form.setFormError('Nothing has changed.')
        return
      }
    }
    let saved: VendorRecord | undefined
    onBusy(true)
    const ok = await form.run(async () => {
      if (mode.kind === 'create') {
        saved = vendorOf(await createVendor({ account_id: Number(account), stall_name: name.trim(), location: location.trim(), operating_hours: hours.trim() }))
        return
      }
      saved = vendorOf(await updateVendor(mode.vendor.ref, { ...changes, version: mode.vendor.version }))
    })
    onBusy(false)
    if (ok && saved) {
      onSaved(saved, mode.kind === 'create')
      onClose()
    }
  }

  const err = (n: string) => errors[n] ?? form.fieldErrors[n]
  return (
    <form ref={form.formRef} onSubmit={submit} noValidate aria-label={mode.kind === 'edit' ? 'Edit stall' : 'Create stall'}>
      {mode.kind === 'create' && (
        <SelectField
          id="vendor-account"
          label="Vendor account"
          value={account}
          onChange={setAccount}
          error={err('account_id')}
          options={[{ value: '', label: 'Choose an account' }, ...mode.accounts.map((a) => ({ value: String(a.id), label: `${a.name}${a.email ? ` (${a.email})` : ''}` }))]}
        />
      )}
      <Field id="vendor-name" label="Stall name" value={name} onChange={setName} error={err('stall_name')} autoComplete="off" />
      <Field id="vendor-location" label="Location" value={location} onChange={setLocation} error={err('location')} autoComplete="off" />
      <Field id="vendor-hours" label="Operating hours" value={hours} onChange={setHours} error={err('operating_hours')} hint="Shown to participants; it does not refuse a collection." autoComplete="off" />
      {stale && (
        <>
          <StaleNotice text="Another change to this stall was saved first. Nothing of yours was saved. Reload the list to see the current values, then edit again." />
          <p>
            <button type="button" onClick={onStale}>
              Reload the list
            </button>
          </p>
        </>
      )}
      <FormError message={stale ? null : form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>
          {mode.kind === 'edit' ? 'Save' : 'Create stall'}
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onClose}>
          Cancel
        </button>
      </p>
    </form>
  )
}
