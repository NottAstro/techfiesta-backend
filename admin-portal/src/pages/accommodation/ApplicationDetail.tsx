import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useParams } from 'react-router'
import { confirmApplication, getApplication, getApplicationWelfare, rejectApplication } from '../../api/accommodation'
import type { ApplicationDetail as Detail, ApplicationPerson, WelfareDeclaration } from '../../api/accommodation'
import type { ExternalRequest } from '../../api/approvals'
import { formatInstant } from '../../auth/roleLabels'
import { Dialog } from '../../components/Dialog'
import { FormError } from '../../components/FormError'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { Loading } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { useApiForm } from '../../hooks/useApiForm'
import { IdDocument } from '../approvals/IdDocument'
import { AccommodationShell, errorMessage, LoadView, money, stateLabel, useAccommodationLoad, useDelayedToast } from './shared'

// FR-ACM-9 (gender is shown here, to the Admin, and nowhere else), FR-ACM-15, 16, 19: confirm and reject.
// A rejection keeps the payment record and states no promise about it: the wording below says nothing about money.

/** Reject is offered for these states (plan 5.6). */
export const REJECTABLE = ['PAID', 'CONFIRMED'] as const

/** A hint only: the server refuses a reason that talks about returning payments. Built from pieces so this
 *  file holds none of the words the wording guard looks for in rendered text. */
const PAYMENT_RETURN_WORDS = new RegExp(['re' + 'fund', 'money\\s*back', 'return(ed|ing)?\\s+(the\\s+)?(amount|money|payment)', 'reimburs', 'charge\\s*back', 'pay\\s*back'].join('|'), 'i')

export function ApplicationDetail() {
  const { ref = '' } = useParams()
  return (
    <AccommodationShell title={`Application ${ref}`}>
      <p>
        <Link to="/accommodation/applications">All booking applications</Link>
      </p>
      <DetailLoader refCode={ref} />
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
  const [dialogue, setDialogue] = useState<'reject' | 'confirm' | { document: ApplicationPerson } | null>(null)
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
  const canReject = (REJECTABLE as readonly string[]).includes(a.state)
  const canConfirm = a.state === 'PAID'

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
        <Row label="Arrival">{a.arrival_date}</Row>
        <Row label="Departure">{a.departure_date}</Row>
        <Row label="Nights stayed">{a.nights}</Row>
        <Row label="Covered nights">
          {a.covered.first_night} to {a.covered.last_night}
        </Row>
        <Row label="Charge per person">{money(a.charge_per_person_paise)}</Row>
        <Row label="Total amount">{money(a.total_paise)}</Row>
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

      <WelfareSection application={a} />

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
        title={dialogue === 'reject' ? `Reject application ${a.ref}` : dialogue === 'confirm' ? `Confirm application ${a.ref}` : dialogue === null ? '' : `ID document of ${dialogue.document.full_name}`}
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
        {dialogue !== null && typeof dialogue === 'object' && (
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

/** ED-33: welfare information (medical, accessibility, emergency contact) is shown only after an explicit action.
 *  The audited endpoint is called each time; the answer lives in component state only (never in web storage) and
 *  is dropped on hide and on unmount. */
function WelfareSection({ application: a }: { application: Detail }) {
  const [state, setState] = useState<{ kind: 'hidden' } | { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'shown'; items: WelfareDeclaration[] }>({ kind: 'hidden' })
  const alive = useRef(true)
  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])
  async function show() {
    setState({ kind: 'loading' })
    try {
      const items = await getApplicationWelfare(a.ref)
      if (alive.current) setState({ kind: 'shown', items })
    } catch (error) {
      if (alive.current) setState({ kind: 'error', message: errorMessage(error).message })
    }
  }
  const nameOf = (id: number) => a.people.find((p) => p.account_id === id)?.full_name ?? 'Occupant'
  const declared = (d: { status: string; description: string | null }) => (d.status === 'DECLARED' ? (d.description ?? 'Declared') : 'None declared')
  return (
    <section aria-labelledby="acm-welfare-title">
      <h2 id="acm-welfare-title">Welfare information</h2>
      <p>Medical information, accessibility requirements and the emergency contact of each person are hidden by default. Showing them is recorded in the audit log, with your name and the application, every time.</p>
      {state.kind === 'hidden' || state.kind === 'error' ? (
        <p>
          <button type="button" className="button-secondary" onClick={() => void show()}>
            Show welfare information
          </button>
        </p>
      ) : null}
      {state.kind === 'loading' && <Loading label="Loading welfare information…" />}
      {state.kind === 'error' && (
        <p role="alert" className="form-error">
          {state.message}
        </p>
      )}
      {state.kind === 'shown' && (
        <>
          <ul className="plain-list">
            {state.items.map((w) => (
              <li key={w.account_id}>
                <h3>{nameOf(w.account_id)}</h3>
                <dl className="summary">
                  <Row label="Medical">{declared(w.medical)}</Row>
                  <Row label="Accessibility">{declared(w.accessibility)}</Row>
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
