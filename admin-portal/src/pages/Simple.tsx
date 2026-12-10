import { PageHeading } from '../components/PageHeading'
import { SignOutButton } from '../components/SignOutButton'

export const NotStaff = () => (
  <main>
    <PageHeading>No staff access</PageHeading>
    <p>This account has no access to the Admin Portal.</p>
    <SignOutButton />
  </main>
)

export function NotFound() {
  return (
    <>
      <PageHeading>Page not found</PageHeading>
    </>
  )
}
