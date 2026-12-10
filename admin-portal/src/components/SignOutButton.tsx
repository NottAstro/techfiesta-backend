import { useState } from 'react'
import { useAuth } from '../auth/AuthProvider'

/** Sign-out with a visible failure message: a failed sign-out keeps the user signed in and says so. */
export function SignOutButton() {
  const { signOut } = useAuth()
  const [failed, setFailed] = useState(false)
  return (
    <>
      <button
        type="button"
        onClick={() => {
          setFailed(false)
          signOut().catch(() => setFailed(true))
        }}
      >
        Sign out
      </button>
      {failed && (
        <p role="alert" className="form-error">
          Could not sign out. Try again.
        </p>
      )}
    </>
  )
}
