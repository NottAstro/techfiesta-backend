import { useState } from "react";
import { COLLEGE, CAMPUSES, STATIONS, AIRPORTS, FACULTY, EXECUTIVES, EMAILS, directions } from "../data/contact.js";

const km = (n) => n.toLocaleString("en-IN");

function Block({ id, title, lead, children }) {
  return (
    <section className="cinfo" aria-labelledby={id}>
      <h2 className="cinfo__title" id={id}>{title}</h2>
      {lead && <p className="cinfo__lead">{lead}</p>}
      {children}
    </section>
  );
}

const Out = ({ from, className = "link", children, label }) => <a className={className} href={directions(from)} target="_blank" rel="noreferrer" aria-label={label}>{children}</a>;

function Address() {
  const [note, setNote] = useState("");
  const copy = async () => {
    try { await navigator.clipboard.writeText(COLLEGE.address.join("\n")); setNote("Address copied"); }
    catch { setNote("Couldn’t copy. Select the address and copy it by hand."); }
    setTimeout(() => setNote(""), 4000);
  };
  return (
    <Block id="c-address" title="College Information & Address">
      <div className="contact__card cinfo__address">
        <div>
          <h3>{COLLEGE.name}</h3>
          <address>{COLLEGE.address.map((l) => <span key={l}>{l}</span>)}</address>
        </div>
        <div className="cinfo__acts">
          <Out className="btn btn--solid">Get Directions on Google Maps</Out>
          <button type="button" className="btn btn--ghost" onClick={copy}>Copy address</button>
          <p className="tiny" role="status">{note}</p>
        </div>
      </div>
    </Block>
  );
}

function Distance() {
  const [city, setCity] = useState(CAMPUSES[0].city);
  const c = CAMPUSES.find((x) => x.city === city);
  return (
    <Block id="c-distance" title="How Far Are You From Shirpur?" lead="Pick your NMIMS campus to see the drive to Shirpur.">
      <div className="contact__card cinfo__dist">
        <label className="field"><span>Your campus</span>
          <select value={city} onChange={(e) => setCity(e.target.value)}>{CAMPUSES.map((x) => <option key={x.city} value={x.city}>{x.name}</option>)}</select>
        </label>
        <div className="cinfo__result" aria-live="polite" aria-atomic="true">
          <p className="cinfo__km"><b>{km(c.km)}</b> km by road</p>
          <p><strong>{c.name}</strong>, {c.place || c.city}</p>
          {c.time && <p className="cinfo__dim">Estimated drive: {c.time}, without traffic or stops</p>}
        </div>
        <Out from={c.from} className="btn btn--solid" label={`Open directions from ${c.name} on Google Maps`}>Open directions</Out>
      </div>
      <p className="tiny">Approximate road distance, not a straight line. Checked with OpenStreetMap routing, © OpenStreetMap contributors. Google Maps shows live traffic.</p>
    </Block>
  );
}

function Places({ title, items }) {
  return (
    <div className="contact__card">
      <h3>{title}</h3>
      <ul className="cinfo__places">
        {items.map((p) => (
          <li key={p.code}>
            <div>
              <h4>{p.name} <span>{p.code}</span></h4>
              <p className="cinfo__dim">{p.place}. {p.note}</p>
              <Out from={p.from} label={`Directions from ${p.name} on Google Maps`}>Directions ↗</Out>
            </div>
            <p className="cinfo__away"><b>{km(p.km)} km</b>{p.time && <span>{p.time}</span>}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}

const Tel = ({ x }) => <a className="cinfo__tel" href={`tel:${x.tel}`}>{x.phone}</a>;

function People({ id, title, items }) {
  return (
    <Block id={id} title={title}>
      <ul className="cinfo__grid">
        {items.map((p) => (
          <li className="contact__card" key={p.tel}>
            <div>
              <h3>{p.name}</h3>
              <p className="cinfo__dim">{p.role}{p.dept && <><br />{p.dept}</>}</p>
            </div>
            <Tel x={p} />
          </li>
        ))}
      </ul>
    </Block>
  );
}

/* The part of the Contact page between the campus photo and the FAQs. All of its content is in data/contact.js. */
export default function ContactDetails() {
  return (
    <>
      <Address />
      <Distance />
      <Block id="c-travel" title="Nearest Transportation & How to Reach" lead="Shirpur has no railway station of its own. These are the most useful places to arrive, with the road distance to campus.">
        <div className="cinfo__two">
          <Places title="Nearest railway stations" items={STATIONS} />
          <Places title="Nearest airports" items={AIRPORTS} />
        </div>
      </Block>
      <Block id="c-college" title="College Contact Information">
        <div className="contact__card cinfo__college">
          <div>
            <h3>{COLLEGE.name}</h3>
            <address>{COLLEGE.address.map((l) => <span key={l}>{l}</span>)}</address>
          </div>
          <dl>
            {COLLEGE.phones.map((x) => <div key={x.tel}><dt>{x.label}</dt><dd><Tel x={x} /></dd></div>)}
            {COLLEGE.email && <div><dt>Email</dt><dd><a className="cinfo__tel" href={`mailto:${COLLEGE.email}`}>{COLLEGE.email}</a></dd></div>}
            {COLLEGE.hours && <div className="cinfo__wide"><dt>Office hours</dt><dd>{COLLEGE.hours}</dd></div>}
          </dl>
        </div>
      </Block>
      <People id="c-faculty" title="Faculty Contacts" items={FACULTY} />
      <People id="c-exec" title="Executive Team Contacts" items={EXECUTIVES} />
      <Block id="c-email" title="For Any Queries, Reach Out To Us">
        <ul className="cinfo__grid cinfo__grid--3">
          {EMAILS.map((x) => (
            <li className="contact__card" key={x.email}>
              <h3>{x.label}</h3>
              <a className="cinfo__tel" href={`mailto:${x.email}`}>{x.email}</a>
            </li>
          ))}
        </ul>
      </Block>
    </>
  );
}
