import { Link } from 'react-router'
import { ContentPageShell } from './contentShared'

// Slice 4.2a plan section 13: the Content landing page. Admin only (MANAGE_CONTENT).

const SECTIONS = [
  { to: '/content/sponsors', label: 'Sponsors', text: 'Sponsor names, tiers, websites and logos.' },
  { to: '/content/sponsor-tiers', label: 'Sponsor tiers', text: 'The tiers sponsors are grouped under.' },
  { to: '/content/speakers', label: 'Speakers and judges', text: 'Names, biographies, photos and the event they belong to.' },
  { to: '/content/faq', label: 'FAQ', text: 'Questions, answers and keywords.' },
] as const

export function Content() {
  return (
    <ContentPageShell title="Content">
      <p>Public website content. Nothing shows on the public site until it is marked active or published.</p>
      <ul className="link-cards">
        {SECTIONS.map((s) => (
          <li key={s.to}>
            <Link to={s.to} className="tap-link">
              {s.label}
            </Link>
            <span>{s.text}</span>
          </li>
        ))}
      </ul>
    </ContentPageShell>
  )
}
