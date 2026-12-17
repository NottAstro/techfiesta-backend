import type { ReactNode } from 'react'
import { Link } from 'react-router'
import { formatInstant } from '../../auth/roleLabels'
import { Loading, ErrorState } from '../../components/states/States'
import {
  loadActivity,
  loadCoins,
  loadContent,
  loadEvents,
  loadFestival,
  loadPeople,
} from '../../api/dashboard'
import { STATE_LABELS } from '../events/eventShared'
import styles from './Dashboard.module.css'
import { NavIcon } from '../../components/navIcons'
import { useCard } from './useCard'
import type { CardState } from './useCard'


// Slice 4.14a1: the Admin's analytics group cards; re-exported here so the shell tests' one stub covers them.
export { AnalyticsGroups } from '../analytics/GroupCards'
// Slice 4.14d (C-1): the scoped staff roles' card, re-exported for the same reason.
export { ScopedCard } from './ScopedCard'

const ICONS: Record<string, string> = {
  'dash-festival': '/settings',
  'dash-events': '/events',
  'dash-content': '/content',
  'dash-people': '/accounts',
  'dash-coins': '/coins',
  'dash-activity': '/my-activity',
  'dash-modules': '/permissions',
}

function Card({ id, title, wide, links, children }: { id: string; title: string; wide?: boolean; links?: ReactNode; children: ReactNode }) {
  return (
    <section aria-labelledby={id} className={`${styles.card} ${wide ? styles.wide : ''}`}>
      <h2 id={id}>
        <span className={styles.icon} aria-hidden="true">
          <NavIcon to={ICONS[id] ?? '/'} />
        </span>
        {title}
      </h2>
      {children}
      {links !== undefined && <div className={styles.links}>{links}</div>}
    </section>
  )
}

function Body<T>({ state, retry, children }: { state: CardState<T>; retry: () => void; children: (data: T) => ReactNode }) {
  if (state.kind === 'loading') return <Loading label="Loading…" />
  if (state.kind === 'error') return <ErrorState message={state.message} onRetry={retry} />
  return <>{children(state.data)}</>
}

function Open({ to, label }: { to: string; label: string }) {
  return (
    <Link to={to} className="tap-link">
      {label}
    </Link>
  )
}

const day = (iso: string) => {
  const d = new Date(`${iso}T00:00:00Z`)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString('en-IN', { timeZone: 'UTC', day: 'numeric', month: 'long', year: 'numeric' })
}

export function FestivalCard({ isAdmin }: { isAdmin: boolean }) {
  const { state, retry } = useCard(() => loadFestival(isAdmin))
  return (
    <Card id="dash-festival" title="Festival" links={isAdmin ? <Open to="/settings/festival" label="Open festival settings" /> : undefined}>
      <Body state={state} retry={retry}>
        {(f) => (
          <>
            {f.name !== null ? <p className={styles.big}>{f.name}</p> : <p>Name not set</p>}
            {f.edition !== null && <p>Edition: {f.edition}</p>}
            <p>
              {f.start === null
                ? 'Dates not set'
                : f.end === null || f.end === f.start
                  ? day(f.start)
                  : `${day(f.start)} to ${day(f.end)}`}
            </p>
          </>
        )}
      </Body>
    </Card>
  )
}

export function EventsCard() {
  const { state, retry } = useCard(loadEvents)
  return (
    <Card id="dash-events" title="Events" links={<Open to="/events" label="Open events" />}>
      <Body state={state} retry={retry}>
        {(e) =>
          e.total === 0 ? (
            <p>No events yet.</p>
          ) : (
            <>
              <p className={styles.big}>{e.total}</p>
              <p className={styles.muted}>events in total</p>
              <ul className={styles.stats} aria-label="Events by state">
                {e.byState.map((s) => (
                  <li key={s.state}>
                    <span>{STATE_LABELS[s.state]}</span>
                    <span className={styles.num}>{s.count}</span>
                  </li>
                ))}
              </ul>
            </>
          )
        }
      </Body>
    </Card>
  )
}

export function ContentCard() {
  const { state, retry } = useCard(loadContent)
  return (
    <Card id="dash-content" title="Public content" links={<Open to="/content" label="Open content" />}>
      <Body state={state} retry={retry}>
        {(c) =>
          c.sponsors + c.speakers + c.faq === 0 ? (
            <p>No public content yet.</p>
          ) : (
            <ul className={styles.stats}>
              <li>
                <span>Sponsors</span>
                <span className={styles.num}>{c.sponsors}</span>
              </li>
              <li>
                <span>Speakers and judges</span>
                <span className={styles.num}>{c.speakers}</span>
              </li>
              <li>
                <span>FAQ entries</span>
                <span className={styles.num}>{c.faq}</span>
              </li>
            </ul>
          )
        }
      </Body>
    </Card>
  )
}

export function PeopleCard({ wantStaff, wantApprovals, allAccounts }: { wantStaff: boolean; wantApprovals: boolean; allAccounts: boolean }) {
  const { state, retry } = useCard(() => loadPeople(wantStaff, wantApprovals, allAccounts))
  return (
    <Card
      id="dash-people"
      title="People"
      links={
        <>
          {wantStaff && <Open to="/accounts" label="Open staff accounts" />}
          {wantApprovals && <Open to="/approvals" label="Open external approvals" />}
        </>
      }
    >
      <Body state={state} retry={retry}>
        {(p) => (
          <ul className={styles.stats}>
            {p.staff !== null && (
              <li>
                <span>Staff accounts</span>
                <span className={styles.num}>{p.staff}</span>
              </li>
            )}
            {p.participants !== null && (
              <li>
                <span>Participants</span>
                <span className={styles.num}>{p.participants}</span>
              </li>
            )}
            {p.volunteers !== null && (
              <li>
                <span>Volunteers</span>
                <span className={styles.num}>{p.volunteers}</span>
              </li>
            )}
            {p.awaitingApproval !== null && (
              <li>
                <span>External participants waiting for approval</span>
                <span className={styles.num}>{p.awaitingApproval}</span>
              </li>
            )}
          </ul>
        )}
      </Body>
    </Card>
  )
}

export function CoinsCard({ isAdmin }: { isAdmin: boolean }) {
  const { state, retry } = useCard(loadCoins)
  return (
    <Card id="dash-coins" title="Coins" links={<Open to="/coins/requests" label={isAdmin ? 'Open coin requests' : 'Open my coin requests'} />}>
      <Body state={state} retry={retry}>
        {(c) => {
          const total = c.adjustments + c.reversals
          return total === 0 ? (
            <p>{isAdmin ? 'No coin requests are waiting for approval.' : 'None of your coin requests are waiting for approval.'}</p>
          ) : (
            <>
              <p className={styles.big}>{total}</p>
              <p className={styles.muted}>{isAdmin ? 'correction requests waiting for approval' : 'of your requests waiting for approval'}</p>
              <ul className={styles.stats}>
                <li>
                  <span>Adjustments</span>
                  <span className={styles.num}>{c.adjustments}</span>
                </li>
                <li>
                  <span>Reversals</span>
                  <span className={styles.num}>{c.reversals}</span>
                </li>
              </ul>
            </>
          )
        }}
      </Body>
    </Card>
  )
}

/** The audit page shows the action code as stored and has no label helper; this only makes the code readable. */
const readable = (action: string) => {
  const text = action.replace(/[._]+/g, ' ').trim().toLowerCase()
  return text.charAt(0).toUpperCase() + text.slice(1)
}

export function ActivityCard({ fullAudit }: { fullAudit: boolean }) {
  const { state, retry } = useCard(() => loadActivity(fullAudit))
  return (
    <Card id="dash-activity" title="Recent activity" wide links={<Open to={fullAudit ? '/audit' : '/my-activity'} label={fullAudit ? 'Open audit log' : 'Open my activity'} />}>
      <Body state={state} retry={retry}>
        {(rows) =>
          rows.length === 0 ? (
            <p>No recent activity.</p>
          ) : (
            <ul className={styles.list}>
              {rows.map((row) => (
                <li key={row.audit_id}>
                  <span>{readable(row.action)}</span>
                  <time dateTime={row.created_at} className={styles.muted}>
                    {formatInstant(row.created_at)}
                  </time>
                </li>
              ))}
            </ul>
          )
        }
      </Body>
    </Card>
  )
}

const UNDER_DEVELOPMENT = [
  'Registration and checkout',
  'Payments',
  'SideQuest',
  'Predictions',
  'Redemption and vendors',
  'Announcements',
  'Accommodation',
]

export function ModulesCard() {
  return (
    <Card id="dash-modules" title="Modules under development" wide>
      <p className={styles.muted}>These parts of the platform are being built and are not available yet.</p>
      <ul>
        {UNDER_DEVELOPMENT.map((m) => (
          <li key={m}>{m}</li>
        ))}
      </ul>
    </Card>
  )
}

