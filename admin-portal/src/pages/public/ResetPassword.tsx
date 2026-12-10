import { useState } from 'react'
import { Link } from 'react-router'
import { useAuth } from '../../auth/AuthProvider'
import { PageHeading } from '../../components/PageHeading'
import { ResetFlow } from './ResetFlow'
import { SignedInNotice } from './SignedInNotice'

export function ResetPassword() {
  const { account } = useAuth()
  const [done, setDone] = useState(false)
  if (account !== null) return <SignedInNotice />
  if (done) {
    return (
      <main>
        <PageHeading>Password changed</PageHeading>
        <p>Your password is changed. Sign in with the new password.</p>
        <p>
          <Link to="/login">Go to sign in</Link>
        </p>
      </main>
    )
  }
  return (
    <main>
      <PageHeading>Reset your password</PageHeading>
      <ResetFlow onDone={() => setDone(true)} />
      <p>
        <Link to="/login">Back to sign in</Link>
      </p>
    </main>
  )
}
