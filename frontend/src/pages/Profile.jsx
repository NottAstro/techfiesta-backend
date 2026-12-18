import { useEffect, useMemo, useState } from "react";
import { Navigate, useLocation, useSearchParams } from "react-router-dom";
import { TLink } from "../lib/app.jsx";
import { useAuth, logOut, updateProfile, updateAvatar, changePassword, validateProfile, validatePassword, getPasses, campusOf, flash } from "../lib/auth.js";
import { useMyList, toggleSaved } from "../lib/mylist.js";
import { EVENTS, fmtSlot, whenText } from "../data/events.js";
import { ProfileFields, PasswordField, Err } from "../components/AuthFields.jsx";
import { pad2 } from "../components/misc.jsx";
import Avatar from "../components/Avatar.jsx";
import AvatarEditor from "../components/AvatarEditor.jsx";
import { avatarFor, PALETTE } from "../lib/avatar.js";
import { API_ON, api } from "../lib/api.js";
import { AccountGate, canParticipate } from "../components/AccountState.jsx";

const TABS = [["overview", "Overview"], ...(API_ON ? [["coins", "Coins"]] : []), ["avatar", "Avatar"], ["details", "Details"], ["security", "Security"]];

/* coins: balance and history from the backend ledger */
function useCoins(on) {
  const [c, setC] = useState(null);
  useEffect(() => {
    if (!on) return;
    let live = true;
    Promise.all([api("/coins/balance"), api("/coins/history")]).then(([b, h]) => live && setC({ ok: b.ok, balance: b.data, history: h.ok ? h.data.results : [], error: b.ok ? "" : b.error }));
    return () => { live = false; };
  }, [on]);
  return c;
}
const TX = { MANUAL_CREDIT: "Added by the team", MANUAL_DEBIT: "Correction by the team", REVERSAL: "Reversed" };
const when = (iso) => new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

function CoinsPanel({ c }) {
  if (!c) return <section className="prof__panel prof__panel--wide" aria-busy="true"><p className="prof__empty">Loading your coins…</p></section>;
  if (!c.ok) return <section className="prof__panel prof__panel--wide"><p className="prof__empty">{c.error}</p></section>;
  const b = c.balance;
  return (
    <div className="prof__grid">
      <section className="prof__panel coins" aria-labelledby="p-coins">
        <h2 id="p-coins">Your coins</h2>
        <p className="coins__big"><b>{b.available_balance}</b><span>available</span></p>
        <dl className="coins__split">
          <div><dt>Confirmed</dt><dd>{b.confirmed_balance}</dd></div>
          <div><dt>On hold</dt><dd>{b.active_holds}</dd></div>
          <div><dt>Expire</dt><dd>{b.coin_expiry_at ? new Date(b.coin_expiry_at).toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : "Not set"}</dd></div>
        </dl>
        <p className="prof__empty">{b.spending_closed ? "Spending is closed for this edition." : "Earn coins by taking part in events and challenges. Spend them at the fest."}</p>
      </section>
      <section className="prof__panel" aria-labelledby="p-hist">
        <h2 id="p-hist">History <span>{c.history.length}</span></h2>
        {c.history.length ? (
          <ul className="coins__list">
            {c.history.map((t) => (
              <li key={t.transaction_id}>
                <div><b>{TX[t.type] || t.type.replace(/_/g, " ").toLowerCase()}</b><span>{t.reason || t.transaction_id}</span><small>{when(t.created_at)}</small></div>
                <strong className={t.balance_change < 0 ? "is-neg" : ""}>{t.balance_change > 0 ? "+" : ""}{t.balance_change}</strong>
              </li>
            ))}
          </ul>
        ) : <p className="prof__empty">No coin activity yet.</p>}
      </section>
    </div>
  );
}
const evOf = (s) => EVENTS.find((e) => e.slug === s);

export default function Profile() {
  const user = useAuth();
  const loc = useLocation();
  if (user === undefined) return <div className="page auth" aria-busy="true" />;
  if (!user) return <Navigate to={`/login?next=${encodeURIComponent(loc.pathname + loc.search + loc.hash)}${flash.passwordChanged ? "&changed=1" : ""}`} replace />;
  if (!canParticipate(user)) return <AccountGate user={user} />;
  return <ProfileBody user={user} />;
}

function ProfileBody({ user }) {
  const saved = useMyList();
  const passes = useMemo(() => getPasses(user.id), [user.id]);
  const [v, setV] = useState({ name: user.name, email: user.email, phone: user.phone, sap: user.sap, campus: user.campus, campusOther: user.campusOther || "", program: user.program || "", year: user.year });
  const [tried, setTried] = useState(false), [note, setNote] = useState(""), [server, setServer] = useState({});
  const errors = { ...validateProfile({ ...v, sap: v.sap || "00000000" }), ...server };
  const coins = useCoins(API_ON);
  const set = (k) => (e) => { setV((x) => ({ ...x, [k]: e.target.value })); setNote(""); setServer({}); };
  const dirty = ["name", "email", "phone", "campus", "campusOther", "program", "year"].some((k) => (v[k] || "") !== (user[k] || ""));

  const save = async (e) => {
    e.preventDefault(); setTried(true);
    if (Object.keys(errors).length) return;
    const r = await updateProfile(v);
    if (r.ok) { setNote("Saved."); setTried(false); } else setServer({ [r.field || "email"]: r.error });
  };

  const [pw, setPw] = useState({ cur: "", next: "" }), [pwErr, setPwErr] = useState({}), [pwNote, setPwNote] = useState("");
  const savePw = async (e) => {
    e.preventDefault();
    const n = validatePassword(pw.next); if (n) { setPwErr({ next: n }); return; }
    const r = await changePassword(pw.cur, pw.next);
    if (r.signedOut) return;   // the backend ended every session: the page is already on its way to sign-in
    if (r.ok) { setPw({ cur: "", next: "" }); setPwErr({}); setPwNote("Password changed."); } else { setPwErr({ [r.field]: r.error }); setPwNote(""); }
  };

  const mine = saved.map(evOf).filter(Boolean);
  const since = user.createdAt ? new Date(user.createdAt).toLocaleDateString("en-IN", { month: "long", year: "numeric" }) : null;
  const [sp, setSp] = useSearchParams();
  const tab = TABS.some(([k]) => k === sp.get("tab")) ? sp.get("tab") : "overview";
  const go = (k) => setSp(k === "overview" ? {} : { tab: k }, { replace: true });
  const av = avatarFor(user), bg = PALETTE.bg[av.bg];
  const eventCount = new Set(passes.flatMap((p) => p.events)).size;

  return (
    <div className="page prof">
      <header className="prof__hero" style={{ "--tint": bg }}>
        <button type="button" className="prof__pic" onClick={() => go("avatar")} aria-label="Edit your avatar">
          <Avatar a={av} size={132} title={`${user.name}’s avatar`} />
          <span className="prof__edit">Edit</span>
        </button>
        <div className="prof__who">
          <p className="eyebrow">Your profile</p>
          <h1 className="page-title">{user.name}</h1>
          <ul className="prof__chips">
            {user.sap && <li>SAP {user.sap}</li>}{user.uid && <li>ID {user.uid}</li>}<li>{campusOf(user)}</li><li>{user.year}</li>{user.program && <li>{user.program}</li>}
          </ul>
        </div>
        <button className="btn btn--ghost prof__out" onClick={logOut}>Sign out</button>
        <dl className="prof__stats">
          <div><dt>Events registered</dt><dd>{eventCount}</dd></div>
          <div><dt>Passes</dt><dd>{passes.length}</dd></div>
          <div><dt>Saved</dt><dd>{mine.length}</dd></div>
          {API_ON ? <div><dt>Coins</dt><dd>{coins?.ok ? coins.balance.available_balance : "–"}</dd></div> : <div><dt>Member since</dt><dd className="prof__dd-sm">{since}</dd></div>}
        </dl>
      </header>

      <div className="prof__tabs" role="tablist" aria-label="Profile sections">
        {TABS.map(([k, t]) => <button key={k} role="tab" type="button" aria-selected={tab === k} className={tab === k ? "is-on" : ""} onClick={() => go(k)}>{t}</button>)}
      </div>

      {tab === "overview" && (
        <div className="prof__grid">
          <section className="prof__panel" aria-labelledby="p-reg">
            <h2 id="p-reg">My passes</h2>
            {passes.length ? (
              <ul className="prof__tickets">
                {passes.map((p) => (
                  <li key={p.id} className="tkt">
                    <span className="tkt__av"><Avatar a={av} size={52} view="head" title="" /></span>
                    <div className="tkt__body">
                      <b>{p.id}</b>
                      <span>{p.events.map((s) => evOf(s)?.short || evOf(s)?.title).join(", ")}</span>
                      <small>{p.team ? `Team ${p.team}` : "Solo"} · {new Date(p.at).toLocaleDateString("en-IN", { day: "numeric", month: "short" })}</small>
                    </div>
                  </li>
                ))}
              </ul>
            ) : <p className="prof__empty">You haven’t registered for anything yet.</p>}
            <TLink to="/register" className="btn btn--solid btn--sm">Register for events</TLink>
          </section>

          <section className="prof__panel" aria-labelledby="p-saved">
            <h2 id="p-saved">Saved events <span>{mine.length}</span></h2>
            {mine.length ? (
              <ul className="prof__saved">
                {mine.map((e) => (
                  <li key={e.slug}>
                    <a href={`/events/${e.slug}`} target="_blank" rel="noopener"><b>{e.short || e.title}</b><span>{whenText(e)}</span></a>
                    <button aria-label={`Remove ${e.title}`} onClick={() => toggleSaved(e.slug)}>×</button>
                  </li>
                ))}
              </ul>
            ) : <p className="prof__empty">Star events on the events page to keep them here.</p>}
            <TLink to="/events" className="link">Browse events →</TLink>
          </section>
        </div>
      )}

      {tab === "coins" && <CoinsPanel c={coins} />}

      {tab === "avatar" && (
        <section className="prof__panel prof__panel--wide" aria-label="Avatar editor">
          <AvatarEditor saved={av} onSave={updateAvatar} name={user.name} />
        </section>
      )}

      {tab === "details" && (
        <form className="auth__card prof__card prof__narrow" onSubmit={save} noValidate>
          <h2>Your details</h2>
          <div className="auth__grid"><ProfileFields v={v} set={set} errors={errors} tried={tried} lockSap lockEmail={API_ON} hideSap={!user.sap} /></div>
          <p className="field__hint">{API_ON ? "Email and SAP ID can’t be changed here. Write to us if either is wrong." : "SAP ID can’t be changed here. Write to us if it’s wrong."}</p>
          <div className="prof__actions">
            <button className="btn btn--solid" type="submit" disabled={!dirty}>Save changes</button>
            {note && <span className="prof__ok" role="status">{note}</span>}
          </div>
        </form>
      )}

      {tab === "security" && (
        <form className="auth__card prof__card prof__narrow" onSubmit={savePw} noValidate>
          <h2>Change password</h2>
          <div className="auth__grid">
            <PasswordField label="Current password" value={pw.cur} onChange={(e) => { setPw({ ...pw, cur: e.target.value }); setPwNote(""); }} error={pwErr.current} />
            <PasswordField label="New password" value={pw.next} onChange={(e) => { setPw({ ...pw, next: e.target.value }); setPwNote(""); }} error={pwErr.next} autoComplete="new-password" hint="At least 8 characters." />
          </div>
          <div className="prof__actions">
            <button className="btn btn--ghost" type="submit" disabled={!pw.cur || !pw.next}>Update password</button>
            {pwNote && <span className="prof__ok" role="status">{pwNote}</span>}
          </div>
        </form>
      )}
    </div>
  );
}
