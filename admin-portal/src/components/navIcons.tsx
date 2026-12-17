/** Line icons for the sidebar (24px grid, 1.6 stroke, drawn inline so the CSS stays free of url()). */
const PATHS: Record<string, string> = {
  '/': 'M3 11.5 12 4l9 7.5M5.5 9.5V20h5v-5.5h3V20h5V9.5',
  '/my-activity': 'M3 12h4l3-7 4 14 3-7h4',
  '/events': 'M4 6.5h16V20H4zM4 10.5h16M8.5 3.5v5M15.5 3.5v5',
  '/checkin': 'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h2v2h-2zM18 14h2v2M14 18v2h2M18 18h2v2',
  '/sidequest': 'M3 7h18v10H3zM6.5 10.5h1M10 10.5h1M13.5 10.5h1M17 10.5h1M7 14h10',
  '/content': 'M5 4h10l4 4v12H5zM14.5 4v4.5H19M8.5 12.5h7M8.5 16h7',
  '/announcements': 'M4 10v4h3l6 4V6L7 10zM16.5 9a4 4 0 0 1 0 6M18.8 6.5a7.5 7.5 0 0 1 0 11',
  '/accounts': 'M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM2.5 20c.6-3.4 3.2-5.5 6.5-5.5s5.9 2.1 6.5 5.5M16 4.5a3.2 3.2 0 0 1 0 6.2M18.5 14.8c1.6.8 2.7 2.6 3 5.2',
  '/approvals': 'M12 3 4.5 6v5.5c0 4.6 3.1 8.1 7.5 9.5 4.4-1.4 7.5-4.9 7.5-9.5V6zM8.7 12.2l2.4 2.4 4.4-4.6',
  '/accommodation': 'M3 20V9.5L12 4l9 5.5V20M3 20h18M7 20v-5.5h10V20M7 14.5V12h4v2.5',
  '/coins': 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM14.8 9.2c-.5-1-1.6-1.6-2.8-1.6-1.6 0-2.8.9-2.8 2.2 0 3 5.8 1.5 5.8 4.4 0 1.3-1.3 2.2-3 2.2-1.3 0-2.5-.6-3-1.7M12 6v1.6M12 16.4V18',
  '/coins/requests': 'M4 7h12M12.5 3.5 16 7l-3.5 3.5M20 17H8M11.5 13.5 8 17l3.5 3.5',
  '/coins/expiry': 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2',
  '/predictions': 'M4 20h16M6.5 20v-6M12 20V8M17.5 20v-9M5 9.5l5-3.5 3 2.5 5.5-4.5M15.5 4h3v3',
  '/inventory': 'M4 8.5 12 4l8 4.5v9L12 22l-8-4.5zM4 8.5l8 4.5 8-4.5M12 13v9',
  '/vendors': 'M4 9.5 5.5 4h13L20 9.5M4 9.5h16M4 9.5c0 1.7 1.3 3 3 3s3-1.3 3-3m0 0c0 1.7 1.3 3 3 3s3-1.3 3-3m0 0c0 1.7 1.3 3 3 3M5.5 12.3V20h13v-7.7M10 20v-4.5h4V20',
  '/settlement': 'M5 4h14v16H5zM8.5 9h7M8.5 12.5h7M8.5 16h4',
  '/reconciliation': 'M4 7h12M12.5 3.5 16 7l-3.5 3.5M20 17H8M11.5 13.5 8 17l3.5 3.5',
  '/closeout': 'M7.5 10.5V7.5a4.5 4.5 0 0 1 9 0v3M5 10.5h14V21H5zM9.5 15.5l2 2 3.5-4',
  '/exports': 'M12 4v11M8 11l4 4 4-4M5 19h14',
  '/data-retention': 'M5 7h14M9 7V4.5h6V7M7 7l1 13h8l1-13M10 11v5M14 11v5',
  '/permissions': 'M7.5 10.5V7.5a4.5 4.5 0 0 1 9 0v3M5 10.5h14V21H5zM12 14.5v3',
  '/reports': 'M4 20h16M6.5 20v-7M11 20V6M15.5 20v-10M20 20v-5',
  '/audit': 'M7 3.5h10a1.5 1.5 0 0 1 1.5 1.5v15.5L15.5 18.5 12 20.5l-3.5-2-3 2V5A1.5 1.5 0 0 1 7 3.5zM9 8.5h6M9 12h6',
  '/settings': 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 13.5l1.6 1.2-2 3.4-1.9-.7a7.4 7.4 0 0 1-2.1 1.2L14.6 21h-4l-.4-2a7.4 7.4 0 0 1-2.1-1.2l-1.9.7-2-3.4 1.6-1.2a7.5 7.5 0 0 1 0-2.6L4.2 9.3l2-3.4 1.9.7a7.4 7.4 0 0 1 2.1-1.2L10.6 3h4l.4 2a7.4 7.4 0 0 1 2.1 1.2l1.9-.7 2 3.4-1.6 1.2a7.5 7.5 0 0 1 0 2.6z',
}
const FALLBACK = 'M5 5h14v14H5z'

export function NavIcon({ to }: { to: string }) {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false">
      <path d={PATHS[to] ?? FALLBACK} fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

/** The paradox stair, the same mark as the public site's favicon. */
export function BrandMark() {
  return (
    <svg viewBox="0 0 64 64" width="32" height="32" aria-hidden="true" focusable="false">
      <rect width="64" height="64" rx="14" fill="#1b1f4b" />
      <path d="M14 46h9v-7h9v-7h9v-7h9" fill="none" stroke="#eceefb" strokeWidth="4" strokeLinejoin="bevel" />
      <circle cx="50" cy="18" r="4" fill="#ffc93c" />
    </svg>
  )
}

/** Sidebar groups, by route. A route not listed here lands in "More", so a new screen is never lost. */
export const NAV_GROUPS: { title: string; routes: string[] }[] = [
  { title: 'Overview', routes: ['/', '/my-activity'] },
  { title: 'Festival', routes: ['/events', '/checkin', '/sidequest', '/content', '/announcements'] },
  { title: 'People', routes: ['/accounts', '/approvals', '/accommodation'] },
  { title: 'Coins', routes: ['/coins', '/coins/requests', '/coins/expiry', '/predictions', '/stall', '/inventory', '/vendors', '/settlement'] },
  { title: 'Reconciliation', routes: ['/reconciliation', '/closeout', '/exports', '/data-retention'] },
  { title: 'Admin', routes: ['/permissions', '/reports', '/audit', '/settings'] },
]
