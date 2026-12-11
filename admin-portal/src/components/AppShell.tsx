import { useEffect, useRef, useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router'
import { navItemsFor } from '../auth/capabilities'
import { useAuth } from '../auth/AuthProvider'
import { ROLE_LABELS } from '../auth/roleLabels'
import { SignOutButton } from './SignOutButton'
import styles from './AppShell.module.css'
import { BrandMark, NAV_GROUPS, NavIcon } from './navIcons'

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
  const path = location.pathname
  // A section stays lit on its sub-pages (/events/12 lights Events), unless a longer nav route matches better.
  const owner = items
    .filter((i) => (i.to === '/' ? path === '/' : path === i.to || path.startsWith(`${i.to}/`)))
    .sort((a, b) => b.to.length - a.to.length)[0]
  const grouped = NAV_GROUPS.map((g) => ({ title: g.title, items: items.filter((i) => g.routes.includes(i.to)) }))
  const rest = items.filter((i) => !NAV_GROUPS.some((g) => g.routes.includes(i.to)))
  if (rest.length > 0) grouped.push({ title: 'More', items: rest })
  const initials = account.name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase())
    .join('')
  return (
    <div className={`${styles.shell} ${open ? styles.isOpen : ''}`}>
      <a href="#main" className={styles.skip}>
        Skip to main content
      </a>
      {open && <div className={styles.scrim} aria-hidden="true" onClick={() => setOpen(false)} />}
      <header className={styles.header}>
        <button
          type="button"
          ref={menuRef}
          className={styles.menu}
          aria-expanded={open}
          aria-controls="primary-nav"
          onClick={() => setOpen((v) => !v)}
        >
          <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false">
            <path d="M4 7h16M4 12h16M4 17h16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
          </svg>
          Menu
        </button>
        <span className={styles.product}>
          <BrandMark />
          <span>TechFiesta</span>
        </span>
        <span className={styles.crumb} aria-hidden="true">
          {grouped.find((g) => g.items.some((i) => i.to === owner?.to))?.title ?? 'Portal'}
          {owner && <b>{owner.label}</b>}
        </span>
        <span className={styles.who}>
          <span className={styles.avatar} aria-hidden="true">
            {initials}
          </span>
          <span className={styles.whoText}>
            {account.name} ({ROLE_LABELS[account.role]})
          </span>
        </span>
        <span className={styles.signout}>
          <SignOutButton />
        </span>
        {import.meta.env.DEV && (
          <p className={styles.demo}>
            Demonstration environment: every name and record here is sample data.
          </p>
        )}
      </header>
      <nav id="primary-nav" aria-label="Main" className={`${styles.nav} ${open ? styles.navOpen : ''}`}>
        <div className={styles.brand}>
          <BrandMark />
          <span>
            <b>TechFiesta</b>
            <small>Admin Portal</small>
          </span>
        </div>
        {grouped
          .filter((g) => g.items.length > 0)
          .map((g) => (
            <div key={g.title} className={styles.group}>
              <p className={styles.groupTitle} aria-hidden="true">
                {g.title}
              </p>
              <ul>
                {g.items.map((item) => (
                  <li key={item.to}>
                    <NavLink to={item.to} end onClick={() => setOpen(false)} className={owner?.to === item.to ? styles.on : undefined}>
                      <NavIcon to={item.to} />
                      <span>{item.label}</span>
                    </NavLink>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        <div className={styles.navFoot}>
          <span className={styles.avatar} aria-hidden="true">
            {initials}
          </span>
          <span className={styles.footText}>
            <b>{account.name}</b>
            <small>{ROLE_LABELS[account.role]}</small>
          </span>
        </div>
      </nav>
      <main id="main" tabIndex={-1} className={styles.main}>
        {/* Keyed by path so every route change remounts the page and its heading takes focus (also between two
            routes that share one component). */}
        <div className={styles.page}>
          <Outlet key={location.pathname} />
        </div>
      </main>
    </div>
  )
}
