import type { ReactNode } from 'react'
import { Link } from 'react-router'
import type { Role } from '../api/types'
import { useAuth } from '../auth/AuthProvider'
import { navItemsFor } from '../auth/capabilities'
import { PageHeading } from './PageHeading'

/** The client-side gate: a role the navigation does not offer this page to sees "No access" and no request is
 *  made. Hiding is a convenience (FR-RBAC-3); the backend answers 403 either way and its 403 is shown. */
export function NavGate({ path, children }: { path: string; children: (role: Role) => ReactNode }) {
  const { account } = useAuth()
  if (account === null) return null
  if (!navItemsFor(account.role).some((i) => i.to === path)) {
    return (
      <>
        <PageHeading>No access</PageHeading>
        <p>You do not have access to this page.</p>
        <Link to="/">Back to Home</Link>
      </>
    )
  }
  return <>{children(account.role)}</>
}
