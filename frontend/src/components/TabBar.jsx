import { useLocation } from "react-router-dom";
import { TLink } from "../lib/app.jsx";
import { useAuth } from "../lib/auth.js";

/* App-style bottom bar on phones. */
const TABS = [
  ["/", "Home", "M4 11 12 4l8 7v9h-5v-6H9v6H4z"],
  ["/events", "Events", "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z"],
  ["/schedule", "Schedule", "M5 6h14v14H5zM5 10h14M9 3v5M15 3v5"],
  ["/accommodation", "Hostel", "M3 20V9l9-5 9 5v11M3 20h18M8 20v-6h8v6M8 11h.01M16 11h.01"],
  ["/register", "Register", "M12 4 21 20H3z"],
  ["/profile", "Account", "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4.5 20a7.5 7.5 0 0 1 15 0"]
];

export default function TabBar() {
  const { pathname } = useLocation();
  const user = useAuth();
  return (
    <nav className="tabbar" aria-label="Quick navigation" data-ui>
      {TABS.map(([to0, label0, d]) => {
        const guest = to0 === "/profile" && !user, to = guest ? "/login" : to0, label = guest ? "Log in" : label0;
        const on = guest ? pathname === "/login" || pathname === "/signup" : to === "/" ? pathname === "/" : pathname.startsWith(to);
        return (
          <TLink key={to} to={to} className={on ? "is-on" : ""} aria-current={on ? "page" : undefined}>
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d={d} fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" strokeLinecap="round" /></svg>
            <span className="mono">{label}</span>
          </TLink>
        );
      })}
    </nav>
  );
}
