/** Announces the 429 wait through one live region, with a hidden-from-AT visible countdown. */
export function RetryAfter({ message, wait }: { message: string; wait: number }) {
  return (
    <>
      <div role="status">{message}</div>
      {wait > 0 && <p aria-hidden="true">Wait {wait}s</p>}
    </>
  )
}
