import { useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Link, useLocation, useParams } from 'react-router'
import { getMarket, MARKET_REF } from '../../api/predictions'
import type { Market, MarketOutcome, MarketWrite } from '../../api/predictions'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { ErrorState, Loading } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { useLoad } from '../../hooks/useLoad'
import { CloseDialog, OpenDialog, SettleDialog, VoidDialog } from './MarketActions'
import { STATE_LABEL, STALE_TEXT, StateBadge } from './shared'

// Slice 4.10 (plan section 12): one market for the Admin. Outcomes with their aggregates (stakes, participants and
// total staked, as the server reports them), the state history and the actions allowed in the market's state.

/** How often the market is re-read while a settle or void is being applied. */
export const POLL_MS = 3000

export function MarketDetail() {
  const { ref = '' } = useParams()
  return <NavGate path="/predictions">{() => (MARKET_REF.test(ref) ? <Loaded ref_={ref} /> : <Missing />)}</NavGate>
}

function Missing() {
  return (
    <>
      <PageHeading>Market not found</PageHeading>
      <p>There is no such market.</p>
      <Link to="/predictions" className="tap-link">Back to Predictions</Link>
    </>
  )
}

type Action = 'open' | 'close' | 'settle' | 'void' | null

function Loaded({ ref_ }: { ref_: string }) {
  const { state, reload } = useLoad(() => getMarket(ref_), [ref_])
  const location = useLocation()
  const initialNotice = (location.state as { notice?: string } | null)?.notice ?? ''
  const [toast, setToast] = useState('')
  const [notice, setNotice] = useState('')
  const [action, setAction] = useState<Action>(null)
  const staleRef = useRef<HTMLParagraphElement>(null)
  const notify = useCallback((text: string) => {
    setToast('')
    window.setTimeout(() => setToast(text), 50)
  }, [])

  useEffect(() => {
    if (initialNotice !== '') notify(initialNotice)
  }, [initialNotice, notify])

  const data = state.kind === 'ready' ? state.data : null
  const applying = data !== null && data.state === 'CLOSED' && data.resolution !== null
  // Poll while a resolution is being applied (the market stays CLOSED until no stake is ACTIVE).
  useEffect(() => {
    if (!applying) return
    const timer = window.setTimeout(() => reload(), POLL_MS)
    return () => window.clearTimeout(timer)
  }, [applying, data, reload])

  useEffect(() => {
    if (notice !== '') staleRef.current?.focus()
  }, [notice])

  if (state.kind === 'loading') return <Loading />
  if (state.kind === 'error') return <ErrorState message={state.message} onRetry={state.noAccess ? undefined : () => reload({ quiet: false })} />
  const market = state.data

  const onStale = () => {
    setNotice(STALE_TEXT)
    reload()
  }
  const done = (text: string) => (result: MarketWrite) => {
    setAction(null)
    setNotice('')
    notify(result.progress !== undefined ? `${text} Stakes are being resolved: ${result.progress.stakes - result.progress.active} of ${result.progress.stakes} done.` : text)
    reload()
  }
  const dialog = { market, onClose: () => setAction(null), onStale }

  return (
    <>
      <PageHeading>Market {market.id}</PageHeading>
      <p>
        <Link to="/predictions" className="tap-link">Back to Predictions</Link>
      </p>
      <Toast message={toast} />
      {notice !== '' && (
        <div role="alert" className="form-error">
          <p ref={staleRef} tabIndex={-1}>{notice}</p>
        </div>
      )}
      <h2>{market.question}</h2>
      {market.description !== '' && <p>{market.description}</p>}
      <Summary market={market} />
      <Progress market={market} />
      <Outcomes market={market} />
      <History market={market} />
      <ActionBar market={market} onAction={setAction} />
      <OpenDialog {...dialog} open={action === 'open'} onDone={done('Market opened.')} />
      <CloseDialog {...dialog} open={action === 'close'} onDone={done('Market closed.')} />
      <SettleDialog {...dialog} open={action === 'settle'} onDone={done('Settlement started.')} />
      <VoidDialog {...dialog} open={action === 'void'} onDone={done('Void started.')} />
    </>
  )
}

function Row({ term, children }: { term: string; children: ReactNode }) {
  return (
    <>
      <dt>{term}</dt>
      <dd>{children}</dd>
    </>
  )
}

function Summary({ market }: { market: Market }) {
  return (
    <dl aria-label="Market details">
      <Row term="State"><StateBadge state={market.state} /></Row>
      <Row term="Event">{market.event.title} ({market.event.ref}), {market.event.state.toLowerCase().replace(/_/g, ' ')}</Row>
      <Row term="Opens at">{formatInstant(market.opens_at)}</Row>
      <Row term="Closes at">{formatInstant(market.closes_at)}</Row>
      <Row term="Stake limits">{market.min_stake} to {market.max_stake} coins per participant</Row>
      <Row term="Stakes on more than one outcome">{market.multiple_outcomes ? 'Allowed' : 'Not allowed'}</Row>
      <Row term="Registered participants">{market.exclude_registered ? 'Excluded' : 'May stake'}</Row>
      <Row term="Totals shown to participants">{market.show_totals ? 'Yes' : 'No'}</Row>
      <Row term="Rates version">{market.basis_version}</Row>
    </dl>
  )
}

function Progress({ market }: { market: Market }) {
  if (market.resolution === null) return null
  const { stakes, active } = market.progress
  const resolved = stakes - active
  const finished = market.state === 'SETTLED' || market.state === 'VOIDED'
  return (
    <section aria-labelledby="pm-progress-heading">
      <h2 id="pm-progress-heading">Resolution</h2>
      <p>
        {market.resolution.kind === 'VOID' ? 'Voided' : `Settled to ${labelOf(market, market.resolution.winning_outcome)}`}
        {market.resolution.by ? ` by ${market.resolution.by}` : ''}
        {market.resolution.at ? `, ${formatInstant(market.resolution.at)}` : ''}.
        {market.resolution.reason !== '' && <> Note: {market.resolution.reason}</>}
      </p>
      <progress aria-label="Stakes resolved" value={resolved} max={Math.max(stakes, 1)} />
      <p role="status">
        {finished ? `All ${stakes} stakes are resolved.` : `${resolved} of ${stakes} stakes resolved. This page updates by itself.`}
      </p>
    </section>
  )
}

const labelOf = (market: Market, position: number | null) => market.outcomes.find((o) => o.outcome === position)?.label ?? 'an outcome'

function Outcomes({ market }: { market: Market }) {
  return (
    <section aria-labelledby="pm-outcomes-heading">
      <h2 id="pm-outcomes-heading">Outcomes</h2>
      <DataTable<MarketOutcome>
        caption="Outcomes and stake totals"
        rowKey={(o) => o.outcome}
        rows={market.outcomes}
        columns={[
          { header: 'Outcome', cell: (o) => `${o.outcome}. ${o.label}${market.resolution?.winning_outcome === o.outcome ? ' (winner)' : ''}` },
          { header: 'Bonus rate', cell: (o) => `${o.bonus_rate} × stake` },
          { header: 'Stakes', cell: (o) => String(o.stakes) },
          { header: 'Participants', cell: (o) => String(o.participants) },
          { header: 'Total staked', cell: (o) => `${o.total_staked} coins` },
          { header: 'If it wins', cell: (o) => `${o.if_wins.winners} winners, bonus total ${o.if_wins.bonus_total} coins` },
        ]}
      />
    </section>
  )
}

function History({ market }: { market: Market }) {
  const steps: Array<[string, string | null]> = [
    ['Created as a draft', market.created_at],
    ['Opened', market.opened_at],
    ['Closed', market.closed_at],
    [market.resolution === null ? 'Resolution declared' : market.resolution.kind === 'VOID' ? 'Void declared' : 'Settlement declared', market.resolution?.at ?? null],
    [market.state === 'VOIDED' ? 'Voided, all stakes resolved' : 'Settled, all stakes resolved', market.completed_at],
  ]
  return (
    <section aria-labelledby="pm-history-heading">
      <h2 id="pm-history-heading">State history</h2>
      <ol>
        {steps.filter((s): s is [string, string] => s[1] !== null).map(([label, at]) => (
          <li key={label}>
            {label}: {formatInstant(at)}
          </li>
        ))}
      </ol>
      <p className="hint">Current state: {STATE_LABEL[market.state]}.</p>
    </section>
  )
}

function ActionBar({ market, onAction }: { market: Market; onAction: (a: Action) => void }) {
  const finalised = market.event.state === 'ADMIN_FINALIZED'
  const resolving = market.resolution !== null
  return (
    <section aria-labelledby="pm-actions-heading">
      <h2 id="pm-actions-heading">Actions</h2>
      <p>
        {market.state === 'DRAFT' && (
          <>
            <Link to={`/predictions/${market.id}/edit`} className="tap-link">Edit market</Link>{' '}
            <button type="button" onClick={() => onAction('open')}>Open market</button>
          </>
        )}
        {market.state === 'OPEN' && (
          <>
            <Link to={`/predictions/${market.id}/edit`} className="tap-link">Edit closing time or rates</Link>{' '}
            <button type="button" onClick={() => onAction('close')}>Close market</button>{' '}
            <button type="button" className="button-secondary" onClick={() => onAction('void')}>Void market</button>
          </>
        )}
        {market.state === 'CLOSED' && !resolving && (
          <>
            <button type="button" disabled={!finalised} aria-describedby={finalised ? undefined : 'pm-settle-why'} onClick={() => onAction('settle')}>Settle market</button>{' '}
            <button type="button" className="button-secondary" onClick={() => onAction('void')}>Void market</button>
          </>
        )}
      </p>
      {market.state === 'CLOSED' && !resolving && !finalised && (
        <p id="pm-settle-why" className="hint">
          Settling needs the event to be finalised; it is {market.event.state.toLowerCase().replace(/_/g, ' ')} now. A market can be voided at any time.
        </p>
      )}
      {(market.state === 'SETTLED' || market.state === 'VOIDED' || (market.state === 'CLOSED' && resolving)) && <p>No actions are available for this market.</p>}
    </section>
  )
}
