import { Link } from 'react-router'
import { HostelRequests } from './HostelRequests'
import { AccommodationNav, AccommodationShell } from './shared'
import { WardenExport } from './WardenExport'
import { NavGate } from '../../components/NavGate'

// The Accommodation section: one navigation item, a landing page, and sub-pages (integration with PR #4).

const SECTIONS = [
  { to: '/accommodation/requests', label: 'Hostel requests', text: 'Free hostel requests sent from the festival site: approve, waitlist or decline each one.' },
  { to: '/accommodation/applications', label: 'Booking applications', text: 'Accommodation applications: search, review, confirm or reject, and see capacity.' },
  { to: '/accommodation/cash', label: 'Cash records', text: 'Record the cash that external participants pay the hostel warden, and any cash paid back, on the warden\u2019s behalf.' },
  { to: '/accommodation/settings', label: 'Settings', text: 'The participant intake, the covered nights, who may apply and the welfare information rules.' },
  { to: '/accommodation/gender-options', label: 'Gender options', text: 'The options offered on the booking form, and the number of people each one can take.' },
  { to: '/accommodation/welfare', label: 'Emergency lookup', text: 'Look up one person\u2019s welfare information, download the offline emergency sheet, and record a disclosure.' },
] as const

export function AccommodationHome() {
  return (
    <AccommodationShell title="Accommodation">
      <ul className="plain-list">
        {SECTIONS.map((s) => (
          <li key={s.to}>
            <h2>
              <Link to={s.to}>{s.label}</Link>
            </h2>
            <p>{s.text}</p>
          </li>
        ))}
      </ul>
      {/* Slice 4.13b (integration): the warden export lists CONFIRMED booking applications, so it sits on the section landing page. */}
      <WardenExport />
    </AccommodationShell>
  )
}

/** PR #4's page, unchanged, under /accommodation/requests with the section's sub-navigation above it. */
export function HostelRequestsSection() {
  return (
    <NavGate path="/accommodation">
      {() => (
        <>
          <AccommodationNav />
          <HostelRequests />
        </>
      )}
    </NavGate>
  )
}
