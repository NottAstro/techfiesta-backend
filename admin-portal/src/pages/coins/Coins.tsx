import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router'
import { isTransactionId, isUniqueUserId, lookupEntry, lookupParticipant } from '../../api/coins'
import type { EntryDetail, ParticipantView, RequestWrite } from '../../api/coins'
import { Dialog } from '../../components/Dialog'
import { Field } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { RetryAfter } from '../../components/RetryAfter'
import { Toast } from '../../components/Toast'
import { useApiForm } from '../../hooks/useApiForm'
import { can } from '../../auth/capabilities'
import { AdjustForm, resultText } from './AdjustForm'
import { ReversalForm } from './ReversalForm'
import { TopUpsTab } from './topups/TopUpsTab'

// Slice 4.4b + 4.11a2: the Coins screen for Admin and Coin Manager (VIEW_COIN_LEDGER). Corrections need
// ADJUST_COINS. Only public references are shown.

type Tab = 'ledger' | 'topups'

export function Coins() {
  return <NavGate path="/coins">{(role) => <CoinsPage canAdjust={can(role, 'ADJUST_COINS')} isAdmin={can(role, 'APPROVE_COIN_ADJUSTMENTS')} />}</NavGate>
}

function CoinsPage({ canAdjust, isAdmin }: { canAdjust: boolean; isAdmin: boolean }) {
  const [tab, setTab] = useState<Tab>('ledger')
  const [uid, setUid] = useState('')
  const [uidError, setUidError] = useState<string | undefined>()
  const [view, setView] = useState<ParticipantView | null>(null)
  const [tx, setTx] = useState('')
  const [txError, setTxError] = useState<string | undefined>()
  const [entry, setEntry] = useState<EntryDetail | null>(null)
  const [busy, setBusy] = useState(false)
  const [toast, setToast] = useState('')
  const lookup = useApiForm(['unique_user_id'])
  const entryLookup = useApiForm(['transaction_id'])

  function notify(text: string) {
    setToast('')
    window.setTimeout(() => setToast(text), 50)
  }

  async function reload(id: string) {
    try {
      setView(await lookupParticipant(id))
    } catch {
      /* the balance card keeps its last values; the result toast already told the outcome */
    }
  }

  async function onLookup(event: FormEvent) {
    event.preventDefault()
    const id = uid.trim().toUpperCase()
    if (!isUniqueUserId(id)) {
      lookup.clearErrors()
      setUidError('Enter a Unique User ID like TF26-ABCD2345.')
      document.getElementById('coins-uid')?.focus()
      return
    }
    setUidError(undefined)
    setUid(id)
    setView(null)
    await lookup.run(async () => {
      setView(await lookupParticipant(id))
    }, { NOT_FOUND: 'No participant has this Unique User ID.' })
  }

  async function onEntry(event: FormEvent) {
    event.preventDefault()
    const id = tx.trim().toUpperCase()
    if (!isTransactionId(id)) {
      entryLookup.clearErrors()
      setTxError('Enter a transaction id like TX-ABCD2345.')
      document.getElementById('coins-tx')?.focus()
      return
    }
    setTxError(undefined)
    setTx(id)
    await entryLookup.run(async () => {
      setEntry(await lookupEntry(id))
    }, { NOT_FOUND: 'No entry has this transaction id.' })
  }

  function done(result: RequestWrite) {
    notify(resultText(result))
    setEntry(null)
    if (view) void reload(view.participant.unique_user_id)
  }

  return (
    <>
      <PageHeading>Coins</PageHeading>
      <p>Look up a participant by Unique User ID. {canAdjust ? 'Corrections are recorded with the reason you give.' : ''}</p>
      {canAdjust && (
        <p>
          <Link to="/coins/requests" className="tap-link">
            {isAdmin ? 'Coin requests' : 'My coin requests'}
          </Link>
        </p>
      )}
      <Toast message={entry === null ? toast : ''} />

      <div role="tablist" aria-label="Coins sections">
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'ledger'}
          className={tab === 'ledger' ? '' : 'button-secondary'}
          onClick={() => setTab('ledger')}
        >
          Lookup &amp; adjustments
        </button>{' '}
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'topups'}
          className={tab === 'topups' ? '' : 'button-secondary'}
          onClick={() => setTab('topups')}
        >
          Top-ups
        </button>
      </div>

      {tab === 'topups' ? (
        <TopUpsTab canAdjust={canAdjust} isAdmin={isAdmin} />
      ) : (
        <>
          <section aria-labelledby="coins-participant-h">
        <h2 id="coins-participant-h">Participant</h2>
        <form ref={lookup.formRef} onSubmit={onLookup} noValidate aria-label="Participant lookup">
          <Field id="coins-uid" label="Unique User ID" value={uid} onChange={setUid} error={uidError ?? lookup.fieldErrors.unique_user_id} autoComplete="off" />
          <FormError message={lookup.formError} />
          <RetryAfter message={lookup.retry.message} wait={lookup.retry.wait} />
          <p>
            <button type="submit" disabled={lookup.disabled}>
              Look up
            </button>
          </p>
        </form>
        {view && (
          <div aria-label="Participant coins">
            <p>
              {view.participant.full_name} ({view.participant.unique_user_id}), account {view.participant.state}.
            </p>
            <ul>
              <li>Confirmed balance: {view.balance.confirmed_balance}</li>
              <li>Held: {view.balance.active_holds}</li>
              <li>Available: {view.balance.available_balance}</li>
            </ul>
            {(view.open_requests.adjustments.length > 0 || view.open_requests.reversals.length > 0) && (
              <p>Open requests: {[...view.open_requests.adjustments, ...view.open_requests.reversals].join(', ')}</p>
            )}
            {canAdjust && <AdjustForm participant={view.participant} onResult={done} />}
          </div>
        )}
      </section>

      {canAdjust && (
        <section aria-labelledby="coins-reverse-h">
          <h2 id="coins-reverse-h">Reverse an entry</h2>
          <form ref={entryLookup.formRef} onSubmit={onEntry} noValidate aria-label="Entry lookup">
            <Field id="coins-tx" label="Transaction id" value={tx} onChange={setTx} error={txError ?? entryLookup.fieldErrors.transaction_id} autoComplete="off" />
            <FormError message={entryLookup.formError} />
            <RetryAfter message={entryLookup.retry.message} wait={entryLookup.retry.wait} />
            <p>
              <button type="submit" disabled={entryLookup.disabled}>
                Look up entry
              </button>
            </p>
          </form>
        </section>
      )}
        </>
      )}
      <Dialog open={entry !== null} title={entry ? `Reverse ${entry.transaction_id}` : ''} onClose={() => { if (!busy) setEntry(null) }} dismissOnBackdrop={!busy} dismissOnEscape={!busy}>
        {entry && <ReversalForm entry={entry} isAdmin={isAdmin} onBusy={setBusy} onCancel={() => setEntry(null)} onResult={done} />}
      </Dialog>
    </>
  )
}
