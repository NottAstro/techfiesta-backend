import type { ReactNode } from 'react'
import { Link } from 'react-router'
import { GROUP_KEYS, GROUP_TITLES, getGroup } from '../../api/analytics'
import type { GroupAnswer, GroupKey } from '../../api/analytics'
import styles from '../dashboard/Dashboard.module.css'
import { Body, ComputedAt, FigureLink, formatValue, useReport } from './shared'
import type { LoadState } from './shared'

// The Admin's Home (plan A.8): one card per analytics group, each with its own load, "Computed at" and Refresh,
// so one slow or failing group never blocks another. The circulation imbalance is a banner above the cards.

export function ImbalanceBanner({ state }: { state: LoadState<GroupAnswer> }) {
  if (state.kind !== 'ready' || state.data.balanced !== false) return null
  return (
    <div role="alert" className="form-error">
      <strong>The coin circulation does not balance.</strong> Coins issued minus coins removed differs from the coins in
      circulation. This is a defect to investigate, not a rounding difference.{' '}
      <Link to="/reports/circulation">Open the circulation report</Link>
    </div>
  )
}

function GroupCard({ group, state, retry }: { group: GroupKey; state: LoadState<GroupAnswer>; retry: () => void }): ReactNode {
  const id = `dash-${group}`
  return (
    <section aria-labelledby={id} className={`${styles.card} ${group === 'registrations' ? styles.wide : ''}`}>
      <h2 id={id}>{GROUP_TITLES[group]}</h2>
      <Body state={state} retry={retry}>
        {(data) => (
          <>
            <ComputedAt at={data.computed_at} onRefresh={retry} />
            <ul className={styles.stats} aria-label={`${GROUP_TITLES[group]} figures`}>
              {data.figures.map((f) => (
                <li key={f.key}>
                  <FigureLink figure={f} />
                  <span className={styles.num}>{formatValue(f)}</span>
                </li>
              ))}
            </ul>
          </>
        )}
      </Body>
    </section>
  )
}

function Card({ group }: { group: GroupKey }) {
  const { state, retry } = useReport(() => getGroup(group), [group])
  return <GroupCard group={group} state={state} retry={retry} />
}

/** The coins group is loaded once here, so the banner and its card share one request. */
function CoinsAndBanner() {
  const { state, retry } = useReport(() => getGroup('coins'), [])
  return (
    <>
      <GroupCard group="coins" state={state} retry={retry} />
      <div style={{ gridColumn: '1 / -1', order: -1 }}>
        <ImbalanceBanner state={state} />
      </div>
    </>
  )
}

export function AnalyticsGroups() {
  return (
    <>
      {GROUP_KEYS.map((g) => (g === 'coins' ? <CoinsAndBanner key={g} /> : <Card key={g} group={g} />))}
    </>
  )
}
