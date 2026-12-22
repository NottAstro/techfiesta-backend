import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { TLink } from "../lib/app.jsx";
import { EVENTS, bySlug, fmtSlot } from "../data/events.js";
import { FEST, dayLabel } from "../data/fest.js";
import LiveArt from "../components/LiveArt.jsx";
import { pad2 } from "../components/misc.jsx";
import NotFound from "./NotFound.jsx";
import { useCatalog, regLabel } from "../lib/live.js";

function icsFor(e) {
  if (!FEST.start || !e.slots.length) return null;
  const base = new Date(FEST.start);
  const stamp = (d) => d.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");
  const lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//TechFiesta//EN"];
  e.slots.forEach((s, k) => {
    const day = new Date(base); day.setDate(base.getDate() + s.day - 1);
    const [h, m] = s.start.split(":").map(Number); const st = new Date(day); st.setHours(h, m, 0, 0);
    const en = new Date(st); if (s.end) { const [eh, em] = s.end.split(":").map(Number); en.setHours(eh, em); } else en.setHours(h + 3);
    lines.push("BEGIN:VEVENT", `UID:${e.slug}-${k}@techfiesta`, `DTSTAMP:${stamp(new Date())}`, `DTSTART:${stamp(st)}`, `DTEND:${stamp(en)}`, `SUMMARY:${e.title} — ${FEST.name}`, `LOCATION:${FEST.host}`, "END:VEVENT");
  });
  lines.push("END:VCALENDAR");
  return URL.createObjectURL(new Blob([lines.join("\r\n")], { type: "text/calendar" }));
}

const TABS = [["about", "About"], ["schedule", "Schedule"], ["know", "Good to know"]];

/* One event, on its own page (opened in a new tab). Key facts first, details under tabs, one obvious Register button. */
export default function EventDetail() {
  const { slug } = useParams();
  const { ready } = useCatalog();
  const e = bySlug(slug);
  const [tab, setTab] = useState("about");
  useEffect(() => { setTab("about"); if (e) document.title = `${e.title} — TechFiesta ’27`; }, [slug, e?.title]); // eslint-disable-line react-hooks/exhaustive-deps

  // a backend-only event isn't in the built-in list: wait for the catalog before deciding it doesn't exist
  if (!e && !ready) return <div className="page evp" aria-busy="true"><p className="page-lead" role="status">Loading event…</p></div>;
  if (!e) return <NotFound />;
  const status = regLabel(e);
  const prev = EVENTS[(e.index - 1 + EVENTS.length) % EVENTS.length];
  const next = EVENTS[(e.index + 1) % EVENTS.length];
  const ics = icsFor(e);
  const first = e.slots[0];
  const ask = `mailto:${FEST.email}?subject=${encodeURIComponent(`Question about ${e.title}`)}`;

  return (
    <div className="page evp" key={slug}>
      <TLink to="/events" className="evp__back">← All events</TLink>

      <div className="evp__grid">
        <article className="evp__main">
          <header className="evp__head">
            <p className="evp__kind">{e.category} · {e.by}</p>
            <h1>{e.title}</h1>
            <p className="evp__koan">{e.koan}</p>
            {status ? <span className="btn btn--ghost evp__reg-m btn--off" role="status">{status}</span> : <TLink to={`/register?event=${e.slug}`} className="btn btn--solid evp__reg-m">Register for this event</TLink>}
          </header>

          <dl className="evp__facts">
            <div><dt>When</dt><dd>{first ? <>Day {pad2(first.day)} · {fmtSlot(first)}{e.slots.length > 1 ? " +1 more" : ""}</> : e.when || "To be announced"}</dd></div>
            <div><dt>Team</dt><dd>{!e.team ? "Announced with registration" : e.team[1] === 1 ? "Solo" : e.team[0] === e.team[1] ? `${e.team[0]} per team` : `${e.team[0]}–${e.team[1]} per team`}</dd></div>
            <div><dt>Where</dt><dd>{FEST.host.replace(" Campus", "")}</dd></div>
            {e.capText && <div><dt>Places</dt><dd>{e.capText}</dd></div>}
            {e.eligibility && <div><dt>Open to</dt><dd>{e.eligibility}</dd></div>}
          </dl>

          <div className="evp__tabs" role="tablist" aria-label="Event details">
            {TABS.map(([k, label]) => <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "is-on" : ""} onClick={() => setTab(k)}>{label}</button>)}
          </div>

          <div className="evp__panel" role="tabpanel">
            {tab === "about" && (
              <>
                <p>{e.desc}</p>
                {e.points && (
                  <>
                    <h2>What to expect</h2>
                    <ul className="evp__list">{e.points.map((p) => <li key={p}>{p}</li>)}</ul>
                  </>
                )}
                {e.note && <p className="evp__small">{e.note}</p>}
                {e.draft && <p className="evp__small">Format and team size are announced with registration.</p>}
                {e.games && (
                  <>
                    <h2>Tournaments</h2>
                    <ul className="evp__games">{e.games.map((g) => <li key={g.name}><b>{g.name}</b><span>{g.note}</span><span>{g.cap ? `Max ${g.cap}` : "Open"}</span></li>)}</ul>
                  </>
                )}
                {e.about ? <><h2>The paradox · {e.pdx}</h2><p>{e.about}</p></> : <p className="evp__small">Fig. {e.no} · {e.pdx}: “{e.koan}”</p>}
              </>
            )}
            {tab === "schedule" && (
              <>
                {!e.slots.length && <p>{e.when ? `${e.when}. The exact slot is announced soon.` : "The date and time are announced soon."}</p>}
                <ul className="evp__slots">
                  {e.slots.map((s, k) => (
                    <li key={k}><b>Day {pad2(s.day)}{s.label ? ` · ${s.label}` : ""}</b><span>{dayLabel(s.day)}</span><span>{fmtSlot(s)}</span></li>
                  ))}
                </ul>
                <p className="evp__small">Venue: {FEST.host}, {FEST.city}. {e.slots.length ? "Timings may still shift." : ""}</p>
              </>
            )}
            {tab === "know" && (
              <ul className="evp__list">
                <li>Rules and rounds are published with registration.</li>
                <li>Bring your college ID. Team leaders register for the whole team.</li>
                <li>You can enter more than one event, as long as the timings don’t clash.</li>
              </ul>
            )}
          </div>
        </article>

        <aside className="evp__side">
          <LiveArt k={e.art} caption={`Fig. ${e.no} · ${e.pdx}`} />
          {status ? <span className="btn btn--ghost btn--block btn--off" role="status">{status}</span> : <TLink to={`/register?event=${e.slug}`} className="btn btn--solid btn--block">Register for this event</TLink>}
          {ics ? <a className="btn btn--ghost btn--block" href={ics} download={`${e.slug}.ics`}>Add to calendar</a> : <span className="btn btn--ghost btn--block btn--off" title="Dates not announced yet">Calendar · dates TBA</span>}
          <a className="btn btn--ghost btn--block" href={ask}>Ask a question</a>
        </aside>
      </div>

      <div className="evp__contact">
        <span>Questions about this event?</span>
        <a href={`mailto:${FEST.email}`}>{FEST.email}</a>
      </div>

      <nav className="evp__pager" aria-label="Other events">
        <TLink to={`/events/${prev.slug}`} curtain={false}><small>← Previous</small><b>{prev.short || prev.title}</b></TLink>
        <TLink to={`/events/${next.slug}`} curtain={false}><small>Next →</small><b>{next.short || next.title}</b></TLink>
      </nav>
    </div>
  );
}
