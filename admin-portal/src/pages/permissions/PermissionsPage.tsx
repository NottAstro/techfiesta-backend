import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { lookupAccounts } from '../../api/accounts'
import type { LookupResult } from '../../api/accounts'
import { ApiError } from '../../api/errors'
import { presentError } from '../../api/messages'
import { ROLE_LABELS } from '../../auth/roleLabels'
import { Field } from '../../components/Field'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { ErrorState } from '../../components/states/States'
import { Grants } from './Grants'

// N-8: a grantor (Admin, SideQuest Manager, Event Coordinator) finds a staff account by name or email, then
// uses the same grants view as the Accounts page. The backend decides who may look up and grant (403 shown).

export const MIN_QUERY = 2
export const MAX_QUERY = 100
export const LOOKUP_DEBOUNCE_MS = 300
export const TRUNCATED_NOTICE = 'More than 20 matches — refine your search.'

type Lookup =
  | { kind: 'idle' }
  | { kind: 'loading' }
  | { kind: 'error'; query: string; message: string; noAccess: boolean }
  | { kind: 'ready'; query: string; results: LookupResult[]; truncated: boolean }

export function PermissionsPage() {
  return <NavGate path="/permissions">{(role) => <Finder actor={role} />}</NavGate>
}

function Finder({ actor }: { actor: Parameters<typeof Grants>[0]['actor'] }) {
  const [q, setQ] = useState('')
  const [applied, setApplied] = useState('') // the trimmed query whose request is current
  const [nonce, setNonce] = useState(0) // bumped to re-run the request for the same query (Search, Retry)
  const [lookup, setLookup] = useState<Lookup>({ kind: 'idle' })
  const [picked, setPicked] = useState<LookupResult | null>(null)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const closedRef = useRef(false)
  const trimmed = q.trim()
  const tooShort = trimmed.length < MIN_QUERY
  const valid = !tooShort && trimmed.length <= MAX_QUERY
  const [hint, setHint] = useState<string | undefined>()

  // Debounced: a request goes out only for a settled query of 2 to 100 characters.
  useEffect(() => {
    if (!valid) {
      setLookup({ kind: 'idle' })
      setApplied('')
      return
    }
    const timer = window.setTimeout(() => setApplied(trimmed), LOOKUP_DEBOUNCE_MS)
    return () => window.clearTimeout(timer)
  }, [trimmed, valid])

  // Each run cancels the last, so only the latest response is applied.
  useEffect(() => {
    if (applied === '') return
    let cancelled = false
    setLookup({ kind: 'loading' })
    lookupAccounts(applied)
      .then((r) => {
        if (!cancelled) setLookup({ kind: 'ready', query: applied, results: r.results, truncated: r.truncated })
      })
      .catch((error: unknown) => {
        if (cancelled) return
        if (!(error instanceof ApiError)) return setLookup({ kind: 'error', query: applied, message: 'Something went wrong. Try again.', noAccess: false })
        if (error.code === 'VALIDATION_FAILED') return setLookup({ kind: 'error', query: applied, message: error.errors.q ?? error.message, noAccess: false })
        const shown = presentError(error)
        const noAccess = shown.action === 'no-access'
        setLookup({ kind: 'error', query: applied, message: noAccess ? error.message : shown.message, noAccess })
      })
    return () => {
      cancelled = true
    }
  }, [applied, nonce])

  // Focus: the picked account's heading on pick; the search box when the grants view is closed.
  useEffect(() => {
    if (picked !== null) headingRef.current?.focus()
    else if (closedRef.current) {
      closedRef.current = false
      document.getElementById('lookup-q')?.focus()
    }
  }, [picked])

  function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (tooShort) setHint(`Enter at least ${MIN_QUERY} characters.`)
    else if (trimmed.length > MAX_QUERY) setHint(`Enter at most ${MAX_QUERY} characters.`)
    else {
      setHint(undefined)
      setApplied(trimmed)
      setNonce((n) => n + 1)
    }
  }

  const localError = q !== '' && trimmed.length > MAX_QUERY ? `Enter at most ${MAX_QUERY} characters.` : hint

  if (picked !== null) {
    return (
      <>
        <PageHeading>Permissions</PageHeading>
        <h2 ref={headingRef} tabIndex={-1}>
          {picked.name} ({ROLE_LABELS[picked.role]})
        </h2>
        <Grants
          actor={actor}
          target={picked}
          headingRef={headingRef}
          onClose={() => {
            closedRef.current = true
            setPicked(null)
          }}
        />
      </>
    )
  }

  // Results and errors belong to the query that produced them; while the typed query differs (debounce pending
  // or request in flight) a loading state replaces them rather than stale results.
  const current = valid && (lookup.kind === 'ready' || lookup.kind === 'error') && lookup.query === trimmed ? lookup : null
  const searching = valid && current === null
  const ready = current?.kind === 'ready' ? current : null
  let status = ''
  if (searching) status = 'Searching…'
  else if (ready !== null) {
    if (ready.truncated) status = TRUNCATED_NOTICE
    else status = ready.results.length === 0 ? 'No accounts found' : `${ready.results.length} ${ready.results.length === 1 ? 'account' : 'accounts'} found`
  }

  return (
    <>
      <PageHeading>Permissions</PageHeading>
      <p>Find a staff account by name or email to manage its permissions.</p>
      <form role="search" onSubmit={onSubmit} noValidate>
        <Field
          id="lookup-q"
          label="Search staff by name or email"
          type="search"
          value={q}
          onChange={(v) => {
            setQ(v)
            setHint(undefined)
          }}
          autoComplete="off"
          hint={`At least ${MIN_QUERY} characters.`}
          error={localError}
        />
        <button type="submit">Search</button>
      </form>
      <p aria-live="polite">{status}</p>
      {current?.kind === 'error' && (
        <ErrorState
          message={current.message}
          onRetry={current.noAccess ? undefined : () => setNonce((n) => n + 1)}
        />
      )}
      {ready !== null && ready.results.length > 0 && (
        <ul aria-label="Search results">
          {ready.results.map((r) => (
            <li key={r.id}>
              {r.name} ({ROLE_LABELS[r.role]}), {r.email}{' '}
              <button type="button" className="button-secondary" aria-label={`Manage permissions: ${r.name}`} onClick={() => setPicked(r)}>
                Manage permissions
              </button>
            </li>
          ))}
        </ul>
      )}
    </>
  )
}
