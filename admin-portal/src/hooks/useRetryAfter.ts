import { useEffect, useState } from 'react'

export const DEFAULT_RETRY_SECONDS = 60

/** A 429 countdown. `message` is announced once at the start and once at the end (a polite live region);
 *  `wait` drives the visible countdown and the disabled submit. */
export function useRetryAfter() {
  const [wait, setWait] = useState(0)
  const [message, setMessage] = useState('')

  useEffect(() => {
    if (wait <= 0) return
    const timer = window.setTimeout(() => {
      if (wait === 1) setMessage('You can try again now.')
      setWait((n) => n - 1)
    }, 1000)
    return () => window.clearTimeout(timer)
  }, [wait])

  return {
    wait,
    message,
    start(seconds: number | undefined) {
      const n = seconds ?? DEFAULT_RETRY_SECONDS
      setWait(n)
      setMessage(`Too many attempts. You can try again in ${n} seconds.`)
    },
    clear() {
      setMessage('')
    },
  }
}
