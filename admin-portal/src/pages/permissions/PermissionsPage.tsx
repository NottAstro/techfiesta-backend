import { Link } from 'react-router'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'

// SUBJECT TO CP-Z (OD-33/OD-34). There is no account search for SideQuest Managers (plan section 12), so this
// page only points to Accounts; a SideQuest Manager is blocked in the navigation and sees "No access".
export function PermissionsPage() {
  return (
    <NavGate path="/permissions">
      {() => (
        <>
          <PageHeading>Permissions</PageHeading>
          <p>Open an account from Accounts to manage its permissions.</p>
          <p>
            <Link to="/accounts">Go to Accounts</Link>
          </p>
        </>
      )}
    </NavGate>
  )
}
