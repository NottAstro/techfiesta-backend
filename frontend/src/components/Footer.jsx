import { TLink, useApp } from "../lib/app.jsx";
import Logo from "./Logo.jsx";
import { FEST } from "../data/fest.js";

export default function Footer() {
  const { lenis } = useApp();
  return (
    <footer className="footer">
      <div className="footer__cols">
        <div>
          <p className="footer__brand"><Logo /><span>’{FEST.edition.slice(2)}</span></p>
          <p className="footer__line">{FEST.tagline}. {FEST.host}, {FEST.city}.</p>
          <a className="footer__mail" href={`mailto:${FEST.email}`}>{FEST.email}</a>
        </div>
        <div className="footer__links">
          <p>Explore</p>
          <TLink to="/events">Events</TLink><TLink to="/schedule">Schedule</TLink><TLink to="/register">Register</TLink><TLink to="/about">About</TLink><TLink to="/sponsors">Sponsors</TLink><TLink to="/contact">Contact</TLink>
        </div>
        <div className="footer__links">
          <p>Follow</p>
          {FEST.socials.map((s) => <a key={s.href} href={s.href} target="_blank" rel="noreferrer">{s.label} ↗</a>)}
        </div>
      </div>
      <div className="footer__bottom">
        <span>© {FEST.edition} {FEST.name}, formerly {FEST.formerly}. Background photos from Unsplash.</span>
        <button className="footer__top" onClick={() => lenis.scrollTo(0, { duration: 1.2 })}>Back to top ↑</button>
      </div>
    </footer>
  );
}
