import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { CASH_STATUS_LABEL, cancelCash, getApplicationCash, listCash, markCashCollected, recordCash, rupeesToPaise } from '../../api/accommodation'
import type { ApplicationCash, CashEntry, CashKind, CashPerson, CashStatus } from '../../api/accommodation'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { Dialog } from '../../components/Dialog'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { Pagination } from '../../components/Pagination'
import { ReasonDialog } from '../../components/ReasonDialog'
import { Toast } from '../../components/Toast'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { useApiForm } from '../../hooks/useApiForm'
import { AccommodationShell, errorMessage, money } from './shared'

// Slice 4.13e (owner decisions ED-C49 and ED-C51): the hostel warden's cash. An Admin records, on the warden's behalf
// and with no warden login, the amount the warden confirmed; this page never calculates or suggests an amount.
// University participants are 0 rupees and have nothing to record. A record is never edited or deleted: a wrong one is
// cancelled with a reason and a corrected one is made. Cash refunds are recorded here too (record keeping only; no
// refund is made or promised by the portal). wording.test.tsx lets this one file use that word.

const PAGE_SIZE = 25
const STATUSES: CashStatus[] = ['NOT_COLLECTED', 'COLLECTED', 'RECORDED', 'CANCELLED']
const today = () => new Date().toLocaleDateString('en-CA')

export function CashRecords() {
  const [version, setVersion] = useState(0)
  return (
    <AccommodationShell title="Cash records">
      <p>
        External participants pay the hostel warden in cash, and the warden decides the amount. Record here what the warden confirmed.
        University participants pay nothing (&#8377;0). A record cannot be changed or deleted: cancel it with a reason and record the corrected one.
      </p>
      <RecordForm onRecorded={() => setVersion((n) => n + 1)} />
      <CashList version={version} onChanged={() => setVersion((n) => n + 1)} />
    </AccommodationShell>
  )
}

function RecordForm({ onRecorded }: { onRecorded: () => void }) {
  const [reference, setReference] = useState('')
  const [found, setFound] = useState<ApplicationCash | null>(null)
  const [findError, setFindError] = useState('')
  const [position, setPosition] = useState('')
  const [kind, setKind] = useState<CashKind>('COLLECTION')
  const [status, setStatus] = useState<'NOT_COLLECTED' | 'COLLECTED'>('COLLECTED')
  const [amount, setAmount] = useState('')
  const [date, setDate] = useState(today())
  const [warden, setWarden] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const [responsible, setResponsible] = useState('')
  const [reason, setReason] = useState('')
  const [corrects, setCorrects] = useState('')
  const [local, setLocal] = useState<Record<string, string>>({})
  const [done, setDone] = useState('')
  const form = useApiForm(['occupant', 'kind', 'amount_paise', 'status', 'collection_date', 'warden_name', 'warden_confirmed', 'responsible_name', 'reason', 'corrects'])

  async function find(event: FormEvent) {
    event.preventDefault()
    setFindError('')
    setFound(null)
    setPosition('')
    try {
      const data = await getApplicationCash(reference.trim())
      setFound(data)
    } catch (error) {
      setFindError(errorMessage(error).message)
    }
  }

  const payers = (found?.people ?? []).filter((p) => p.charge_paise === null)
  const chosen: CashPerson | undefined = payers.find((p) => String(p.position) === position)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setDone('')
    const problems: Record<string, string> = {}
    const paise = rupeesToPaise(amount)
    if (chosen === undefined) problems.occupant = 'Choose the person.'
    if (paise === null) problems.amount_paise = 'Enter the amount the warden confirmed, for example 1500 or 1500.50.'
    if (warden.trim().length < 2) problems.warden_name = "Give the warden's name."
    if (!confirmed) problems.warden_confirmed = 'Confirm that the hostel warden stated this amount.'
    if ((kind === 'REFUND' || status === 'COLLECTED') && date === '') problems.collection_date = 'Give the date.'
    if (kind === 'REFUND') {
      if (responsible.trim() === '') problems.responsible_name = 'Give the person who paid it out.'
      if (reason.trim().length < 5) problems.reason = 'Give a reason of at least 5 characters.'
    }
    setLocal(problems)
    if (Object.keys(problems).length > 0 || chosen === undefined || paise === null) return
    const ok = await form.run(async () => {
      const made = await recordCash(reference.trim(), {
        occupant: chosen.position,
        kind,
        amount_paise: paise,
        ...(kind === 'COLLECTION' ? { status } : {}),
        ...(kind === 'REFUND' || status === 'COLLECTED' ? { collection_date: date } : {}),
        warden_name: warden.trim(),
        warden_confirmed: true,
        ...(kind === 'REFUND' ? { responsible_name: responsible.trim(), reason: reason.trim() } : {}),
        ...(corrects.trim() !== '' ? { corrects: corrects.trim() } : {}),
      })
      setDone(`Recorded as ${made}.`)
      setAmount('')
      setConfirmed(false)
      setReason('')
      setResponsible('')
      setCorrects('')
      setFound(await getApplicationCash(reference.trim()))
      onRecorded()
    })
    return ok
  }

  const err = (name: string) => local[name] ?? form.fieldErrors[name]
  return (
    <section aria-labelledby="cash-record-title">
      <h2 id="cash-record-title">Record cash</h2>
      <form onSubmit={find} role="search" aria-label="Find the application">
        <Field id="cash-app" label="Application reference" value={reference} onChange={setReference} autoComplete="off" hint="For example AC-ABCDEFGH, from the booking applications list." error={findError || undefined} />
        <p>
          <button type="submit">Find people</button>
        </p>
      </form>
      {found !== null && (
        <>
          <ul className="plain-list" aria-label="People on this application">
            {found.people.map((p) => (
              <li key={p.position}>
                {p.full_name} ({p.category}):{' '}
                {p.charge_paise === 0 ? <strong>&#8377;0, nothing to record</strong> : <>cash held by the warden {money(p.held_paise)}</>}
              </li>
            ))}
          </ul>
          {payers.length === 0 ? (
            <p>Nobody on this application pays the warden.</p>
          ) : (
            <form onSubmit={submit} noValidate ref={form.formRef} aria-label="Record cash">
              <SelectField id="cash-person" label="Person" value={position} onChange={setPosition} error={err('occupant')} options={[{ value: '', label: 'Choose a person' }, ...payers.map((p) => ({ value: String(p.position), label: p.full_name }))]} />
              <SelectField id="cash-kind" label="What happened" value={kind} onChange={(v) => setKind(v as CashKind)} error={err('kind')} options={[{ value: 'COLLECTION', label: 'The participant paid the warden' }, { value: 'REFUND', label: 'The warden refunded cash to the participant' }]} />
              {kind === 'COLLECTION' && (
                <SelectField id="cash-status" label="Status" value={status} onChange={(v) => setStatus(v as 'NOT_COLLECTED' | 'COLLECTED')} error={err('status')} options={[{ value: 'COLLECTED', label: 'Collected' }, { value: 'NOT_COLLECTED', label: 'Not collected yet' }]} />
              )}
              <Field id="cash-amount" label="Amount confirmed by the warden (rupees)" value={amount} onChange={setAmount} inputMode="numeric" autoComplete="off" error={err('amount_paise')} />
              {(kind === 'REFUND' || status === 'COLLECTED') && (
                <Field id="cash-date" label={kind === 'REFUND' ? 'Date paid back' : 'Date collected'} type="date" value={date} onChange={setDate} error={err('collection_date')} />
              )}
              <Field id="cash-warden" label="Warden's name" value={warden} onChange={setWarden} autoComplete="off" maxLength={120} error={err('warden_name')} />
              {kind === 'REFUND' && (
                <>
                  <Field id="cash-responsible" label="Person who paid it out" value={responsible} onChange={setResponsible} autoComplete="off" maxLength={120} error={err('responsible_name')} />
                  <Field id="cash-reason" label="Reason" value={reason} onChange={setReason} multiline rows={2} maxLength={500} error={err('reason')} />
                </>
              )}
              <Field id="cash-corrects" label="Corrects the cancelled record (optional)" value={corrects} onChange={setCorrects} autoComplete="off" hint="Only after the wrong record was cancelled, for example CS-ABCDEFGH." error={err('corrects')} />
              <div className="field">
                <label htmlFor="cash-confirmed">
                  <input id="cash-confirmed" type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} /> The hostel warden stated this amount
                </label>
                {err('warden_confirmed') && <p className="field-error" role="alert">{err('warden_confirmed')}</p>}
              </div>
              <FormError message={form.formError} />
              <p>
                <button type="submit" disabled={form.disabled}>Record</button>
              </p>
            </form>
          )}
        </>
      )}
      {done !== '' && <Toast message={done} />}
    </section>
  )
}

type Load = { kind: 'loading' } | { kind: 'error'; message: string; noAccess: boolean } | { kind: 'ready'; rows: CashEntry[]; count: number }

function CashList({ version, onChanged }: { version: number; onChanged: () => void }) {
  const [draft, setDraft] = useState({ q: '', status: '', kind: '' })
  const [applied, setApplied] = useState(draft)
  const [page, setPage] = useState(1)
  const [load, setLoad] = useState<Load>({ kind: 'loading' })
  const [attempt, setAttempt] = useState(0)
  const [collecting, setCollecting] = useState<CashEntry | null>(null)
  const [cancelling, setCancelling] = useState<CashEntry | null>(null)

  useEffect(() => {
    let cancelled = false
    listCash({ page, page_size: PAGE_SIZE, q: applied.q, status: applied.status, kind: applied.kind })
      .then((data) => {
        if (!cancelled) setLoad({ kind: 'ready', rows: data.results, count: data.count })
      })
      .catch((error: unknown) => {
        if (!cancelled) setLoad({ kind: 'error', ...errorMessage(error) })
      })
    return () => {
      cancelled = true
    }
  }, [page, applied, attempt, version])

  function search(event: FormEvent) {
    event.preventDefault()
    setPage(1)
    setApplied({ ...draft, q: draft.q.trim() })
  }
  const changed = () => {
    setAttempt((n) => n + 1)
    onChanged()
  }

  return (
    <section aria-labelledby="cash-list-title">
      <h2 id="cash-list-title">Cash records</h2>
      <form onSubmit={search} role="search" aria-label="Find cash records">
        <Field id="cash-q" label="Search" value={draft.q} onChange={(v) => setDraft((s) => ({ ...s, q: v }))} autoComplete="off" hint="Record reference, application reference or Unique User ID." />
        <SelectField id="cash-filter-status" label="Status" value={draft.status} onChange={(v) => setDraft((s) => ({ ...s, status: v }))} options={[{ value: '', label: 'Any status' }, ...STATUSES.map((s) => ({ value: s, label: CASH_STATUS_LABEL[s] }))]} />
        <SelectField id="cash-filter-kind" label="Kind" value={draft.kind} onChange={(v) => setDraft((s) => ({ ...s, kind: v }))} options={[{ value: '', label: 'Any kind' }, { value: 'COLLECTION', label: 'Collections' }, { value: 'REFUND', label: 'Refunds' }]} />
        <p>
          <button type="submit">Search</button>
        </p>
      </form>
      {load.kind === 'loading' && <Loading />}
      {load.kind === 'error' && <ErrorState message={load.message} onRetry={load.noAccess ? undefined : () => setAttempt((n) => n + 1)} />}
      {load.kind === 'ready' &&
        (load.rows.length === 0 ? (
          <Empty>No cash records match.</Empty>
        ) : (
          <>
            <DataTable
              caption="Cash records"
              rows={load.rows}
              rowKey={(r) => r.ref}
              columns={[
                { header: 'Record', cell: (r) => r.ref },
                { header: 'Application', cell: (r) => r.application },
                { header: 'Person', cell: (r) => `${r.person.full_name}${r.person.unique_user_id ? ` (${r.person.unique_user_id})` : ''}` },
                { header: 'Kind', cell: (r) => (r.kind === 'REFUND' ? 'Refund' : 'Collection') },
                { header: 'Amount', cell: (r) => money(r.amount_paise) },
                { header: 'Status', cell: (r) => CASH_STATUS_LABEL[r.status] },
                { header: 'Date', cell: (r) => r.collection_date ?? '' },
                { header: 'Warden', cell: (r) => r.warden_name },
                { header: 'Recorded by', cell: (r) => `${r.recorded_by}, ${formatInstant(r.recorded_at)}` },
                { header: 'Notes', cell: (r) => [r.reason, r.responsible_name ? `paid out by ${r.responsible_name}` : null, r.corrects ? `corrects ${r.corrects}` : null, r.cancelled ? `cancelled: ${r.cancelled.reason}` : null].filter(Boolean).join('; ') },
                {
                  header: 'Actions',
                  cell: (r) =>
                    r.status === 'CANCELLED' ? null : (
                      <>
                        {r.status === 'NOT_COLLECTED' && (
                          <button type="button" className="button-secondary" onClick={() => setCollecting(r)}>
                            Mark collected {r.ref}
                          </button>
                        )}{' '}
                        <button type="button" className="button-secondary" onClick={() => setCancelling(r)}>
                          Cancel {r.ref}
                        </button>
                      </>
                    ),
                },
              ]}
            />
            <Pagination page={page} pageSize={PAGE_SIZE} count={load.count} busy={false} onPage={setPage} />
          </>
        ))}
      {collecting !== null && <CollectedDialog entry={collecting} onClose={() => setCollecting(null)} onDone={changed} />}
      <ReasonDialog
        open={cancelling !== null}
        title={`Cancel ${cancelling?.ref ?? ''}`}
        submitLabel="Cancel this record"
        onClose={() => setCancelling(null)}
        onSubmit={async (reason) => {
          if (cancelling === null) return
          await cancelCash(cancelling.ref, reason)
          changed()
        }}
      >
        <p>The record stays on file as cancelled. If the amount was wrong, record the corrected one afterwards.</p>
      </ReasonDialog>
    </section>
  )
}

function CollectedDialog({ entry, onClose, onDone }: { entry: CashEntry; onClose: () => void; onDone: () => void }) {
  const [date, setDate] = useState(today())
  const [confirmed, setConfirmed] = useState(false)
  const [missing, setMissing] = useState('')
  const form = useApiForm(['collection_date', 'warden_confirmed'])
  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!confirmed) return setMissing('Confirm that the hostel warden received this cash.')
    setMissing('')
    const ok = await form.run(async () => {
      await markCashCollected(entry.ref, date)
      onDone()
    })
    if (ok) onClose()
  }
  return (
    <Dialog open title={`Mark ${entry.ref} collected`} onClose={onClose}>
      <form onSubmit={submit} noValidate ref={form.formRef}>
        <p>
          {entry.person.full_name}: {money(entry.amount_paise)}, confirmed by {entry.warden_name}.
        </p>
        <Field id="collected-date" label="Date collected" type="date" value={date} onChange={setDate} error={form.fieldErrors.collection_date} />
        <div className="field">
          <label htmlFor="collected-confirmed">
            <input id="collected-confirmed" type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} /> The hostel warden received this cash
          </label>
          {(missing || form.fieldErrors.warden_confirmed) && <p className="field-error" role="alert">{missing || form.fieldErrors.warden_confirmed}</p>}
        </div>
        <FormError message={form.formError} />
        <p>
          <button type="submit" disabled={form.disabled}>Mark collected</button>{' '}
          <button type="button" className="button-secondary" disabled={form.busy} onClick={onClose}>Cancel</button>
        </p>
      </form>
    </Dialog>
  )
}
