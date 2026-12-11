import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { createMarket, getMarket, updateMarket } from '../../api/predictions'
import type { Market, MarketPatch, OutcomeInput } from '../../api/predictions'
import { MARKET_REF } from '../../api/predictions'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { ErrorState, Loading } from '../../components/states/States'
import { useApiForm } from '../../hooks/useApiForm'
import { useLoad } from '../../hooks/useLoad'
import { istLocal } from '../events/eventShared'
import { FORM_KEYS, STALE_TEXT, isStale, istToIso, useEventOptions, wholeOrText } from './shared'

// Slice 4.10 (plan section 12): create a DRAFT market and edit it. A DRAFT market may change any field; an OPEN one
// only "Closes at" and, until the first stake, the rates, and each such change needs a reason (CONVENTIONS 9j).

const MAX_OUTCOMES = 20
const MIN_OUTCOMES = 2

export function CreateMarket() {
  return <NavGate path="/predictions">{() => <FormPage ref_={null} />}</NavGate>
}

export function EditMarket() {
  const { ref = '' } = useParams()
  return <NavGate path="/predictions">{() => <FormPage ref_={ref} />}</NavGate>
}

function FormPage({ ref_ }: { ref_: string | null }) {
  if (ref_ === null) return <MarketFormBody market={null} onReload={() => undefined} />
  if (!MARKET_REF.test(ref_)) return <NotFound />
  return <EditLoader ref_={ref_} />
}

function NotFound() {
  return (
    <>
      <PageHeading>Market not found</PageHeading>
      <p>There is no such market.</p>
      <Link to="/predictions" className="tap-link">Back to Predictions</Link>
    </>
  )
}

function EditLoader({ ref_ }: { ref_: string }) {
  const { state, reload } = useLoad(() => getMarket(ref_), [ref_])
  const [generation, setGeneration] = useState(0)
  if (state.kind === 'loading') return <Loading />
  if (state.kind === 'error') return <ErrorState message={state.message} onRetry={state.noAccess ? undefined : () => reload({ quiet: false })} />
  return (
    <MarketFormBody
      key={`${state.data.revision}-${generation}`}
      market={state.data}
      onReload={() => {
        setGeneration((n) => n + 1)
        reload()
      }}
    />
  )
}

interface Values {
  event_id: string
  question: string
  description: string
  min_stake: string
  max_stake: string
  opens_at: string
  closes_at: string
  multiple_outcomes: boolean
  exclude_registered: boolean
  show_totals: boolean
  outcomes: Array<{ label: string; bonus_rate: string }>
  reason: string
}

function initial(market: Market | null): Values {
  if (market === null) {
    return {
      event_id: '', question: '', description: '', min_stake: '', max_stake: '', opens_at: '', closes_at: '',
      multiple_outcomes: false, exclude_registered: true, show_totals: false,
      outcomes: [{ label: '', bonus_rate: '' }, { label: '', bonus_rate: '' }], reason: '',
    }
  }
  return {
    event_id: String(market.event.id), question: market.question, description: market.description,
    min_stake: String(market.min_stake), max_stake: String(market.max_stake),
    opens_at: istLocal(market.opens_at), closes_at: istLocal(market.closes_at),
    multiple_outcomes: market.multiple_outcomes, exclude_registered: market.exclude_registered, show_totals: market.show_totals,
    outcomes: market.outcomes.map((o) => ({ label: o.label, bonus_rate: o.bonus_rate })), reason: '',
  }
}

/** The largest bonus a single participant could earn on an outcome (the maximum stake times the rate, rounded
 *  up to a whole coin, whole-number arithmetic). Shown only when both numbers are plain, so nothing is guessed. */
function worstCase(maxStake: string, rate: string): string | null {
  const stake = /^\d{1,10}$/.test(maxStake.trim()) ? Number(maxStake.trim()) : null
  const m = /^(\d{1,3})\.(\d{2})$/.exec(rate.trim())
  if (stake === null || m === null) return null
  const x100 = Number(m[1]) * 100 + Number(m[2])
  return String(Math.ceil((stake * x100) / 100))
}

function MarketFormBody({ market, onReload }: { market: Market | null; onReload: () => void }) {
  const navigate = useNavigate()
  const form = useApiForm(FORM_KEYS)
  const { events, failed } = useEventOptions()
  const [v, setV] = useState<Values>(() => initial(market))
  const [stale, setStale] = useState(false)
  const [reasonMissing, setReasonMissing] = useState<string | undefined>()
  const original = initial(market)
  const creating = market === null
  const draft = creating || market.state === 'DRAFT'
  const open = !creating && market.state === 'OPEN'
  const set = <K extends keyof Values>(key: K, value: Values[K]) => setV((s) => ({ ...s, [key]: value }))
  const setOutcome = (i: number, patch: Partial<OutcomeInput>) => setV((s) => ({ ...s, outcomes: s.outcomes.map((o, n) => (n === i ? { ...o, ...patch } : o)) }))
  const err = (key: string) => form.fieldErrors[key]

  useEffect(() => {
    if (stale) document.getElementById('pm-stale')?.focus()
  }, [stale])

  if (!creating && !draft && !open) {
    return (
      <>
        <PageHeading>Edit market {market.id}</PageHeading>
        <p role="status">A {market.state.toLowerCase()} market can no longer be edited.</p>
        <Link to={`/predictions/${market.id}`} className="tap-link">Back to the market</Link>
      </>
    )
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    setStale(false)
    const rates = v.outcomes.map((o) => ({ label: o.label.trim(), bonus_rate: o.bonus_rate.trim() }))
    let run: () => Promise<{ market: { id: string } }>
    if (market === null) {
      run = () =>
        createMarket({
          event_id: wholeOrText(v.event_id),
          question: v.question.trim(),
          description: v.description.trim(),
          min_stake: wholeOrText(v.min_stake),
          max_stake: wholeOrText(v.max_stake),
          opens_at: istToIso(v.opens_at),
          closes_at: istToIso(v.closes_at),
          multiple_outcomes: v.multiple_outcomes,
          exclude_registered: v.exclude_registered,
          show_totals: v.show_totals,
          outcomes: rates,
        })
    } else {
      const body: MarketPatch = { revision: market.revision }
      if (draft) {
        if (v.question !== original.question) body.question = v.question.trim()
        if (v.description !== original.description) body.description = v.description.trim()
        if (v.min_stake !== original.min_stake) body.min_stake = wholeOrText(v.min_stake)
        if (v.max_stake !== original.max_stake) body.max_stake = wholeOrText(v.max_stake)
        if (v.opens_at !== original.opens_at) body.opens_at = istToIso(v.opens_at)
        for (const k of ['multiple_outcomes', 'exclude_registered', 'show_totals'] as const) if (v[k] !== original[k]) body[k] = v[k]
        if (JSON.stringify(v.outcomes) !== JSON.stringify(original.outcomes)) body.outcomes = rates
      } else {
        const rateChanged = v.outcomes.some((o, i) => o.bonus_rate !== original.outcomes[i]?.bonus_rate)
        if (rateChanged) body.outcomes = v.outcomes.map((o, i) => ({ outcome: market.outcomes[i]?.outcome ?? i + 1, bonus_rate: o.bonus_rate.trim() }))
      }
      if (v.closes_at !== original.closes_at) body.closes_at = istToIso(v.closes_at)
      if (open) {
        if (v.reason.trim() === '') {
          form.clearErrors()
          setReasonMissing('A reason is required.')
          document.getElementById('pm-reason')?.focus()
          return
        }
        body.reason = v.reason.trim()
      } else if (v.reason.trim() !== '') body.reason = v.reason.trim()
      run = () => updateMarket(market.id, body)
    }
    setReasonMissing(undefined)
    let saved: string | undefined
    const ok = await form.run(async () => {
      try {
        saved = (await run()).market.id
      } catch (error) {
        if (isStale(error)) setStale(true)
        throw error
      }
    })
    if (ok && saved !== undefined) navigate(`/predictions/${saved}`, { state: { notice: creating ? 'Market created as a draft.' : 'Market updated.' } })
  }

  const ratesLocked = open && market.has_stakes
  const title = creating ? 'Create a market' : `Edit market ${market.id}`

  return (
    <>
      <PageHeading>{title}</PageHeading>
      {open && <p>This market is open. Only the closing time and, until the first stake, the bonus rates can change, and a reason is required.</p>}
      {!creating && <Link to={`/predictions/${market.id}`} className="tap-link">Back to the market</Link>}
      <form ref={form.formRef} onSubmit={submit} noValidate aria-label={title}>
        {creating ? (
          <SelectField
            id="pm-event_id"
            label="Event"
            value={v.event_id}
            onChange={(x) => set('event_id', x)}
            error={err('event_id')}
            options={[{ value: '', label: 'Choose an event' }, ...(events ?? []).map((e) => ({ value: String(e.id), label: `${e.title} (${e.ref})` }))]}
          />
        ) : (
          <p>
            Event: {market.event.title} ({market.event.ref})
          </p>
        )}
        {creating && failed && <p className="hint">The event list could not be loaded. Reload the page to try again.</p>}
        <Field id="pm-question" label="Question" value={v.question} onChange={(x) => set('question', x)} error={err('question')} readOnly={!draft} hint="Up to 300 characters." />
        <Field id="pm-description" label="Description (optional)" multiline rows={4} value={v.description} onChange={(x) => set('description', x)} error={err('description')} readOnly={!draft} />
        <Field id="pm-min_stake" label="Minimum stake (coins)" inputMode="numeric" value={v.min_stake} onChange={(x) => set('min_stake', x)} error={err('min_stake')} readOnly={!draft} />
        <Field id="pm-max_stake" label="Maximum stake per participant (coins)" inputMode="numeric" value={v.max_stake} onChange={(x) => set('max_stake', x)} error={err('max_stake')} readOnly={!draft} />
        <Field id="pm-opens_at" label="Opens at" type="datetime-local" value={v.opens_at} onChange={(x) => set('opens_at', x)} error={err('opens_at')} readOnly={!draft} hint="Indian Standard Time (UTC+05:30)." />
        <Field id="pm-closes_at" label="Closes at" type="datetime-local" value={v.closes_at} onChange={(x) => set('closes_at', x)} error={err('closes_at')} hint="Indian Standard Time (UTC+05:30)." />

        <fieldset aria-describedby={err('outcomes') ? 'pm-outcomes-error' : undefined}>
          <legend>Outcomes ({MIN_OUTCOMES} to {MAX_OUTCOMES})</legend>
          <p className="hint">A winning stake comes back in full plus a bonus of the participant's total stake on the market times the rate, rounded up. Rates are written with two decimals, from 0.01 to 100.00.</p>
          {err('outcomes') && (
            <p id="pm-outcomes-error" className="field-error">
              {err('outcomes')}
            </p>
          )}
          {ratesLocked && <p className="hint">Stakes have been placed, so the rates can no longer change.</p>}
          {v.outcomes.map((o, i) => {
            const worst = worstCase(v.max_stake, o.bonus_rate)
            return (
              <div key={i} role="group" aria-label={`Outcome ${i + 1}`}>
                <Field id={`pm-outcomes-${i}-label`} label={`Outcome ${i + 1} label`} value={o.label} onChange={(x) => setOutcome(i, { label: x })} error={err(`outcomes[${i}].label`)} readOnly={!draft} />
                <Field
                  id={`pm-outcomes-${i}-bonus_rate`}
                  label={`Outcome ${i + 1} bonus rate`}
                  value={o.bonus_rate}
                  onChange={(x) => setOutcome(i, { bonus_rate: x })}
                  error={err(`outcomes[${i}].bonus_rate`) ?? err(`outcomes[${i}].outcome`)}
                  readOnly={ratesLocked}
                  hint={`Bonus: ${o.bonus_rate.trim() === '' ? '0.00' : o.bonus_rate.trim()} × stake.${worst === null ? '' : ` Largest possible bonus for one participant: ${worst} coins.`}`}
                />
                {draft && v.outcomes.length > MIN_OUTCOMES && (
                  <button type="button" className="button-secondary" aria-label={`Remove outcome ${i + 1}`} onClick={() => set('outcomes', v.outcomes.filter((_, n) => n !== i))}>
                    Remove outcome {i + 1}
                  </button>
                )}
              </div>
            )
          })}
          {draft && (
            <p>
              <button type="button" className="button-secondary" disabled={v.outcomes.length >= MAX_OUTCOMES} onClick={() => set('outcomes', [...v.outcomes, { label: '', bonus_rate: '' }])}>
                Add an outcome
              </button>
            </p>
          )}
        </fieldset>

        <fieldset>
          <legend>Rules</legend>
          <label htmlFor="pm-multiple_outcomes">
            <input id="pm-multiple_outcomes" type="checkbox" checked={v.multiple_outcomes} disabled={!draft} onChange={(e) => set('multiple_outcomes', e.target.checked)} /> Allow stakes on more than one outcome
          </label>
          <br />
          <label htmlFor="pm-exclude_registered">
            <input id="pm-exclude_registered" type="checkbox" checked={v.exclude_registered} disabled={!draft} onChange={(e) => set('exclude_registered', e.target.checked)} /> Exclude registered participants
          </label>
          <br />
          <label htmlFor="pm-show_totals">
            <input id="pm-show_totals" type="checkbox" checked={v.show_totals} disabled={!draft} onChange={(e) => set('show_totals', e.target.checked)} /> Show totals to participants
          </label>
        </fieldset>

        {!creating && (
          <ReasonField
            id="pm-reason"
            value={v.reason}
            onChange={(x) => set('reason', x)}
            error={reasonMissing ?? err('reason')}
            lead={open ? 'Required.' : 'Optional while the market is a draft.'}
          />
        )}
        {stale && (
          <div role="alert" className="form-error">
            <p id="pm-stale" tabIndex={-1}>{STALE_TEXT}</p>
            <button type="button" onClick={onReload}>Show the latest version</button>
          </div>
        )}
        <FormError message={stale ? null : form.formError} />
        <RetryAfter message={form.retry.message} wait={form.retry.wait} />
        <p>
          <button type="submit" disabled={form.disabled}>{creating ? 'Create draft market' : 'Save changes'}</button>{' '}
          <Link to={creating ? '/predictions' : `/predictions/${market.id}`} className="tap-link">Cancel</Link>
        </p>
      </form>
    </>
  )
}
