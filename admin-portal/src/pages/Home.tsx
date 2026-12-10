import { PageHeading } from '../components/PageHeading'
import { ROLE_LABELS } from '../auth/roleLabels'
import { useAuth } from '../auth/AuthProvider'
import { can } from '../auth/capabilities'
import { ActivityCard, CoinsCard, ContentCard, EventsCard, FestivalCard, ModulesCard, PeopleCard } from './dashboard/Cards'
import styles from './dashboard/Dashboard.module.css'

/** The dashboard. A card is rendered, and its requests made, only when the nav would offer the role the screen
 *  the card links to (same capabilities as navItemsFor). Hiding is a convenience; the backend enforces access. */
export function Home() {
  const { account } = useAuth()
  if (account === null) return null
  const role = account.role
  const wantStaff = can(role, 'MANAGE_VOLUNTEERS')
  const wantApprovals = can(role, 'APPROVE_EXTERNAL')
  return (
    <>
      <PageHeading>Home</PageHeading>
      <p>
        Signed in as {account.name} ({ROLE_LABELS[role]})
      </p>
      <div className={styles.grid}>
        <FestivalCard isAdmin={can(role, 'CONFIGURE_PLATFORM')} />
        {can(role, 'VIEW_EVENTS') && <EventsCard />}
        {can(role, 'MANAGE_CONTENT') && <ContentCard />}
        {(wantStaff || wantApprovals) && <PeopleCard wantStaff={wantStaff} wantApprovals={wantApprovals} allAccounts={can(role, 'CREATE_STAFF_ACCOUNT')} />}
        {can(role, 'ADJUST_COINS') && <CoinsCard isAdmin={can(role, 'APPROVE_COIN_ADJUSTMENTS')} />}
        {can(role, 'VIEW_OWN_HISTORY') && <ActivityCard fullAudit={can(role, 'VIEW_FULL_AUDIT')} />}
        <ModulesCard />
      </div>
    </>
  )
}
