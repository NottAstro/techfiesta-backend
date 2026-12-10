import { useEffect, useRef } from 'react'
import type { ReactNode } from 'react'

/** The page's <h1>. It takes focus when the page mounts, which is how focus moves on a route change. */
export function PageHeading({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    ref.current?.focus()
  }, [])
  return (
    <h1 ref={ref} tabIndex={-1}>
      {children}
    </h1>
  )
}
