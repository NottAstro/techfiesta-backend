import { useEffect, useRef, useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router'
import { navItemsFor } from '../auth/capabilities'
import { useAuth } from '../auth/AuthProvider'
import { ROLE_LABELS } from '../auth/roleLabels'
import { SignOutButton } from './SignOutButton'
import styles from './AppShell.module.css'

/** Mobile first: the nav is a drawer below 1024px (opened by the Menu button) and a sidebar from 1024px. */
export function AppShell() {
  const { account } = useAuth()
  const location = useLocation()
  const [open, setOpen] = useState(false)
  const menuRef = useRef<HTMLButtonElement>(null)

  // A route change closes the drawer.
  useEffect(() => {
    setOpen(false)
  }, [location.pathname])

  // Escape closes the open drawer and returns focus to the Menu button.
  useEffect(() => {
    if (!open) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return
      // Escape inside an open dialog belongs to that dialog.
      if (event.target instanceof Element && event.target.closest('dialog[open]') !== null) return
      setOpen(false)
      menuRef.current?.focus()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open])

  if (account === null) return null
  const items = navItemsFor(account.role)
  return (
    <div className={styles.shell}>
      <a href="#main" className={styles.skip}>
        Skip to main content
      </a>
      <header className={styles.header}>
        <button
          type="button"
          ref={menuRef}
          className={styles.menu}
          aria-expanded={open}
          aria-controls="primary-nav"
          onClick={() => setOpen((v) => !v)}
        >
          Menu
        </button>
        <span className={styles.product}>TechFiesta Admin Portal</span>
        <span className={styles.who}>
          {account.name} ({ROLE_LABELS[account.role]})
        </span>
        <SignOutButton />
        {import.meta.env.DEV && (
          <p className={styles.demo}>
            Demonstration environment: every name and record here is sample data.
          </p>
        )}
      </header>
      <nav id="primary-nav" aria-label="Main" className={`${styles.nav} ${open ? styles.navOpen : ''}`}>
        <ul>
          {items.map((item) => (
            <li key={item.to}>
              <NavLink to={item.to} end onClick={() => setOpen(false)}>
                {item.label}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
      <main id="main" tabIndex={-1} className={styles.main}>
        {/* Keyed by path so every route change remounts the page and its heading takes focus (also between two
            routes that share one component). */}
        <Outlet key={location.pathname} />
      </main>
    </div>
  )
}
