import { useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import { TLink } from "../lib/app.jsx";
import { useCatalog, regLabel } from "../lib/live.js";
import { EVENTS, CATEGORIES, fmtSlot, whenText } from "../data/events.js";
import { useMyList, toggleSaved, clearSaved, clashes } from "../lib/mylist.js";
import Art from "../components/Art.jsx";
import { pad2 } from "../components/misc.jsx";


/* Every event on one plain page: search, pick a kind, a day or a club, save the ones you like (clashes are flagged),
   then Explore (opens the event's own page in a new tab) or Register. */
export default function Events() {
  const { version } = useCatalog();
  const CLUBS = useMemo(() => [...new Set(EVENTS.map((e) => e.by))].sort(), [version]);   // eslint-disable-line react-hooks/exhaustive-deps
  const [params, setParams] = useSearchParams();
  const cat = params.get("kind") || "All";
  const day = +(params.get("day") || 0);
  const club = params.get("club") || "";
  const q = (params.get("q") || "").trim().toLowerCase();
  const saved = useMyList();
  const set = (k, v) => { const p = new URLSearchParams(params); v ? p.set(k, v) : p.delete(k); setParams(p, { replace: true }); };
  const list = useMemo(() => EVENTS.filter((e) =>
    (cat === "All" || e.category === cat) && (!day || e.slots.some((s) => s.day === day)) && (!club || e.by === club) &&
    (!q || `${e.title} ${e.short || ""} ${e.pdx} ${e.by} ${e.koan}`.toLowerCase().includes(q))), [cat, day, club, q, version]); // eslint-disable-line react-hooks/exhaustive-deps
  const count = (c) => EVENTS.filter((e) => c === "All" || e.category === c).length;
  const filtered = cat !== "All" || day || club || q;
  const clash = useMemo(() => clashes(saved), [saved]);
  const mine = useMemo(() => saved.map((s) => EVENTS.find((e) => e.slug === s)).filter(Boolean).sort((a, b) => (a.slots[0]?.day ?? 9) - (b.slots[0]?.day ?? 9) || (a.slots[0]?.start || "").localeCompare(b.slots[0]?.start || "")), [saved, version]);  // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="page ev-page">
      <header className="ev-head">
        <div>
          <h1>Events</h1>
          <p>Open an event for the details, or register straight away.</p>
        </div>
        <div className="ev-head__stats">
          <div><b>{EVENTS.length}</b><span>events</span></div>
          <div><b>3</b><span>days</span></div>
          <div><b>{new Set(EVENTS.map((e) => e.by).filter((b) => b !== "TechFiesta")).size}</b><span>clubs</span></div>
        </div>
      </header>

      <div className="ev-filters" role="toolbar" aria-label="Filter events">
        <div className="ev-find">
          <input type="search" value={params.get("q") || ""} onChange={(e) => set("q", e.target.value)} placeholder="Search events" aria-label="Search events" />
          <select value={club} onChange={(e) => set("club", e.target.value)} aria-label="Club">
            <option value="">All clubs</option>
            {CLUBS.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </div>
        <div className="ev-pills" role="radiogroup" aria-label="Kind">
          {["All", ...CATEGORIES].map((c) => (
            <button key={c} role="radio" aria-checked={cat === c} className={`ev-pill ${cat === c ? "is-on" : ""}`} onClick={() => set("kind", c === "All" ? "" : c)}>
              {c}<span>{count(c)}</span>
            </button>
          ))}
        </div>
        <div className="ev-pills" role="radiogroup" aria-label="Day">
          {[0, 1, 2, 3].map((d) => (
            <button key={d} role="radio" aria-checked={day === d} className={`ev-pill ${day === d ? "is-on" : ""}`} onClick={() => set("day", d ? String(d) : "")}>{d ? `Day ${pad2(d)}` : "All days"}</button>
          ))}
        </div>
      </div>

      {mine.length > 0 && (
        <section className="ev-mine" aria-label="My schedule">
          <div className="ev-mine__head">
            <h2>My schedule <span>{mine.length}</span></h2>
            <button className="link" onClick={clearSaved}>Clear</button>
          </div>
          <ul>
            {mine.map((e) => (
              <li key={e.slug} className={clash.has(e.slug) ? "is-clash" : ""}>
                <b>{e.short || e.title}</b>
                <span>{whenText(e)}</span>
                {clash.has(e.slug) && <em>Clashes with another saved event</em>}
                <button aria-label={`Remove ${e.title}`} onClick={() => toggleSaved(e.slug)}>×</button>
              </li>
            ))}
          </ul>
          <TLink to={`/register?event=${saved.join(",")}`} className="btn btn--solid btn--sm">Register for {mine.length === 1 ? "this event" : `these ${mine.length}`}</TLink>
        </section>
      )}

      {list.length ? (
        <ul className="ev-grid">
          {list.map((e) => (
            <li key={e.slug} className="ev-card">
              <button className={`ev-card__save ${saved.includes(e.slug) ? "is-on" : ""}`} aria-pressed={saved.includes(e.slug)} aria-label={saved.includes(e.slug) ? `Remove ${e.title} from my schedule` : `Save ${e.title} to my schedule`} onClick={() => toggleSaved(e.slug)}>
                <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M12 3.5l2.6 5.4 5.9.8-4.3 4.1 1 5.9L12 16.9 6.8 19.7l1-5.9L3.5 9.7l5.9-.8z" /></svg>
              </button>
              <a className="ev-card__main" href={`/events/${e.slug}`} target="_blank" rel="noopener" aria-label={`${e.title}, opens in a new tab`}>
                <div className="ev-card__art"><Art k={e.art} /><p className="ev-card__fig">Fig. {e.no} · {e.pdx}</p></div>
                <div className="ev-card__body">
                  <p className="ev-card__kind">{e.category} · {e.by}</p>
                  <h2>{e.short || e.title}</h2>
                  <p className="ev-card__when">{e.slots.length ? e.slots.map((s) => `Day ${pad2(s.day)} · ${fmtSlot(s)}`).join("  ·  ") : whenText(e)}</p>
                </div>
              </a>
              <div className="ev-card__actions">
                <a className="btn btn--ghost btn--sm" href={`/events/${e.slug}`} target="_blank" rel="noopener">Explore <i>↗</i></a>
                {regLabel(e) ? <span className="btn btn--ghost btn--sm btn--off" role="status">{regLabel(e)}</span> : <TLink to={`/register?event=${e.slug}`} className="btn btn--solid btn--sm">Register</TLink>}
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <div className="ev-empty">
          <p>No events match that.</p>
          <button className="link" onClick={() => setParams({}, { replace: true })}>Show all events</button>
        </div>
      )}
      {filtered && list.length > 0 && <p className="ev-note">Showing {list.length} of {EVENTS.length} events.</p>}
      <p className="ev-note">Dates are announced soon. Timings are carried over from the last edition and may change.</p>
    </div>
  );
}
