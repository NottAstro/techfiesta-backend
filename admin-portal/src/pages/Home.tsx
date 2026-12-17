import { PageHeading } from '../components/PageHeading'
import { ROLE_LABELS } from '../auth/roleLabels'
import { useAuth } from '../auth/AuthProvider'
import { can } from '../auth/capabilities'
import { ActivityCard, AnalyticsGroups, CoinsCard, ContentCard, EventsCard, FestivalCard, ModulesCard, PeopleCard, ScopedCard } from './dashboard/Cards'
import styles from './dashboard/Dashboard.module.css'
import { Link } from 'react-router'
import { NavIcon } from '../components/navIcons'

/** The dashboard. A card is rendered, and its requests made, only when the nav would offer the role the screen
 *  the card links to (same capabilities as navItemsFor). Hiding is a convenience; the backend enforces access. */
export function Home() {
  const { account } = useAuth()
  if (account === null) return null
  const role = account.role
  const wantStaff = can(role, 'MANAGE_VOLUNTEERS')
  const wantApprovals = can(role, 'APPROVE_EXTERNAL')
  const analytics = can(role, 'VIEW_ANALYTICS')
  const actions = [
    can(role, 'VIEW_EVENTS') && { to: '/events', icon: '/events', label: 'Manage events', text: 'Create, edit and publish events' },
    can(role, 'MANAGE_CONTENT') && { to: '/content/faq/new', icon: '/content', label: 'Add an FAQ entry', text: 'Shows on the public site' },
    can(role, 'MANAGE_CONTENT') && { to: '/content/sponsors/new', icon: '/content', label: 'Add a sponsor', text: 'Name, tier, website and logo' },
    can(role, 'VIEW_COIN_LEDGER') && { to: '/coins', icon: '/coins', label: 'Look up coins', text: 'A participant’s balance and history' },
    wantApprovals && { to: '/approvals', icon: '/approvals', label: 'Review sign-ups', text: 'Students from other colleges' },
    can(role, 'CONFIGURE_PLATFORM') && { to: '/settings/festival', icon: '/settings', label: 'Edit festival details', text: 'Name, dates and contact' },
  ].filter((a): a is { to: string; icon: string; label: string; text: string } => Boolean(a))
  return (
    <>
      <header className={styles.hero}>
        <div>
          <PageHeading>Home</PageHeading>
          <p className={styles.signed}>
            Signed in as {account.name} ({ROLE_LABELS[role]})
          </p>
        </div>
      </header>
      {actions.length > 0 && (
        <nav aria-label="Quick actions" className={styles.actions}>
          {actions.map((a) => (
            <Link key={a.to} to={a.to} className={styles.action}>
              <span className={styles.actionIcon}>
                <NavIcon to={a.icon} />
              </span>
              <span>
                <b>{a.label}</b>
                <small>{a.text}</small>
              </span>
            </Link>
          ))}
        </nav>
      )}
      <div className={styles.grid}>
        <FestivalCard isAdmin={can(role, 'CONFIGURE_PLATFORM')} />
        {/* Slice 4.14a1 (plan A.8): the Admin sees the analytics groups instead of the demonstration count cards. */}
        {analytics && <AnalyticsGroups />}
        {/* Slice 4.14d (C-1): each scoped staff role's own module, assigned events or stall. */}
        {can(role, 'VIEW_SCOPED_DASHBOARD') && <ScopedCard />}
        {!analytics && can(role, 'VIEW_EVENTS') && <EventsCard />}
        {!analytics && can(role, 'MANAGE_CONTENT') && <ContentCard />}
        {!analytics && (wantStaff || wantApprovals) && <PeopleCard wantStaff={wantStaff} wantApprovals={wantApprovals} allAccounts={can(role, 'CREATE_STAFF_ACCOUNT')} />}
        {!analytics && can(role, 'ADJUST_COINS') && <CoinsCard isAdmin={can(role, 'APPROVE_COIN_ADJUSTMENTS')} />}
        {can(role, 'VIEW_OWN_HISTORY') && <ActivityCard fullAudit={can(role, 'VIEW_FULL_AUDIT')} />}
        <ModulesCard />
      </div>
    </>
  )
}
