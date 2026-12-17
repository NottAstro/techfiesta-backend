import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { createGenderOption, listGenderOptions, patchGenderOption } from '../../api/accommodation'
import type { GenderOption, GenderOptionChanges } from '../../api/accommodation'
import { DataTable } from '../../components/DataTable'
import { Dialog } from '../../components/Dialog'
import { Field } from '../../components/Field'
import { ReasonField } from '../../components/ReasonField'
import { FormError } from '../../components/FormError'
import { RetryAfter } from '../../components/RetryAfter'
import { Empty } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { useApiForm } from '../../hooks/useApiForm'
import { AccommodationShell, LoadView, useAccommodationLoad } from './shared'
import { useDelayedToast } from '../../hooks/useDelayedToast'

// Plan section 14, "Gender options tab": list, add (code and label), edit label and order, deactivate (never
// delete). The values come from the hostel office (ED-C5); nothing is seeded. A person's gender is not shown here.

export const EMPTY_LIST_BANNER = 'Applications cannot open until gender options are set'

const CODE = /^[A-Z][A-Z0-9_]{0,23}$/
const WHOLE = /^\d+$/

type Dialogue = { kind: 'add' } | { kind: 'edit'; option: GenderOption } | { kind: 'toggle'; option: GenderOption }

export function GenderOptions() {
  return (
    <AccommodationShell title="Gender options">
      <OptionsBody />
    </AccommodationShell>
  )
}

function OptionsBody() {
  const { load, reload } = useAccommodationLoad(listGenderOptions, [])
  const [dialogue, setDialogue] = useState<Dialogue | null>(null)
  const [busy, setBusy] = useState(false)
  const [toast, notify] = useDelayedToast()
  const close = () => setDialogue(null)
  return (
    <>
      <p>
        <button type="button" onClick={() => setDialogue({ kind: 'add' })}>
          Add gender option
        </button>
      </p>
      <LoadView load={load} reload={reload}>
        {(options) => {
          const sorted = [...options].sort((a, b) => a.display_order - b.display_order || a.code.localeCompare(b.code))
          const anyActive = options.some((o) => o.active)
          return (
            <>
              {!anyActive && (
                <p role="alert" className="form-error">
                  {EMPTY_LIST_BANNER}
                </p>
              )}
              {options.length === 0 ? (
                <Empty>No gender options yet.</Empty>
              ) : (
                <DataTable
                  caption="Gender options"
                  rows={sorted}
                  rowKey={(o) => o.code}
                  columns={[
                    { header: 'Code', cell: (o) => o.code },
                    { header: 'Label', cell: (o) => o.label },
                    { header: 'Order', cell: (o) => String(o.display_order) },
                    { header: 'Offered', cell: (o) => (o.active ? 'Yes' : 'No (deactivated)') },
                    { header: 'Capacity (people)', cell: (o) => (o.capacity === null ? 'Not set' : String(o.capacity)) },
                    { header: 'Held or accepted', cell: (o) => String(o.held) },
                    { header: 'Free', cell: (o) => (o.free === null ? 'Not set' : String(o.free)) },
                    {
                      header: 'Actions',
                      cell: (o) => (
                        <>
                          <button type="button" className="button-secondary" aria-label={`Edit ${o.label}`} onClick={() => setDialogue({ kind: 'edit', option: o })}>
                            Edit
                          </button>{' '}
                          <button type="button" className="button-secondary" aria-label={`${o.active ? 'Deactivate' : 'Reactivate'} ${o.label}`} onClick={() => setDialogue({ kind: 'toggle', option: o })}>
                            {o.active ? 'Deactivate' : 'Reactivate'}
                          </button>
                        </>
                      ),
                    },
                  ]}
                />
              )}
            </>
          )
        }}
      </LoadView>
      <Toast message={toast} />
      <Dialog
        open={dialogue !== null}
        title={dialogue === null ? '' : dialogue.kind === 'add' ? 'Add gender option' : dialogue.kind === 'edit' ? `Edit ${dialogue.option.label}` : `${dialogue.option.active ? 'Deactivate' : 'Reactivate'} ${dialogue.option.label}`}
        onClose={() => !busy && close()}
        dismissOnEscape={!busy}
      >
        {dialogue !== null && (
          <OptionForm
            key={dialogue.kind === 'add' ? 'add' : `${dialogue.kind}-${dialogue.option.code}`}
            dialogue={dialogue}
            onBusy={setBusy}
            onCancel={close}
            onDone={(message) => {
              close()
              notify(message)
              reload()
            }}
          />
        )}
      </Dialog>
    </>
  )
}

function OptionForm({ dialogue, onBusy, onCancel, onDone }: { dialogue: Dialogue; onBusy: (b: boolean) => void; onCancel: () => void; onDone: (message: string) => void }) {
  const option = dialogue.kind === 'add' ? null : dialogue.option
  const form = useApiForm(['code', 'label', 'display_order', 'capacity', 'reason', 'active', 'version'])
  const [code, setCode] = useState('')
  const [label, setLabel] = useState(option?.label ?? '')
  const [order, setOrder] = useState(String(option?.display_order ?? 0))
  const [capacity, setCapacity] = useState(option?.capacity == null ? '' : String(option.capacity))
  const [reason, setReason] = useState('')
  const [local, setLocal] = useState<Record<string, string>>({})
  const was = option?.capacity == null ? '' : String(option.capacity)
  const capacityChanged = capacity.trim() !== was

  useEffect(() => {
    onBusy(form.busy)
    return () => onBusy(false)
  }, [form.busy, onBusy])

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    const errors: Record<string, string> = {}
    const toggle = dialogue.kind === 'toggle'
    if (dialogue.kind === 'add' && !CODE.test(code.trim())) errors.code = 'Use capital letters, digits and underscores, starting with a letter (up to 24 characters).'
    if (!toggle) {
      if (label.trim() === '' || label.trim().length > 60) errors.label = 'Enter a label of 1 to 60 characters.'
      if (!WHOLE.test(order.trim()) || Number(order.trim()) > 1000) errors.display_order = 'Enter a whole number from 0 to 1000.'
      // A limit can be raised, lowered (never below the people held) or set, but not removed.
      if (capacity.trim() === '' ? was !== '' : !WHOLE.test(capacity.trim()) || Number(capacity.trim()) > 100000) errors.capacity = 'Enter a whole number of people from 0 to 100000.'
      else if (dialogue.kind === 'edit' && capacityChanged && reason.trim() === '') errors.reason = 'A reason is required to change the capacity.'
    }
    setLocal(errors)
    if (Object.keys(errors).length > 0) {
      form.clearErrors()
      window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
      return
    }
    if (dialogue.kind === 'edit' && label.trim() === dialogue.option.label && Number(order.trim()) === dialogue.option.display_order && !capacityChanged) {
      form.clearErrors()
      form.setFormError('Change the label, the order or the capacity.')
      return
    }
    let message = ''
    const ok = await form.run(async () => {
      if (dialogue.kind === 'add') {
        await createGenderOption({ code: code.trim(), label: label.trim(), display_order: Number(order.trim()), ...(capacity.trim() === '' ? {} : { capacity: Number(capacity.trim()) }) })
        message = `Added ${label.trim()}.`
      } else if (dialogue.kind === 'toggle') {
        await patchGenderOption(dialogue.option.code, { version: dialogue.option.version, active: !dialogue.option.active })
        message = `${dialogue.option.label} ${dialogue.option.active ? 'deactivated' : 'reactivated'}.`
      } else {
        const body: GenderOptionChanges = { version: dialogue.option.version }
        if (label.trim() !== dialogue.option.label) body.label = label.trim()
        if (Number(order.trim()) !== dialogue.option.display_order) body.display_order = Number(order.trim())
        if (capacityChanged) {
          body.capacity = Number(capacity.trim())
          body.reason = reason.trim()
        }
        await patchGenderOption(dialogue.option.code, body)
        message = `Saved ${label.trim()}.`
      }
    })
    if (ok) onDone(message)
  }

  const errorOf = (k: string) => local[k] ?? form.fieldErrors[k]
  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      {dialogue.kind === 'toggle' ? (
        <p>{dialogue.option.active ? `${dialogue.option.label} will no longer be offered on the application form.` : `${dialogue.option.label} will be offered again.`}</p>
      ) : (
        <>
          {dialogue.kind === 'add' && (
            <Field id="gender-code" label="Code" value={code} onChange={setCode} error={errorOf('code')} autoComplete="off" hint="Capital letters, digits and underscores. It cannot be changed later." />
          )}
          <Field id="gender-label" label="Label" value={label} onChange={setLabel} error={errorOf('label')} autoComplete="off" hint="Shown on the application form. 1 to 60 characters." />
          <Field id="gender-order" label="Display order" value={order} onChange={setOrder} error={errorOf('display_order')} autoComplete="off" inputMode="numeric" hint="0 to 1000. Lower numbers come first." />
          <Field
            id="gender-capacity"
            label="Capacity (people)"
            value={capacity}
            onChange={setCapacity}
            error={errorOf('capacity')}
            autoComplete="off"
            inputMode="numeric"
            hint={option === null ? 'The most people of this gender who can be accepted. Required before booking can open.' : `The most people of this gender who can be accepted. It cannot be set below the ${option.held} held.`}
          />
          {dialogue.kind === 'edit' && capacityChanged && <ReasonField id="gender-reason" value={reason} onChange={setReason} error={errorOf('reason')} lead="Required when the capacity changes. It is recorded in the audit log." />}
        </>
      )}
      <FormError message={form.formError ?? form.fieldErrors.active ?? form.fieldErrors.version ?? null} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>
          {dialogue.kind === 'add' ? 'Add' : dialogue.kind === 'toggle' ? (dialogue.option.active ? 'Deactivate' : 'Reactivate') : 'Save'}
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onCancel}>
          Cancel
        </button>
      </p>
    </form>
  )
}
