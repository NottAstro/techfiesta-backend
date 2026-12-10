import { useEffect, useId, useRef } from 'react'
import type { KeyboardEvent, MouseEvent, ReactNode } from 'react'

interface DialogProps {
  open: boolean
  title: string
  onClose: () => void
  /** False while something must not be discarded by a stray click (Esc and explicit buttons still close). */
  dismissOnBackdrop?: boolean
  /** False while Esc must not close the dialog (a request is in flight, or a one-time secret is shown). The
   *  Escape keydown is then cancelled so no close request starts at all (see the close handler below). */
  dismissOnEscape?: boolean
  /** Called when an Escape keydown was swallowed, so the page can say why nothing happened. */
  onEscapeBlocked?: () => void
  children: ReactNode
}

/** Native <dialog>. Focus returns to the element that had it before opening. Esc and backdrop clicks close
 *  it. A backdrop click targets the dialog element itself, so it is told apart from a click on the dialog's
 *  own padding by its coordinates falling outside the dialog's box. Esc and real backdrop behaviour are
 *  manual checks in P3-E (jsdom does not model them). */
export function Dialog({ open, title, onClose, dismissOnBackdrop = true, dismissOnEscape = true, onEscapeBlocked, children }: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null)
  const returnTo = useRef<Element | null>(null)
  const titleId = useId()
  const openRef = useRef(open) // the latest `open` prop, read by the native close listener
  openRef.current = open

  useEffect(() => {
    const dialog = ref.current
    if (dialog === null) return
    if (open && !dialog.hasAttribute('open')) {
      returnTo.current = document.activeElement
      dialog.showModal()
    } else if (!open && dialog.hasAttribute('open')) {
      dialog.close()
    }
  }, [open])

  useEffect(() => {
    const dialog = ref.current
    if (dialog === null) return
    const restore = () => {
      // Chromium's close-watcher rules: a second Esc without a user activation fires a NON-cancelable `cancel`
      // and closes the dialog natively, even though preventDefault was called. If the page still wants it
      // open, open it again (modal) so its content, such as a one-time password, is not lost.
      if (openRef.current && dialog.isConnected && !dialog.hasAttribute('open')) {
        dialog.showModal()
        return
      }
      const opener = returnTo.current
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus()
      else document.querySelector<HTMLElement>('main h1')?.focus() // the opener is gone (its row changed)
      returnTo.current = null
    }
    dialog.addEventListener('close', restore)
    return () => dialog.removeEventListener('close', restore)
  }, [])

  function onClick(event: MouseEvent<HTMLDialogElement>) {
    const dialog = ref.current
    if (dialog === null || event.target !== dialog || !dismissOnBackdrop) return
    const box = dialog.getBoundingClientRect()
    const outside =
      event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom
    if (outside) onClose()
  }

  function onKeyDown(event: KeyboardEvent<HTMLDialogElement>) {
    if (event.key !== 'Escape' || dismissOnEscape) return
    event.preventDefault() // no close request is started, so the browser never reaches the non-cancelable path
    onEscapeBlocked?.()
  }

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      onCancel={(e) => {
        e.preventDefault()
        onClose()
      }}
      onClick={onClick}
      onKeyDown={onKeyDown}
    >
      {/* Children render only while open, so anything secret in them is gone from the DOM on close. */}
      {open && (
        <>
          <h2 id={titleId} tabIndex={-1}>{title}</h2>
          {children}
        </>
      )}
    </dialog>
  )
}
