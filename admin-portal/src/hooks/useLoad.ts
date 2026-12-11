import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError } from '../api/errors'
import { presentError } from '../api/messages'

export type Loaded<T> =
  | { kind: 'loading' }
  | { kind: 'error'; message: string; noAccess: boolean; error: ApiError | null }
  | { kind: 'ready'; data: T }

/** Load one GET on mount and whenever `deps` change. `reload()` refetches quietly (the data on screen stays).
 *  A late answer for a superseded request is dropped. */
export function useLoad<T>(fetcher: () => Promise<T>, deps: readonly unknown[]) {
  const [state, setState] = useState<Loaded<T>>({ kind: 'loading' })
  const [tick, setTick] = useState(0)
  const quiet = useRef(false)
  const latest = useRef(fetcher)
  latest.current = fetcher

  useEffect(() => {
    let cancelled = false
    if (!quiet.current) setState({ kind: 'loading' })
    quiet.current = false
    latest.current().then(
      (data) => {
        if (!cancelled) setState({ kind: 'ready', data })
      },
      (error: unknown) => {
        if (cancelled) return
        if (!(error instanceof ApiError)) return setState({ kind: 'error', message: 'Something went wrong. Try again.', noAccess: false, error: null })
        const shown = presentError(error)
        const noAccess = shown.action === 'no-access'
        setState({ kind: 'error', message: noAccess ? error.message : shown.message, noAccess, error })
      },
    )
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick])

  const reload = useCallback((options: { quiet?: boolean } = {}) => {
    quiet.current = options.quiet ?? true
    setTick((n) => n + 1)
  }, [])
  return { state, reload }
}
