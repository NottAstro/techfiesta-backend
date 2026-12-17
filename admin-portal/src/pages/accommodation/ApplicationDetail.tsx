import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useParams } from 'react-router'
import { confirmApplication, correctGender, getApplication, listGenderOptions, getApplicationWelfare, rejectApplication } from '../../api/accommodation'
import type { ApplicationDetail as Detail, ApplicationPerson, GenderOption, WelfareAccess, WelfareDeclaration } from '../../api/accommodation'
import type { ExternalRequest } from '../../api/approvals'
import { formatInstant } from '../../auth/roleLabels'
import { Dialog } from '../../components/Dialog'
import { SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { Loading } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { useApiForm } from '../../hooks/useApiForm'
import { ApiError } from '../../api/errors'
import { IdDocument } from '../approvals/IdDocument'
import { WelfareAccessForm } from './WelfareAccessForm'
import { AccommodationShell, errorMessage, LoadView, money, stateLabel, useAccommodationLoad } from './shared'
import { useDelayedToast } from '../../hooks/useDelayedToast'

// FR-ACM-9 (gender is shown here, to the Admin, and nowhere else), FR-ACM-15, 16, 19: confirm and reject.
// A rejection keeps the payment record and states no promise about it: the wording below says nothing about money.

/** Reject is offered for these states (plan 5.6), and for an application with no amount that awaits review. */
export const REJECTABLE = ['PAID', 'CONFIRMED'] as const

/** A hint only: the server refuses a reason that talks about returning payments. This is the one place the source
 *  names such words; wording.test.tsx allow-lists exactly this line. */
const PAYMENT_RETURN_WORDS = /refund|money\s*back|return(ed|ing)?\s+(the\s+)?(amount|money|payment)|reimburs|charge\s*back|pay\s*back/i

export function ApplicationDetail() {
  const { ref = '' } = useParams()
  return (
    <AccommodationShell title={`Application ${ref}`}>
      <p>
        <Link to="/accommodation/applications">All booking applications</Link>
      </p>
      <DetailLoader key={ref} refCode={ref} />
    </AccommodationShell>
  )
}

function DetailLoader({ refCode }: { refCode: string }) {
  const { load, reload } = useAccommodationLoad(() => getApplication(refCode), [refCode])
  return <LoadView load={load} reload={reload}>{(application) => <DetailBody application={application} reload={reload} />}</LoadView>
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </>
  )
}

const at = (iso: string | null | undefined) => (iso ? formatInstant(iso) : null)

function DetailBody({ application: a, reload }: { application: Detail; reload: () => void }) {
  const [dialogue, setDialogue] = useState<'reject' | 'confirm' | { document: ApplicationPerson } | { gender: ApplicationPerson } | null>(null)
  const [busy, setBusy] = useState(false)
  const [toast, notify] = useDelayedToast()
  const close = () => setDialogue(null)
  const history = [
    ['Submitted', a.created_at],
    ['Paid', a.paid_at],
    ['Confirmed', a.confirmed_at],
    ['Rejected', a.rejection?.at ?? null],
    ['Expired', a.expired_at ?? null],
    ['Completed', a.completed_at ?? null],
  ].filter((e): e is [string, string] => e[1] !== null && e[1] !== undefined)
  // 4.13d: an application with no amount waits for review in SUBMITTED; a historic charged one waits in PAID.
  const free = a.total_paise === null
  const awaiting = a.state === 'PAID' || (free && a.state === 'SUBMITTED')
  const canReject = awaiting || (REJECTABLE as readonly string[]).includes(a.state)
  const canConfirm = awaiting

  return (
    <>
      <h2>Summary</h2>
      <dl className="summary">
        <Row label="State">{stateLabel(a.state)}</Row>
        <Row label="Applicant">
          {a.applicant.full_name}
          {a.applicant.unique_user_id ? ` (${a.applicant.unique_user_id})` : ''}
        </Row>
        <Row label="People">{a.occupant_count}</Row>
        <Row label="Group gender">{a.gender.label}</Row>
        <Row label="Arrival">{[a.arrival_date, a.arrival_time].filter(Boolean).join(' ')}</Row>
        <Row label="Departure">{[a.departure_date, a.departure_time].filter(Boolean).join(' ')}</Row>
        {a.days !== undefined && <Row label="Number of days">{a.days}</Row>}
        <Row label="Nights stayed">{a.nights}</Row>
        <Row label="Covered nights">
          {a.covered.first_night} to {a.covered.last_night}
        </Row>
        {a.charge_per_person_paise !== null && <Row label="Charge per person">{money(a.charge_per_person_paise)}</Row>}
        {a.total_paise !== null && <Row label="Total amount">{money(a.total_paise)}</Row>}
        {a.hold_expires_at && <Row label="Hold expires">{formatInstant(a.hold_expires_at)}</Row>}
        <Row label="Consent">
          Notice version {a.consent.notice_version}, given {formatInstant(a.consent.consented_at)}
        </Row>
        <Row label="Settings version used">{a.settings_version}</Row>
        {a.confirmed_by && <Row label="Confirmed by">{a.confirmed_by}</Row>}
        {a.rejection && (
          <Row label="Rejection">
            {a.rejection.reason} (by {a.rejection.by}, {formatInstant(a.rejection.at)})
          </Row>
        )}
      </dl>

      <h2>People</h2>
      <ul className="plain-list">
        {a.people.map((p) => (
          <li key={p.account_id}>
            <h3>
              {p.full_name}
              {p.is_applicant ? ' (applicant)' : ''}
            </h3>
            <dl className="summary">
              <Row label="Unique User ID">{p.unique_user_id ?? 'None'}</Row>
              <Row label="SAP ID">{p.sap_id ?? 'None'}</Row>
              <Row label="Participant type">{p.participant_type}</Row>
              <Row label="College">{p.college ?? 'None'}</Row>
              <Row label="Mobile">{p.mobile ?? 'None'}</Row>
              <Row label="Email">{p.email ?? 'None'}</Row>
              <Row label="Gender">{a.gender.label}</Row>
              {p.recorded_gender_source && <Row label="Gender recorded by">{p.recorded_gender_source}</Row>}
              <Row label="Gender correction">
                <button type="button" className="button-secondary" aria-label={`Correct the gender of ${p.full_name}`} onClick={() => setDialogue({ gender: p })}>
                  Correct gender
                </button>
              </Row>
              {p.id_document !== undefined && (
                <Row label="ID document">
                  {p.id_document.available ? (
                    <button type="button" className="button-secondary" aria-label={`View ID document of ${p.full_name}`} onClick={() => setDialogue({ document: p })}>
                      View ID document
                    </button>
                  ) : (
                    'Not available'
                  )}
                </Row>
              )}
            </dl>
          </li>
        ))}
      </ul>

      <WelfareSection key={a.ref} application={a} />

      {(!free || a.payments.length > 0) && (
        <>
          <h2>Payments</h2>
          {a.payments.length === 0 ? (
            <p>No payment has been started.</p>
          ) : (
            <ul className="plain-list">
              {a.payments.map((p) => (
                <li key={p.ref}>
                  {p.ref}: {p.state}, {money(p.amount_paise)}, started {formatInstant(p.created_at)}
                  {p.terminal_reason ? `, reason ${p.terminal_reason}` : ''}
                  {p.applied_outcome ? `, applied as ${p.applied_outcome}` : ''}
                </li>
              ))}
            </ul>
          )}
        </>
      )}

      <h2>State history</h2>
      <ol>
        {history.map(([label, when]) => (
          <li key={label}>
            {label}: {at(when)}
          </li>
        ))}
      </ol>

      {(canConfirm || canReject) && (
        <p>
          {canConfirm && (
            <button type="button" onClick={() => setDialogue('confirm')}>
              Confirm application
            </button>
          )}{' '}
          {canReject && (
            <button type="button" className="button-secondary" onClick={() => setDialogue('reject')}>
              Reject application
            </button>
          )}
        </p>
      )}
      <Toast message={toast} />
      <Dialog
        open={dialogue !== null}
        title={dialogue === 'reject' ? `Reject application ${a.ref}` : dialogue === 'confirm' ? `Confirm application ${a.ref}` : dialogue === null ? '' : 'gender' in dialogue ? `Correct the gender of ${dialogue.gender.full_name}` : `ID document of ${dialogue.document.full_name}`}
        onClose={() => !busy && close()}
        dismissOnEscape={!busy}
      >
        {dialogue === 'reject' && (
          <RejectForm
            refCode={a.ref}
            onBusy={setBusy}
            onCancel={close}
            onDone={(replayed) => {
              close()
              notify(replayed ? 'This application was already rejected.' : 'Application rejected.')
              reload()
            }}
          />
        )}
        {dialogue === 'confirm' && (
          <ConfirmForm
            refCode={a.ref}
            onBusy={setBusy}
            onCancel={close}
            onDone={(replayed) => {
              close()
              notify(replayed ? 'This application was already confirmed.' : 'Application confirmed.')
              reload()
            }}
          />
        )}
        {dialogue !== null && typeof dialogue === 'object' && 'gender' in dialogue && (
          <GenderCorrectForm
            person={dialogue.gender}
            onBusy={setBusy}
            onCancel={close}
            onDone={() => {
              close()
              notify('Gender corrected.')
              reload()
            }}
          />
        )}
        {dialogue !== null && typeof dialogue === 'object' && 'document' in dialogue && (
          <>
            <IdDocument request={externalOf(dialogue.document)} onClose={close} />
            <p>
              <button type="button" className="button-secondary" onClick={close}>
                Close
              </button>
            </p>
          </>
        )}
      </Dialog>
    </>
  )
}

/** The ID document viewer takes the shape of an approval request; only the id and the name matter to it. */
const externalOf = (p: ApplicationPerson): ExternalRequest => ({
  id: p.account_id,
  name: p.full_name,
  email: p.email,
  phone: p.mobile,
  institution: p.college,
  city: null,
  year: null,
  program: null,
  state: 'ACTIVE',
  submitted_at: '',
  id_document: null,
})

/** ED-33: welfare information (medical, accessibility, emergency contact) is shown only after an explicit action that
 *  states a purpose. The audited endpoint is called each time (a POST, answered no-store); the answer lives in
 *  component state only (never in web storage) and is dropped on hide and on unmount. */
function WelfareSection({ application: a }: { application: Detail }) {
  const [state, setState] = useState<{ kind: 'hidden' } | { kind: 'asking' } | { kind: 'loading' } | { kind: 'shown'; items: WelfareDeclaration[] }>({ kind: 'hidden' })
  const [problem, setProblem] = useState<{ message: string; fields: Record<string, string> } | null>(null)
  const alive = useRef(true)
  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])
  async function show(access: WelfareAccess) {
    setProblem(null)
    setState({ kind: 'loading' })
    try {
      const items = await getApplicationWelfare(a.ref, access)
      if (alive.current) setState({ kind: 'shown', items })
    } catch (error) {
      if (!alive.current) return
      setProblem({ message: errorMessage(error).message, fields: error instanceof ApiError ? error.errors : {} })
      setState({ kind: 'asking' })
    }
  }
  const nameOf = (id: number) => a.people.find((p) => p.account_id === id)?.full_name ?? 'Occupant'
  const declared = (d: { status: string; description: string | null }) => (d.status === 'DECLARED' ? (d.description ?? 'Declared') : 'None declared')
  return (
    <section aria-labelledby="acm-welfare-title">
      <h2 id="acm-welfare-title">Welfare information</h2>
      <p>Medical information, accessibility requirements and the emergency contact of each person are hidden by default. Showing them needs a purpose, and every time is recorded in the audit log.</p>
      {state.kind === 'hidden' && (
        <p>
          <button type="button" className="button-secondary" onClick={() => setState({ kind: 'asking' })}>
            Show welfare information
          </button>
        </p>
      )}
      {state.kind === 'asking' && (
        <WelfareAccessForm
          idPrefix="acm-welfare"
          submitLabel="Show"
          error={problem?.message ?? null}
          errors={problem?.fields ?? {}}
          onSubmit={(access) => void show(access)}
          onCancel={() => {
            setProblem(null)
            setState({ kind: 'hidden' })
          }}
        />
      )}
      {state.kind === 'loading' && <Loading label="Loading welfare information…" />}
      {state.kind === 'shown' && (
        <>
          <ul className="plain-list">
            {state.items.map((w) => (
              <li key={w.account_id}>
                <h3>{nameOf(w.account_id)}</h3>
                <dl className="summary">
                  <Row label="Medical">{declared(w.medical)}</Row>
                  <Row label="Accessibility">{declared(w.accessibility)}</Row>
                  <Row label="Travelling from">{w.travelling_from ?? 'Not recorded'}</Row>
                  <Row label="Emergency contact">
                    {w.emergency_contact.name} ({w.emergency_contact.relationship}), {w.emergency_contact.phone}
                  </Row>
                </dl>
              </li>
            ))}
          </ul>
          <p>
            <button type="button" className="button-secondary" onClick={() => setState({ kind: 'hidden' })}>
              Hide welfare information
            </button>
          </p>
        </>
      )}
    </section>
  )
}

/** ED-32: an Admin corrects a recorded gender, from the Admin-maintained list, with a reason. Audited without the value. */
function GenderCorrectForm({ person, onBusy, onCancel, onDone }: { person: ApplicationPerson; onBusy: (b: boolean) => void; onCancel: () => void; onDone: () => void }) {
  const form = useApiForm(['gender', 'reason', 'state'])
  const [gender, setGender] = useState('')
  const [reason, setReason] = useState('')
  const [local, setLocal] = useState<Record<string, string>>({})
  const [options, setOptions] = useState<GenderOption[] | null>(null)
  const [loadProblem, setLoadProblem] = useState<string | null>(null)
  useEffect(() => {
    onBusy(form.busy)
    return () => onBusy(false)
  }, [form.busy, onBusy])
  useEffect(() => {
    let cancelled = false
    listGenderOptions()
      .then((o) => !cancelled && setOptions(o.filter((x) => x.active)))
      .catch((e: unknown) => !cancelled && setLoadProblem(errorMessage(e).message))
    return () => {
      cancelled = true
    }
  }, [])

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    const errors: Record<string, string> = {}
    if (gender === '') errors.gender = 'Choose a gender from the list.'
    if (reason.trim() === '') errors.reason = 'A reason is required.'
    setLocal(errors)
    if (Object.keys(errors).length > 0) {
      form.clearErrors()
      window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
      return
    }
    const ok = await form.run(async () => {
      await correctGender(person.account_id, { gender, reason: reason.trim() })
    })
    if (ok) onDone()
  }

  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <p>Only the values on the Admin list can be chosen. This is refused while the person is on an active application of their own.</p>
      {loadProblem && <FormError message={loadProblem} />}
      {options === null && loadProblem === null && <Loading />}
      {options !== null && (
        <SelectField
          id="acm-gender-correct"
          label="Gender"
          value={gender}
          onChange={setGender}
          error={local.gender ?? form.fieldErrors.gender}
          options={[{ value: '', label: 'Choose' }, ...options.map((o) => ({ value: o.code, label: o.label }))]}
        />
      )}
      <ReasonField id="acm-gender-reason" value={reason} onChange={setReason} error={local.reason ?? form.fieldErrors.reason} lead="Required. Do not write the gender in the reason." />
      <FormError message={form.formError ?? form.fieldErrors.state ?? null} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled || options === null}>
          Correct gender
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onCancel}>
          Cancel
        </button>
      </p>
    </form>
  )
}

interface DecisionProps {
  refCode: string
  onBusy: (b: boolean) => void
  onCancel: () => void
  onDone: (replayed: boolean) => void
}

function RejectForm({ refCode, onBusy, onCancel, onDone }: DecisionProps) {
  const form = useApiForm(['reason', 'state'])
  const [reason, setReason] = useState('')
  const [local, setLocal] = useState<Record<string, string>>({})
  useEffect(() => {
    onBusy(form.busy)
    return () => onBusy(false)
  }, [form.busy, onBusy])

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    const errors: Record<string, string> = {}
    if (reason.trim() === '') errors.reason = 'A reason is required.'
    else if (PAYMENT_RETURN_WORDS.test(reason)) errors.reason = 'Describe only the grounds for the decision. Do not discuss payments in the reason.'
    setLocal(errors)
    if (Object.keys(errors).length > 0) {
      form.clearErrors()
      window.setTimeout(() => form.formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(), 0)
      return
    }
    let replayed = false
    const ok = await form.run(async () => {
      const r = await rejectApplication(refCode, reason.trim())
      replayed = r.replayed === true
    })
    if (ok) onDone(replayed)
  }

  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <p>Rejecting this application frees its places and the people on it, who may then apply again. The applicant is told of the decision by email.</p>
      <p>Do not write a person&rsquo;s gender in the reason.</p>
      <ReasonField id="acm-reject-reason" value={reason} onChange={setReason} error={local.reason ?? form.fieldErrors.reason} lead="Required. It is recorded in the audit log." />
      <FormError message={form.formError ?? form.fieldErrors.state ?? null} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>
          Reject application
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onCancel}>
          Cancel
        </button>
      </p>
    </form>
  )
}

function ConfirmForm({ refCode, onBusy, onCancel, onDone }: DecisionProps) {
  const form = useApiForm(['state'])
  useEffect(() => {
    onBusy(form.busy)
    return () => onBusy(false)
  }, [form.busy, onBusy])
  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    let replayed = false
    const ok = await form.run(async () => {
      const r = await confirmApplication(refCode)
      replayed = r.replayed === true
    })
    if (ok) onDone(replayed)
  }
  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <p>Confirming tells every person on the application, by email, that their accommodation is booked.</p>
      <FormError message={form.formError ?? form.fieldErrors.state ?? null} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>
          Confirm application
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onCancel}>
          Cancel
        </button>
      </p>
    </form>
  )
}
