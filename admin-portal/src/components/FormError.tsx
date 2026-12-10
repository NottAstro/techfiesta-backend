export function FormError({ message }: { message: string | null }) {
  if (message === null) return null
  return (
    <p role="alert" className="form-error">
      {message}
    </p>
  )
}
