import { useEffect, useState } from "react";
import { API_ON, api } from "../lib/api.js";
import { Navigate, useLocation } from "react-router-dom";
import { TLink, useWorldMode } from "../lib/app.jsx";
import { useAuth, campusOf } from "../lib/auth.js";
import { FEST } from "../data/fest.js";
import { Err } from "../components/AuthFields.jsx";
import { AccountGate, canParticipate } from "../components/AccountState.jsx";

/* Hostel accommodation request. The backend has no accommodation module yet, so the request is kept on this device
   (per account) and shown back as "saved"; wire `save()` to the real endpoint when the team opens hostel bookings. */
const KEY = "tf-stay:";
const blank = {
  gender: "", room: "", checkIn: "", checkOut: "", arrival: "", from: "", travel: "",
  ecName: "", ecRelation: "", ecPhone: "", food: "", medical: "", access: "", mates: "", id: false, rules: false,
};

/* The stay window: the festival's own dates once announced, otherwise the organising team's tentative dates
   (18–20 February 2027), with a day either side for travel. */
function stayWindow() {
  const start = FEST.start ? new Date(FEST.start) : new Date("2027-02-18T00:00:00+05:30");
  const day = (n) => { const d = new Date(start); d.setDate(d.getDate() + n); return d.toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" }); };
  return { min: day(-1), max: day(3), first: day(0), last: day(2), tentative: !FEST.start };
}
const nice = (iso) => (iso ? new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "long" }) : "");
const nights = (a, b) => (a && b ? Math.round((new Date(b) - new Date(a)) / 86400000) : 0);
const ARRIVALS = ["Morning (before 12 PM)", "Afternoon (12–5 PM)", "Evening (5–9 PM)", "Late night (after 9 PM)"];
const TRAVEL = ["Bus", "Train", "Own vehicle", "Other"];
const FOOD = ["Vegetarian", "Jain"];
const ROOMS = ["AC", "Non-AC"];

/* the backend's codes for each choice (apps/accommodation); the form keeps the labels people read */
const CODES = {
  gender: { Male: "MALE", Female: "FEMALE" },
  room: { AC: "AC", "Non-AC": "NON_AC" },
  food: { Vegetarian: "VEG", Jain: "JAIN" },
  travel: { Bus: "BUS", Train: "TRAIN", "Own vehicle": "OWN_VEHICLE", Other: "OTHER" },
  arrival: Object.fromEntries(ARRIVALS.map((a, i) => [a, ["MORNING", "AFTERNOON", "EVENING", "NIGHT"][i]])),
};
const label = (k, code) => Object.keys(CODES[k]).find((l) => CODES[k][l] === code) || "";
const toServer = (f) => ({
  gender: CODES.gender[f.gender], room_type: CODES.room[f.room], food: CODES.food[f.food],
  travel_mode: CODES.travel[f.travel], arrival: CODES.arrival[f.arrival],
  check_in: f.checkIn, check_out: f.checkOut, travelling_from: f.from,
  emergency_name: f.ecName, emergency_relation: f.ecRelation, emergency_phone: f.ecPhone,
  medical: f.medical || "", accessibility: f.access || "", roommates: f.mates || "",
});
const fromServer = (x) => ({
  form: {
    gender: label("gender", x.gender), room: label("room", x.room_type), food: label("food", x.food),
    travel: label("travel", x.travel_mode), arrival: label("arrival", x.arrival),
    checkIn: x.check_in, checkOut: x.check_out, from: x.travelling_from,
    ecName: x.emergency_name, ecRelation: x.emergency_relation, ecPhone: x.emergency_phone,
    medical: x.medical, access: x.accessibility, mates: x.roommates, id: true, rules: true,
  },
  savedAt: x.updated_at, status: x.status, note: x.decision_note,
});
/* server field names back to the form's own */
const FIELD = { gender: "gender", room_type: "room", food: "food", travel_mode: "travel", arrival: "arrival", check_in: "checkIn", check_out: "checkOut", travelling_from: "from", emergency_name: "ecName", emergency_relation: "ecRelation", emergency_phone: "ecPhone", medical: "medical", accessibility: "access", roommates: "mates" };
const STATUS = { PENDING: "Waiting for review", APPROVED: "Approved", WAITLISTED: "Waitlisted", REJECTED: "Not approved" };

function load(user) {
  try { return JSON.parse(localStorage.getItem(KEY + user.id) || "null"); } catch { return null; }
}

export default function Accommodation() {
  const user = useAuth();
  const loc = useLocation();
  if (user === undefined) return <div className="page" aria-busy="true" />;
  if (!user) return <Navigate to={`/login?next=${encodeURIComponent(loc.pathname)}`} replace />;
  if (!canParticipate(user)) return <AccountGate user={user} />;
  return <StayForm key={user.id} user={user} />;
}

/* the backend says 409 + errors.closed_reason while hostel requests are not being taken */
const isClosed = (res) => res.status === 409 && !!res.errors?.closed_reason;

function ClosedCard() {
  useWorldMode({ type: "ambient", place: "top", label: "The top" });
  return (
    <div className="page auth stay">
      <div className="auth__wrap">
        <header className="auth__head">
          <p className="eyebrow">Hostel accommodation</p>
          <h1 className="page-title">Hostel requests are not open yet</h1>
          <p className="page-lead">The team hasn’t opened hostel requests. Nothing can be requested or saved here for now. Check back later, or write to <a href={`mailto:${FEST.email}`}>{FEST.email}</a>.</p>
        </header>
        <div className="auth__card">
          <TLink to="/events" className="btn btn--solid btn--block">Browse events</TLink>
        </div>
      </div>
    </div>
  );
}

function validate(f, user, w) {
  const e = {};
  if (!f.gender) e.gender = "Choose one, so we can place you in the right hostel.";
  if (!f.room) e.room = "Choose an AC or non-AC room.";
  if (!f.checkIn) e.checkIn = "Pick the day you arrive.";
  else if (f.checkIn < w.min || f.checkIn > w.max) e.checkIn = `Pick a day between ${nice(w.min)} and ${nice(w.max)}.`;
  if (!f.checkOut) e.checkOut = "Pick the day you leave.";
  else if (f.checkOut > w.max) e.checkOut = `Pick a day on or before ${nice(w.max)}.`;
  else if (f.checkIn && f.checkOut <= f.checkIn) e.checkOut = "Check-out has to be after check-in.";
  if (!f.arrival) e.arrival = "Roughly when will you reach the campus?";
  if (!f.from.trim()) e.from = "Which city are you travelling from?";
  if (!f.travel) e.travel = "How are you getting here?";
  if (!f.ecName.trim()) e.ecName = "Someone we can call in an emergency.";
  if (!f.ecRelation.trim()) e.ecRelation = "Parent, guardian, sibling…";
  const ec = f.ecPhone.replace(/\D/g, "").slice(-10);
  if (!/^[6-9]\d{9}$/.test(ec)) e.ecPhone = "A 10-digit Indian mobile number.";
  else if (user.phone && ec === String(user.phone).replace(/\D/g, "").slice(-10)) e.ecPhone = "Use someone else’s number, not your own.";
  if (!f.food) e.food = "Choose your food preference.";
  if (!f.id) e.id = "You need your college ID to check in.";
  if (!f.rules) e.rules = "Please agree to the hostel rules.";
  return e;
}

function StayForm({ user }) {
  useWorldMode({ type: "ambient", place: "top", label: "The top" });
  const w = stayWindow();
  const saved = API_ON ? null : load(user);
  const [f, setF] = useState(() => ({ ...blank, ...(saved?.form || {}) }));
  const [done, setDone] = useState(saved?.savedAt ? saved : null);
  const [tried, setTried] = useState(false);
  const [loading, setLoading] = useState(API_ON);
  const [closed, setClosed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [server, setServer] = useState({ error: "", fields: {} });
  const errors = { ...validate(f, user, w), ...server.fields };
  const e = (k) => (tried ? errors[k] : null);
  const set = (k) => (ev) => setF((v) => ({ ...v, [k]: ev.target.type === "checkbox" ? ev.target.checked : ev.target.value }));
  const n = nights(f.checkIn, f.checkOut);

  // with the backend on, the request lives there (the Admin Portal reviews it)
  useEffect(() => {
    if (!API_ON) return;
    let live = true;
    api("/accommodation/request").then((res) => {
      if (!live) return;
      setLoading(false);
      if (res.ok && res.data.request) { const rec = fromServer(res.data.request); setF({ ...blank, ...rec.form, savedOnce: true }); setDone(rec); }
      else if (isClosed(res)) setClosed(true);
      else if (!res.ok) setServer({ error: res.error, fields: {} });
    });
    return () => { live = false; };
  }, []);

  useEffect(() => { document.title = `Hostel accommodation — ${FEST.name} ’${FEST.edition.slice(2)}`; }, []);

  async function save(ev) {
    ev.preventDefault();
    setTried(true);
    const local = validate(f, user, w);
    if (Object.keys(local).length) {
      requestAnimationFrame(() => document.querySelector(".stay [role=alert]")?.closest("label, fieldset")?.scrollIntoView({ block: "center", behavior: "smooth" }));
      return;
    }
    if (API_ON) {
      setBusy(true); setServer({ error: "", fields: {} });
      const res = await api("/accommodation/request", { method: "PUT", body: toServer(f) });
      setBusy(false);
      if (isClosed(res)) { setClosed(true); return; }
      if (!res.ok) {
        const fields = Object.fromEntries(Object.entries(res.errors || {}).filter(([k]) => FIELD[k]).map(([k, v]) => [FIELD[k], v]));
        setServer({ error: Object.keys(fields).length ? "" : res.error, fields });
        return;
      }
      setDone(fromServer(res.data.request));
      setF((v) => ({ ...v, savedOnce: true }));
    } else {
      const rec = { form: f, savedAt: new Date().toISOString() };
      try { localStorage.setItem(KEY + user.id, JSON.stringify(rec)); } catch { /* storage unavailable */ }
      setDone(rec);
    }
    scrollTo({ top: 0, behavior: "smooth" });
  }
  async function withdraw() {
    if (API_ON) {
      setBusy(true);
      const res = await api("/accommodation/request", { method: "DELETE" });
      setBusy(false);
      if (isClosed(res)) { setClosed(true); return; }
      if (!res.ok && res.status !== 404) { setServer({ error: res.error, fields: {} }); return; }
    } else {
      try { localStorage.removeItem(KEY + user.id); } catch { /* storage unavailable */ }
    }
    setDone(null); setF(blank); setTried(false); setServer({ error: "", fields: {} });
  }
  const edit = (k) => (ev) => { setServer((x) => ({ ...x, fields: { ...x.fields, [k]: undefined } })); set(k)(ev); };

  const me = [
    ["Name", user.name],
    [user.sap ? "SAP ID" : "Participant ID", user.sap || user.uid || user.id],
    ["Email", user.email],
    ["Mobile", user.phone || "Add it in your profile"],
    [user.campus === "Other" ? "College" : "Campus", campusOf(user) || "Add it in your profile"],
    ["Programme", [user.program, user.year].filter(Boolean).join(" · ") || "Add it in your profile"],
  ];

  if (closed) return <ClosedCard />;

  if (loading) {
    return <div className="page auth stay"><div className="auth__wrap auth__wrap--wide"><p className="page-lead" role="status">Loading your hostel request…</p></div></div>;
  }

  if (done) {
    const d = done.form;
    return (
      <div className="page auth stay">
        <div className="auth__wrap auth__wrap--wide">
          <header className="auth__head">
            <p className="eyebrow">Hostel accommodation</p>
            <h1 className="page-title">{API_ON ? "Your request is in" : "Preview only: saved on this device"}</h1>
            <p className="page-lead">{API_ON
              ? "The fest team reviews hostel requests and updates the status here. Hostel and check-in details are shared by email once your room is confirmed."
              : "Hostel bookings open together with event registration. Your details are kept ready on this device, and the team shares hostel and check-in details by email once rooms are confirmed."}</p>
          </header>
          <div className="auth__card">
            <dl className="stay__sum">
              {done.status && <div><dt>Status</dt><dd className="stay__status" data-status={done.status}>{STATUS[done.status] || done.status}</dd></div>}
              {done.note && <div><dt>Note from the team</dt><dd>{done.note}</dd></div>}
              {me.slice(0, 2).map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}
              <div><dt>Hostel</dt><dd>{d.gender === "Male" ? "Boys’ hostel" : "Girls’ hostel"}{d.room ? ` · ${d.room} room` : ""}</dd></div>
              <div><dt>Stay</dt><dd>{nice(d.checkIn)} → {nice(d.checkOut)} · {nights(d.checkIn, d.checkOut)} night{nights(d.checkIn, d.checkOut) === 1 ? "" : "s"}</dd></div>
              <div><dt>Arriving</dt><dd>{d.arrival} · from {d.from} by {d.travel.toLowerCase()}</dd></div>
              <div><dt>Emergency contact</dt><dd>{d.ecName} ({d.ecRelation}) · {d.ecPhone}</dd></div>
              <div><dt>Food</dt><dd>{d.food}</dd></div>
              {d.mates && <div><dt>Room with</dt><dd>{d.mates}</dd></div>}
            </dl>
            <div className="stay__actions">
              <button type="button" className="btn btn--solid" onClick={() => setDone(null)} disabled={busy}>Edit request</button>
              <button type="button" className="btn btn--ghost stay__ghost" onClick={withdraw} disabled={busy}>{busy ? "Withdrawing…" : "Withdraw request"}</button>
            </div>
            {server.error && <p className="stay__err" role="alert">{server.error}</p>}
            {done.status && done.status !== "PENDING" && <p className="stay__fine">Editing sends the request back for review.</p>}
          </div>
          <p className="stay__fine">Saved on {new Date(done.savedAt).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}. Questions? Write to <a href={`mailto:${FEST.email}`}>{FEST.email}</a>.</p>
        </div>
      </div>
    );
  }

  return (
    <div className="page auth stay">
      <div className="auth__wrap auth__wrap--wide">
        <header className="auth__head">
          <p className="eyebrow">Hostel accommodation</p>
          <h1 className="page-title">Stay on campus</h1>
          <p className="page-lead">Coming from another campus? Ask for a hostel room for the fest. Your details come from your profile, so this takes a minute.</p>
          {!API_ON && <p className="page-lead"><b>Preview build:</b> hostel requests are not open. Nothing is sent to the team; your answers are only kept in this browser.</p>}
        </header>

        <form className="auth__card stay__card" onSubmit={save} noValidate>
          <section>
            <div className="stay__h"><h2>Your details</h2><TLink to="/profile?tab=details" className="link">Edit in profile</TLink></div>
            <dl className="stay__me">{me.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
          </section>

          <fieldset className="stay__set">
            <legend>Gender</legend>
            <p className="field__hint">Boys and girls stay in separate hostels.</p>
            <div className="stay__opts" role="radiogroup" aria-label="Gender">
              {["Male", "Female"].map((g) => (
                <label key={g} className={`stay__opt ${f.gender === g ? "is-on" : ""}`}><input type="radio" name="gender" value={g} checked={f.gender === g} onChange={edit("gender")} />{g}</label>
              ))}
            </div>
            <Err>{e("gender")}</Err>
          </fieldset>

          <fieldset className="stay__set">
            <legend>Room type</legend>
            <p className="field__hint">Rooms are allotted subject to availability.</p>
            <div className="stay__opts" role="radiogroup" aria-label="Room type">
              {ROOMS.map((g) => (
                <label key={g} className={`stay__opt ${f.room === g ? "is-on" : ""}`}><input type="radio" name="room" value={g} checked={f.room === g} onChange={edit("room")} />{g} room</label>
              ))}
            </div>
            <Err>{e("room")}</Err>
          </fieldset>

          <fieldset className="stay__set">
            <legend>Your stay</legend>
            <p className="field__hint">Festival days: {nice(w.first)} to {nice(w.last)}{w.tentative ? " (tentative)" : ""}. Rooms are available from the day before until the day after.</p>
            <div className="auth__grid">
              <label className="field"><span>Check-in</span><input type="date" min={w.min} max={w.max} value={f.checkIn} onChange={edit("checkIn")} /><Err>{e("checkIn")}</Err></label>
              <label className="field"><span>Check-out</span><input type="date" min={f.checkIn || w.min} max={w.max} value={f.checkOut} onChange={edit("checkOut")} /><Err>{e("checkOut")}</Err></label>
              <label className="field"><span>Arriving around</span>
                <select value={f.arrival} onChange={edit("arrival")}><option value="">Choose…</option>{ARRIVALS.map((a) => <option key={a}>{a}</option>)}</select><Err>{e("arrival")}</Err>
              </label>
              <label className="field"><span>Travelling by</span>
                <select value={f.travel} onChange={edit("travel")}><option value="">Choose…</option>{TRAVEL.map((a) => <option key={a}>{a}</option>)}</select><Err>{e("travel")}</Err>
              </label>
              <label className="field stay__full"><span>Travelling from</span><input value={f.from} onChange={edit("from")} placeholder="City, e.g. Mumbai" autoComplete="address-level2" /><Err>{e("from")}</Err></label>
            </div>
            {n > 0 && <p className="stay__nights">{n} night{n === 1 ? "" : "s"} · {nice(f.checkIn)} → {nice(f.checkOut)}</p>}
          </fieldset>

          <fieldset className="stay__set">
            <legend>Emergency contact</legend>
            <div className="auth__grid">
              <label className="field"><span>Name</span><input value={f.ecName} onChange={edit("ecName")} autoComplete="off" /><Err>{e("ecName")}</Err></label>
              <label className="field"><span>Relation</span><input value={f.ecRelation} onChange={edit("ecRelation")} placeholder="Parent, guardian…" /><Err>{e("ecRelation")}</Err></label>
              <label className="field stay__full"><span>Their mobile</span><input type="tel" inputMode="numeric" value={f.ecPhone} onChange={edit("ecPhone")} placeholder="98xxxxxxxx" /><Err>{e("ecPhone")}</Err></label>
            </div>
          </fieldset>

          <fieldset className="stay__set">
            <legend>Food and health</legend>
            <div className="stay__opts" role="radiogroup" aria-label="Food preference">
              {FOOD.map((g) => (
                <label key={g} className={`stay__opt ${f.food === g ? "is-on" : ""}`}><input type="radio" name="food" value={g} checked={f.food === g} onChange={edit("food")} />{g}</label>
              ))}
            </div>
            <Err>{e("food")}</Err>
            <label className="field"><span>Medical conditions or allergies <i>(optional)</i></span><textarea rows="2" value={f.medical} onChange={edit("medical")} placeholder="Anything the hostel team should know" /></label>
            <label className="field"><span>Accessibility needs <i>(optional)</i></span><textarea rows="2" value={f.access} onChange={edit("access")} placeholder="e.g. a ground-floor room" /></label>
          </fieldset>

          <fieldset className="stay__set">
            <legend>Room with friends <i>(optional)</i></legend>
            <label className="field"><span>Names or SAP IDs of friends you’d like to share with</span><input value={f.mates} onChange={edit("mates")} placeholder="They need to request a room too" /></label>
            <small className="field__hint">We try to keep friends together, but rooms are allotted by the hostel team.</small>
          </fieldset>

          <div className="stay__agree">
            <label className="check"><input type="checkbox" checked={f.id} onChange={edit("id")} /><span>I’ll carry my college ID card and show it at check-in.</span></label>
            <Err>{e("id")}</Err>
            <label className="check"><input type="checkbox" checked={f.rules} onChange={edit("rules")} /><span>I’ll follow the hostel’s rules and timings, and keep the room as I found it.</span></label>
            <Err>{e("rules")}</Err>
          </div>

          {server.error && <p className="stay__err" role="alert">{server.error}</p>}
          <button type="submit" className="btn btn--solid btn--block" disabled={busy}>{busy ? "Sending…" : saved || f.savedOnce ? "Update request" : "Request a room"}</button>
          {tried && Object.keys(errors).length > 0 && <p className="auth__note" role="status">Some details are missing. They’re marked above.</p>}
        </form>
      </div>
    </div>
  );
}
