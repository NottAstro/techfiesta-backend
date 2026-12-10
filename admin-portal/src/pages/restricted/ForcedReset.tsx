import { useAuth } from '../../auth/AuthProvider'
import { PageHeading } from '../../components/PageHeading'
import { SignOutButton } from '../../components/SignOutButton'
import { ResetFlow } from '../public/ResetFlow'

export const RESET_DONE_NOTICE = 'Password reset. Sign in with your new password.'

/** FORCE_PASSWORD_RESET: password/change is refused for this state (OD-30 b), so the emailed-code reset is
 *  the only way out. The id is the signed-in account's email and cannot be edited. */
export function ForcedReset() {
  const { account, signOut, endSession } = useAuth()
  const email = account?.email ?? ''
  return (
    <main>
      <PageHeading>Password reset required</PageHeading>
      <p>An Admin has required a password reset. We will email you a code.</p>
      {email === '' ? (
        <p role="alert" className="form-error">
          This account has no email address on file. Sign out and ask an Admin for help.
        </p>
      ) : (
        <ResetFlow
          initialId={email}
          lockId
          onDone={async () => {
            // The reset ends the account's sessions server-side; sign out tolerates the resulting 401. Whatever
            // happens, the user lands on /login with the message.
            await signOut().catch(() => undefined)
            endSession(RESET_DONE_NOTICE)
          }}
        />
      )}
      <SignOutButton />
    </main>
  )
}
