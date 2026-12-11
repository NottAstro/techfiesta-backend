import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { closeMarket, openMarket, settleMarket, voidMarket } from '../../api/predictions'
import type { Market, MarketWrite } from '../../api/predictions'
import { Dialog } from '../../components/Dialog'
import { Field } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { ReasonDialog } from '../../components/ReasonDialog'
import { RetryAfter } from '../../components/RetryAfter'
import { useApiForm } from '../../hooks/useApiForm'
import { isStale } from './shared'

// Slice 4.10: the four Admin actions of a market. Each sends the `revision` it was shown with. A 409 for a stale
// revision refetches the market (`onStale`) and the error stays on the dialog; any other server error shows on its
// field (`reason`, `winning_outcome`, `note`) or in the dialog's message. A submit in flight is never repeated.

interface ActionProps {
  market: Market
  onClose: () => void
  onDone: (result: MarketWrite) => void
  onStale: () => void
}

const guard = (onStale: () => void) => (error: unknown) => {
  if (isStale(error)) onStale()
  throw error
}

/** Open (DRAFT to OPEN), after a confirmation. */
export function OpenDialog({ market, onClose, onDone, onStale, open }: ActionProps & { open: boolean }) {
  const [busy, setBusy] = useState(false)
  return (
    <Dialog open={open} title={`Open market ${market.id}`} onClose={() => { if (!busy) onClose() }} dismissOnBackdrop={!busy} dismissOnEscape={!busy}>
      <OpenForm market={market} onClose={onClose} onDone={onDone} onStale={onStale} onBusy={setBusy} />
    </Dialog>
  )
}

function OpenForm({ market, onClose, onDone, onStale, onBusy }: ActionProps & { onBusy: (b: boolean) => void }) {
  const form = useApiForm([])
  const revision = useRef(market.revision)
  revision.current = market.revision
  async function submit(event: FormEvent) {
    event.preventDefault()
    onBusy(true)
    let result: MarketWrite | undefined
    const ok = await form.run(async () => {
      try {
        result = await openMarket(market.id, revision.current)
      } catch (error) {
        guard(onStale)(error)
      }
    })
    onBusy(false)
    if (ok && result !== undefined) onDone(result)
  }
  return (
    <form onSubmit={submit} noValidate>
      <p>Opening the market lets participants stake on it from its opening time to its closing time. Check the question, outcomes and rates first.</p>
      <FormError message={form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>Open market</button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onClose}>Cancel</button>
      </p>
    </form>
  )
}

/** Close early (OPEN to CLOSED), with a required reason. */
export function CloseDialog({ market, open, onClose, onDone, onStale }: ActionProps & { open: boolean }) {
  const revision = useRef(market.revision)
  revision.current = market.revision
  return (
    <ReasonDialog
      open={open}
      title={`Close market ${market.id}`}
      submitLabel="Close market"
      onClose={onClose}
      extraFields={['revision', 'state']}
      onSubmit={async (reason) => {
        try {
          onDone(await closeMarket(market.id, revision.current, reason))
        } catch (error) {
          guard(onStale)(error)
        }
      }}
    >
      <p>Closing stops new stakes now. Stakes already placed stay held until the market is settled or voided.</p>
    </ReasonDialog>
  )
}

/** Void, with a required reason. An OPEN market is closed first (the API voids only a CLOSED market), then
 *  voided, in this one dialog (plan section 12). */
export function VoidDialog({ market, open, onClose, onDone, onStale }: ActionProps & { open: boolean }) {
  const revision = useRef(market.revision)
  revision.current = market.revision
  return (
    <ReasonDialog
      open={open}
      title={`Void market ${market.id}`}
      submitLabel="Void market"
      onClose={onClose}
      extraFields={['revision', 'state']}
      onSubmit={async (reason) => {
        let closedFirst = false
        try {
          if (market.state === 'OPEN') {
            const closed = await closeMarket(market.id, revision.current, reason)
            revision.current = closed.market.revision
            closedFirst = true
          }
          onDone(await voidMarket(market.id, revision.current, reason))
        } catch (error) {
          // The market is CLOSED now even though the void failed: refetch so a retry only voids.
          if (closedFirst) onStale()
          guard(onStale)(error)
        }
      }}
    >
      <p>
        Voiding returns every stake in full with no bonus.{market.state === 'OPEN' ? ' The market is open, so it is closed first, with the same reason.' : ''} This cannot be undone.
      </p>
    </ReasonDialog>
  )
}

/** Settle: choose the winning outcome, see the server's preview, and type its label to confirm. */
export function SettleDialog({ market, open, onClose, onDone, onStale }: ActionProps & { open: boolean }) {
  const [busy, setBusy] = useState(false)
  return (
    <Dialog open={open} title={`Settle market ${market.id}`} onClose={() => { if (!busy) onClose() }} dismissOnBackdrop={!busy} dismissOnEscape={!busy}>
      <SettleForm market={market} onClose={onClose} onDone={onDone} onStale={onStale} onBusy={setBusy} />
    </Dialog>
  )
}

function SettleForm({ market, onClose, onDone, onStale, onBusy }: ActionProps & { onBusy: (b: boolean) => void }) {
  const form = useApiForm(['winning_outcome', 'note', 'confirm'])
  const [choice, setChoice] = useState<number | null>(null)
  const [typed, setTyped] = useState('')
  const [note, setNote] = useState('')
  const [local, setLocal] = useState<string | undefined>()
  const revision = useRef(market.revision)
  revision.current = market.revision
  const picked = market.outcomes.find((o) => o.outcome === choice)
  useEffect(() => {
    if (local !== undefined) document.getElementById(choice === null ? 'pm-settle-choice' : 'pm-settle-confirm')?.focus()
  }, [local, choice])

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (picked === undefined) {
      form.clearErrors()
      setLocal('Choose the winning outcome.')
      return
    }
    if (typed.trim() !== picked.label) {
      form.clearErrors()
      setLocal(`Type the outcome label exactly to confirm: ${picked.label}`)
      return
    }
    setLocal(undefined)
    onBusy(true)
    let result: MarketWrite | undefined
    const ok = await form.run(async () => {
      try {
        result = await settleMarket(market.id, revision.current, picked.outcome, note.trim())
      } catch (error) {
        guard(onStale)(error)
      }
    })
    onBusy(false)
    if (ok && result !== undefined) onDone(result)
  }

  const others = picked === undefined ? [] : market.outcomes.filter((o) => o.outcome !== picked.outcome)
  return (
    <form ref={form.formRef} onSubmit={submit} noValidate>
      <fieldset id="pm-settle-choice" tabIndex={-1} aria-describedby={form.fieldErrors.winning_outcome ? 'pm-settle-choice-error' : undefined}>
        <legend>Winning outcome</legend>
        {market.outcomes.map((o) => (
          <label key={o.outcome} htmlFor={`pm-settle-${o.outcome}`}>
            <input id={`pm-settle-${o.outcome}`} type="radio" name="winning_outcome" checked={choice === o.outcome} onChange={() => { setChoice(o.outcome); setLocal(undefined) }} /> {o.label}
            <br />
          </label>
        ))}
        {form.fieldErrors.winning_outcome && <p id="pm-settle-choice-error" className="field-error">{form.fieldErrors.winning_outcome}</p>}
      </fieldset>
      {picked !== undefined && (
        <div data-testid="settle-preview">
          <p>
            If "{picked.label}" wins: {picked.if_wins.winners} {picked.if_wins.winners === 1 ? 'participant wins' : 'participants win'}, and the bonus total is {picked.if_wins.bonus_total} coins ({picked.stakes} {picked.stakes === 1 ? 'stake' : 'stakes'}, {picked.total_staked} coins staked on it).
          </p>
          {others.length > 0 && (
            <ul aria-label="Stakes that would be lost">
              {others.map((o) => (
                <li key={o.outcome}>
                  {o.label}: {o.stakes} {o.stakes === 1 ? 'stake' : 'stakes'}, {o.total_staked} coins lost
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      <Field
        id="pm-settle-confirm"
        label="Type the winning outcome's label to confirm"
        value={typed}
        onChange={setTyped}
        error={local ?? form.fieldErrors.confirm}
        hint="Settling cannot be undone. Each stake is resolved one participant at a time, which takes a few seconds."
      />
      <Field id="pm-settle-note" label="Note (optional)" multiline value={note} onChange={setNote} error={form.fieldErrors.note} />
      <FormError message={form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>Settle market</button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onClose}>Cancel</button>
      </p>
    </form>
  )
}
