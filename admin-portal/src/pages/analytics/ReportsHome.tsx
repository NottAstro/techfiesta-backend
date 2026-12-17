import { Link } from 'react-router'
import { ReportShell } from './shared'

const SECTIONS = [
  { to: '/reports/funnel', label: 'Registration funnel', text: 'Registered, paid, confirmed and checked in, per event, with the drop-off between each pair.' },
  { to: '/reports/circulation', label: 'Coin circulation', text: 'Coins issued and removed by every route, the balance check, and purchased against earned.' },
  { to: '/reports/issued-coins', label: 'Coins issued', text: 'Every ledger entry that issued coins, by route and date.' },
  { to: '/reports/redemptions', label: 'Redemptions', text: 'Every confirmed redemption, by stall, item and date.' },
  { to: '/reports/holds', label: 'Active holds', text: 'Every coin hold still open, with its type, participant, amount and age.' },
  { to: '/reports/staff', label: 'Staff activity', text: 'What each staff member did, by type of action, over a period.' },
  { to: '/reports/coin-managers', label: 'Coin Managers', text: 'Manual credits and debits, approvals requested, granted and refused.' },
  { to: '/reports/oversight', label: 'Proctor oversight', text: 'Attempts started, approved and flagged by each Proctor and reviewer, and who is far from their peers.' },
  { to: '/reports/indicators', label: 'Fraud indicators', text: 'Patterns for an Admin to review. Nothing is blocked or reversed automatically.' },
] as const

export function ReportsHome() {
  return (
    <ReportShell title="Reports">
      <p>The festival at a glance is on the Home page. These reports go deeper. Each one shows when it was computed.</p>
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
    </ReportShell>
  )
}
