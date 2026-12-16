import { useCallback, useEffect, useRef, useState } from 'react'

/** A toast that is cleared first and set shortly after (so a screen reader announces a repeat). The timer is
 *  cancelled on unmount, and a `notify` that arrives after unmount (a late request) schedules nothing. */
export function useDelayedToast(): [string, (text: string) => void] {
  const [toast, setToast] = useState('')
  const timer = useRef<number | undefined>(undefined)
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      window.clearTimeout(timer.current)
    }
  }, [])
  const notify = useCallback((text: string) => {
    if (!mounted.current) return
    setToast('')
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => setToast(text), 50)
  }, [])
  return [toast, notify]
}
