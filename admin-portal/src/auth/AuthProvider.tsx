import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import * as authApi from '../api/auth'
import { setApiErrorObserver } from '../api/client'
import { ApiError } from '../api/errors'
import type { Account } from '../api/types'

export const SESSION_ENDED = 'Your session ended. Sign in again.'

export type AuthStatus = 'loading' | 'anonymous' | 'authenticated' | 'error'

interface AuthContextValue {
  status: AuthStatus
  account: Account | null
  /** A message for the login page to announce (session ended, password changed). */
  notice: string | null
  refresh: () => Promise<void>
  /** Retry the boot /me after a network or server failure. */
  retryBoot: () => void
  signIn: (id: string, password: string) => Promise<Account>
  signOut: () => Promise<void>
  /** Drop the local session and leave a message on the login page (the server already ended it). */
  endSession: (notice: string) => void
}

const AuthContext = createContext<AuthContextValue | null>(null)

// The account lives in React state only: no web storage of any kind.
export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>('loading')
  const [account, setAccount] = useState<Account | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  // Bumped on every sign-in and sign-out, so a /me that was already in flight cannot resurrect a
  // signed-out user (or overwrite a newer sign-in).
  const generation = useRef(0)
  const hasAccount = useRef(false)

  const applyAccount = useCallback((next: Account | null) => {
    generation.current += 1
    hasAccount.current = next !== null
    setAccount(next)
    setStatus(next === null ? 'anonymous' : 'authenticated')
  }, [])

  const refresh = useCallback(async () => {
    const mine = generation.current
    try {
      const { account: next } = await authApi.fetchMe()
      if (generation.current !== mine) return
      applyAccount(next)
    } catch (error) {
      if (!(error instanceof ApiError)) throw error
      if (generation.current !== mine) return
      const unreachable = error.code === 'NETWORK_ERROR' || error.status >= 500
      if (unreachable) {
        // Not a verdict on the session: show an error state with Retry, unless someone is already signed in.
        if (!hasAccount.current) setStatus('error')
        return
      }
      applyAccount(null) // 401 and other refusals leave the app anonymous
    }
  }, [applyAccount])

  useEffect(() => {
    void refresh()
  }, [refresh])

  const retryBoot = useCallback(() => {
    setStatus('loading')
    void refresh()
  }, [refresh])

  useEffect(() => {
    setApiErrorObserver((error, path) => {
      if (path === '/auth/me' || path === '/auth/login') return
      if (error.code === 'AUTHENTICATION_REQUIRED') {
        setNotice(SESSION_ENDED)
        applyAccount(null)
      } else if (error.code === 'ACCOUNT_NOT_ACTIVE') {
        applyAccount(null)
      } else if (error.code === 'PASSWORD_CHANGE_REQUIRED') {
        void refresh()
      }
    })
    return () => setApiErrorObserver(null)
  }, [applyAccount, refresh])

  const signIn = useCallback(
    async (id: string, password: string) => {
      const { account: next } = await authApi.login(id, password)
      setNotice(null)
      applyAccount(next)
      return next
    },
    [applyAccount],
  )

  const signOut = useCallback(async () => {
    try {
      await authApi.logout()
    } catch (error) {
      // A 401 means the session was already gone; anything else keeps the user signed in and surfaces.
      if (!(error instanceof ApiError) || error.code !== 'AUTHENTICATION_REQUIRED') throw error
    }
    setNotice(null)
    applyAccount(null)
  }, [applyAccount])

  const endSession = useCallback(
    (message: string) => {
      setNotice(message)
      applyAccount(null)
    },
    [applyAccount],
  )

  const value = useMemo(
    () => ({ status, account, notice, refresh, retryBoot, signIn, signOut, endSession }),
    [status, account, notice, refresh, retryBoot, signIn, signOut, endSession],
  )
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext)
  if (value === null) throw new Error('useAuth must be used inside AuthProvider')
  return value
}
