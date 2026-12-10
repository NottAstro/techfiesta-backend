import { useCallback, useEffect, useState } from 'react'
import { loadMessage } from '../events/eventShared'

export type CardState<T> = { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; data: T }

/** One dashboard card's own load: its own loading, error and retry, so one failing card never affects another. */
export function useCard<T>(load: () => Promise<T>): { state: CardState<T>; retry: () => void } {
  const [state, setState] = useState<CardState<T>>({ kind: 'loading' })
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let cancelled = false
    setState({ kind: 'loading' })
    load().then(
      (data) => {
        if (!cancelled) setState({ kind: 'ready', data })
      },
      (error: unknown) => {
        if (!cancelled) setState({ kind: 'error', message: loadMessage(error).message })
      },
    )
    return () => {
      cancelled = true
    }
    // `load` is a module-level function per card: only a retry re-runs it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [attempt])
  const retry = useCallback(() => setAttempt((n) => n + 1), [])
  return { state, retry }
}
