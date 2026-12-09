/** A polite live region. Keep it mounted and change `message`; never put secrets in it (A-10). */
export function Toast({ message }: { message: string }) {
  return (
    <div role="status" aria-live="polite" className="toast">
      {message}
    </div>
  )
}
