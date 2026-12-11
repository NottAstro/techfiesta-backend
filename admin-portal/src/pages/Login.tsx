import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { ApiError } from '../api/errors'
import { presentError } from '../api/messages'
import { SignOutButton } from '../components/SignOutButton'
import { BrandMark } from '../components/navIcons'
import { useAuth } from '../auth/AuthProvider'
import { ROUTES, routeFor } from '../auth/routeFor'
import { safeNext } from '../auth/safeNext'

const DEFAULT_RETRY_SECONDS = 60

export function Login() {
  const { status, account, notice, signIn } = useAuth()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const [id, setId] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({})
  const [formError, setFormError] = useState<string | null>(null)
  const [wait, setWait] = useState(0)
  // One polite live region, filled after mount so screen readers announce it.
  const [live, setLive] = useState('')
  const idRef = useRef<HTMLInputElement>(null)
  const passwordRef = useRef<HTMLInputElement>(null)
  const headingRef = useRef<HTMLHeadingElement>(null)

  useEffect(() => {
    headingRef.current?.focus()
  }, [])

  useEffect(() => {
    if (notice !== null) setLive(notice)
  }, [notice])

  useEffect(() => {
    if (wait <= 0) return
    const timer = window.setTimeout(() => {
      if (wait === 1) setLive('You can try again now.')
      setWait((n) => n - 1)
    }, 1000)
    return () => window.clearTimeout(timer)
  }, [wait])

  useEffect(() => {
    if (fieldErrors.id) idRef.current?.focus()
    else if (fieldErrors.password) passwordRef.current?.focus()
  }, [fieldErrors])

  if (status === 'authenticated' && account !== null) {
    return (
      <main>
        <h1 ref={headingRef} tabIndex={-1}>
          Sign in
        </h1>
        <p>Signed in as {account.name}.</p>
        <p>
          <Link to={routeFor(account)}>Continue</Link>
        </p>
        <SignOutButton />
      </main>
    )
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (busy || wait > 0) return
    setBusy(true)
    setFieldErrors({})
    setFormError(null)
    setLive('')
    try {
      const next = await signIn(id.trim(), password)
      const dest = routeFor(next)
      const target = dest === ROUTES.home ? (safeNext(params.get('next')) ?? dest) : dest
      navigate(target, { replace: true })
    } catch (error) {
      setPassword('')
      if (!(error instanceof ApiError)) {
        setFormError('Something went wrong. Try again.')
        return
      }
      const shown = presentError(error)
      if (shown.action === 'field') {
        const keys = Object.keys(error.errors)
        if (error.code === 'VALIDATION_FAILED') {
          // Keys that are not an input here (or none at all) get a form-level message.
          const unknown = keys.filter((k) => k !== 'id' && k !== 'password')
          setFieldErrors(error.errors)
          if (keys.length === 0 || unknown.length > 0) {
            setFormError(unknown.map((k) => error.errors[k]).join(' ') || shown.message)
          }
        } else {
          setFieldErrors(keys.length > 0 ? error.errors : { password: shown.message })
        }
      } else if (shown.action === 'rate-limited') {
        const seconds = error.retryAfter ?? DEFAULT_RETRY_SECONDS
        setWait(seconds)
        setLive(`Too many attempts. You can try again in ${seconds} seconds.`)
      } else {
        setFormError(shown.message)
      }
    } finally {
      setBusy(false)
    }
  }

  const disabled = busy || wait > 0
  return (
    <main>
      <p className="login-brand">
        <BrandMark />
        TechFiesta Admin Portal
      </p>
      <h1 ref={headingRef} tabIndex={-1}>
        Sign in
      </h1>
      <p>For festival staff. Participants sign in on the festival website.</p>
      <div role="status">{live}</div>
      <form onSubmit={onSubmit} noValidate>
        <div className="field">
          <label htmlFor="login-id">ID</label>
          <input
            id="login-id"
            ref={idRef}
            name="id"
            autoComplete="username"
            value={id}
            onChange={(e) => setId(e.target.value)}
            aria-invalid={fieldErrors.id ? true : undefined}
            aria-describedby={fieldErrors.id ? 'login-id-error' : undefined}
          />
          {fieldErrors.id && (
            <p id="login-id-error" className="field-error">
              {fieldErrors.id}
            </p>
          )}
        </div>
        <div className="field">
          <label htmlFor="login-password">Password</label>
          <input
            id="login-password"
            ref={passwordRef}
            name="password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            aria-invalid={fieldErrors.password ? true : undefined}
            aria-describedby={fieldErrors.password ? 'login-password-error' : undefined}
          />
          {fieldErrors.password && (
            <p id="login-password-error" className="field-error">
              {fieldErrors.password}
            </p>
          )}
        </div>
        {formError !== null && (
          <p role="alert" className="form-error">
            {formError}
          </p>
        )}
        {wait > 0 && <p aria-hidden="true">Wait {wait}s</p>}
        <button type="submit" disabled={disabled}>
          Sign in
        </button>
      </form>
    </main>
  )
}
