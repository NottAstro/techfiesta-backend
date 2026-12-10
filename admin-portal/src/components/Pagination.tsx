import { useRef } from 'react'

interface PaginationProps {
  page: number
  pageSize: number
  count: number
  onPage: (page: number) => void
  /** The next page is loading while this one stays mounted, so keyboard focus is not lost (WCAG 2.4.3). */
  busy?: boolean
}

export function Pagination({ page, pageSize, count, onPage, busy = false }: PaginationProps) {
  const last = Math.max(1, Math.ceil(count / pageSize))
  const statusRef = useRef<HTMLSpanElement>(null)

  /** Going to the last page disables Next, and going to page 1 disables Previous. A disabled control cannot
   *  keep focus (browsers drop it to <body>, WCAG 2.4.3), so focus moves to the "Page N of M" text. It is
   *  always present, always enabled and says where the user now is; the opposite button would instead make
   *  the next Enter press go back where they came from. */
  function go(target: number) {
    onPage(target)
    if (target <= 1 || target >= last) statusRef.current?.focus()
  }
  return (
    <nav aria-label="Pages" aria-busy={busy}>
      <button type="button" disabled={page <= 1} onClick={() => go(page - 1)}>
        Previous
      </button>{' '}
      <span role="status" tabIndex={-1} ref={statusRef}>
        Page {page} of {last}
      </span>{' '}
      <button type="button" disabled={page >= last} onClick={() => go(page + 1)}>
        Next
      </button>
    </nav>
  )
}
