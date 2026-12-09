import { PageHeading } from '../../components/PageHeading'
import { SignOutButton } from '../../components/SignOutButton'
import { useAuth } from '../../auth/AuthProvider'

/** OD-37: a signed-in user who opens a setup or reset link is told to sign out first. Never signed out
 *  silently. */
export function SignedInNotice() {
  const { account } = useAuth()
  return (
    <main>
      <PageHeading>Sign out first</PageHeading>
      <p>Signed in as {account?.name ?? 'this account'}: sign out first, then open the link again.</p>
      <SignOutButton />
    </main>
  )
}
