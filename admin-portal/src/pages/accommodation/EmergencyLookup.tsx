import { useState } from 'react'
import type { FormEvent } from 'react'
import { downloadEmergencySheet, emergencySheetFilename, lookupWelfare, recordDisclosure, WELFARE_PURPOSES } from '../../api/accommodation'
import type { LookupWelfare, WelfarePurpose } from '../../api/accommodation'
import { saveBlob } from '../../api/blobs'
import { ApiError } from '../../api/errors'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { ReasonDialog } from '../../components/ReasonDialog'
import { RetryAfter } from '../../components/RetryAfter'
import { Loading } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { useApiForm } from '../../hooks/useApiForm'
import { NoteField, WelfareAccessForm } from './WelfareAccessForm'
import { AccommodationShell, errorMessage, stateLabel } from './shared'
import { useDelayedToast } from '../../hooks/useDelayedToast'

// ED-33: an emergency lookup of ONE person's welfare information, and a record that information was shared outside
// the system. 4.13d (owner decision D5): the offline emergency sheet, for use if the network fails. All are logged;
// the portal keeps no result anywhere but in this page's state.

export function EmergencyLookup() {
  return (
    <AccommodationShell title="Emergency lookup">
      <LookupSection />
      <EmergencySheetSection />
      <DisclosureSection />
    </AccommodationShell>
  )
}

function LookupSection() {
  const [uid, setUid] = useState('')
  const [uidError, setUidError] = useState('')
  const [state, setState] = useState<{ kind: 'idle' } | { kind: 'loading' } | { kind: 'shown'; items: LookupWelfare[] }>({ kind: 'idle' })
  const [problem, setProblem] = useState<{ message: string; fields: Record<string, string>; wait: number | null } | null>(null)
  const declared = (d: { status: string; description: string | null }) => (d.status === 'DECLARED' ? (d.description ?? 'Declared') : 'None declared')

  async function run(access: { purpose: WelfarePurpose; note: string }) {
    setProblem(null)
    setState({ kind: 'loading' })
    try {
      setState({ kind: 'shown', items: await lookupWelfare(uid.trim(), access) })
    } catch (error) {
      setState({ kind: 'idle' })
      if (error instanceof ApiError) {
        setProblem({ message: errorMessage(error).message, fields: error.errors, wait: error.code === 'RATE_LIMITED' ? (error.retryAfter ?? null) : null })
        if (error.errors.uid) setUidError(error.errors.uid)
      } else setProblem({ message: 'Something went wrong. Try again.', fields: {}, wait: null })
    }
  }

  return (
    <section aria-labelledby="acm-lookup-title">
      <h2 id="acm-lookup-title">Look up one person</h2>
      <p>Enter one Unique User ID. You see that person&rsquo;s current declaration on their active application only. There is no list here.</p>
      <WelfareAccessForm
        idPrefix="acm-lookup"
        submitLabel="Look up"
        busy={state.kind === 'loading'}
        error={problem?.message ?? null}
        errors={problem?.fields ?? {}}
        onSubmit={(access) => void run(access)}
        validateExtra={() => {
          if (uid.trim() === '') {
            setUidError('Enter the Unique User ID of one person.')
            return false
          }
          setUidError('')
          return true
        }}
      >
        <Field id="acm-lookup-uid" label="Unique User ID" value={uid} onChange={setUid} error={uidError || undefined} autoComplete="off" />
      </WelfareAccessForm>
      {problem?.wait != null && <p role="status">Too many lookups. Try again in {problem.wait} seconds.</p>}
      {state.kind === 'loading' && <Loading label="Looking up…" />}
      {state.kind === 'shown' && (
        <>
          {state.items.length === 0 ? (
            <p>This person has no active application, so there is no welfare information to show.</p>
          ) : (
            <ul className="plain-list">
              {state.items.map((w) => (
                <li key={`${w.application_ref}-${w.account_id}`}>
                  <h3>
                    {w.application_ref} ({stateLabel(w.application_state)})
                  </h3>
                  <dl className="summary">
                    <dt>Medical</dt>
                    <dd>{declared(w.medical)}</dd>
                    <dt>Accessibility</dt>
                    <dd>{declared(w.accessibility)}</dd>
                    <dt>Travelling from</dt>
                    <dd>{w.travelling_from ?? 'Not recorded'}</dd>
                    <dt>Emergency contact</dt>
                    <dd>
                      {w.emergency_contact.name} ({w.emergency_contact.relationship}), {w.emergency_contact.phone}
                    </dd>
                  </dl>
                </li>
              ))}
            </ul>
          )}
          <p>
            <button type="button" className="button-secondary" onClick={() => setState({ kind: 'idle' })}>
              Clear
            </button>
          </p>
        </>
      )}
    </section>
  )
}

function EmergencySheetSection() {
  const [open, setOpen] = useState(false)
  const [done, setDone] = useState(false)
  return (
    <section aria-labelledby="acm-sheet-title">
      <h2 id="acm-sheet-title">Offline emergency sheet</h2>
      <p>A file to keep or print for use if the network fails: every accepted stay, with the emergency contact and the health declarations. It is the most sensitive file in the portal.</p>
      <p>
        <button type="button" className="button-secondary" onClick={() => { setDone(false); setOpen(true) }}>
          Download emergency sheet
        </button>
      </p>
      {done && <p role="status">The file was downloaded and the download was recorded. Keep it secure and delete it after 180 days.</p>}
      <ReasonDialog
        open={open}
        title="Download the emergency sheet?"
        submitLabel="Download"
        onClose={() => setOpen(false)}
        onSubmit={async (reason) => {
          const { blob } = await downloadEmergencySheet(reason)
          saveBlob(blob, emergencySheetFilename())
          setDone(true)
          setOpen(false)
        }}
      >
        <p>The file holds medical and accessibility declarations and emergency contacts. Keep it on a secured device or in a locked place, use it only in an emergency, and delete it after 180 days. Who downloaded it, when and why is recorded.</p>
      </ReasonDialog>
    </section>
  )
}

function DisclosureSection() {
  const form = useApiForm(['subject_uid', 'purpose', 'disclosed_to', 'note'])
  const [subject, setSubject] = useState('')
  const [purpose, setPurpose] = useState<WelfarePurpose | ''>('')
  const [to, setTo] = useState('')
  const [note, setNote] = useState('')
  const [local, setLocal] = useState<Record<string, string>>({})
  const [toast, notify] = useDelayedToast()

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    const errors: Record<string, string> = {}
    if (subject.trim() === '') errors.subject_uid = 'Enter the Unique User ID of the person the information is about.'
    if (purpose === '') errors.purpose = 'Choose the purpose.'
    if (to.trim() === '' || to.trim().length > 200) errors.disclosed_to = 'Say who it was shared with, in 1 to 200 characters.'
    setLocal(errors)
    if (Object.keys(errors).length > 0 || purpose === '') {
      form.clearErrors()
      window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
      return
    }
    const ok = await form.run(async () => {
      await recordDisclosure({ subject_uid: subject.trim(), purpose, disclosed_to: to.trim(), ...(note.trim() === '' ? {} : { note: note.trim() }) })
    })
    if (ok) {
      setSubject('')
      setPurpose('')
      setTo('')
      setNote('')
      notify('Disclosure recorded.')
    }
  }

  const errorOf = (k: string) => local[k] ?? form.fieldErrors[k]
  return (
    <section aria-labelledby="acm-disclosure-title">
      <h2 id="acm-disclosure-title">Record a disclosure</h2>
      <p>Use this when welfare information was shared outside the system, for example with a Hostel Warden. It writes an entry in the audit log. Nothing about the person&rsquo;s health or contacts is stored here.</p>
      <form ref={form.formRef} onSubmit={onSubmit} noValidate>
        <Field id="acm-disclosure-subject" label="Unique User ID of the person" value={subject} onChange={setSubject} error={errorOf('subject_uid')} autoComplete="off" />
        <SelectField id="acm-disclosure-purpose" label="Purpose" value={purpose} onChange={(v) => setPurpose(v as WelfarePurpose | '')} error={errorOf('purpose')} options={[{ value: '', label: 'Choose a purpose' }, ...WELFARE_PURPOSES]} />
        <Field id="acm-disclosure-to" label="Shared with" maxLength={200} value={to} onChange={setTo} error={errorOf('disclosed_to')} autoComplete="off" hint="For example the role and name of the Hostel Warden. 1 to 200 characters." />
        <NoteField id="acm-disclosure-note" value={note} onChange={setNote} error={errorOf('note')} />
        <FormError message={form.formError} />
        <RetryAfter message={form.retry.message} wait={form.retry.wait} />
        <p>
          <button type="submit" disabled={form.disabled}>
            Record disclosure
          </button>
        </p>
      </form>
      <Toast message={toast} />
    </section>
  )
}
