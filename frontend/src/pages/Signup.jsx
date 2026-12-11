import { useMemo, useState } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { TLink } from "../lib/app.jsx";
import { signUp, verifySignup, resendCode, logIn, validateProfile, validatePassword, safeNext, useAuth } from "../lib/auth.js";
import { API_ON } from "../lib/api.js";
import { PasswordField, ProfileFields, Err, blankProfile } from "../components/AuthFields.jsx";

export default function Signup() {
  const user = useAuth();
  const [params] = useSearchParams();
  const nav = useNavigate();
  const [v, setV] = useState(blankProfile), [pw, setPw] = useState(""), [pw2, setPw2] = useState("");
  const [city, setCity] = useState(""), [idDoc, setIdDoc] = useState(null), [consent, setConsent] = useState(false);
  const [tried, setTried] = useState(false), [busy, setBusy] = useState(false), [server, setServer] = useState({});
  const [verify, setVerify] = useState(null);                       // { email, external } once the code is sent
  const next = safeNext(params, "/events");
  const q = params.get("next") ? `?next=${encodeURIComponent(params.get("next"))}` : "";
  const external = API_ON && v.campus === "Other";
  const errors = useMemo(() => {
    const e = { ...validateProfile(external ? { ...v, sap: v.sap || "00000000" } : v) };
    if (validatePassword(pw)) e.pw = validatePassword(pw);
    if (pw2 !== pw) e.pw2 = "The passwords don’t match.";
    if (external && city.trim().length < 2) e.city = "Which city is your college in?";
    if (external && !idDoc) e.idDoc = "Upload a photo or PDF of your college ID.";
    if (API_ON && !consent) e.consent = "Please agree so we can create your account.";
    return { ...e, ...server };
  }, [v, pw, pw2, city, idDoc, consent, external, server]);
  if (user === undefined) return <div className="page auth" aria-busy="true" />;
  if (user) return <Navigate to={next} replace />;
  if (verify) return <VerifyStep {...verify} password={pw} onDone={() => nav(next, { replace: true })} />;

  const set = (k) => (e) => { setV((x) => ({ ...x, [k]: e.target.value })); setServer({}); };
  const submit = async (e) => {
    e.preventDefault(); setTried(true);
    if (Object.keys(errors).length) return;
    setBusy(true);
    const r = await signUp(external ? { ...v, sap: "" } : v, pw, { city, idDoc });
    setBusy(false);
    if (!r.ok) { setServer({ [r.field || "form"]: r.error }); return; }
    if (r.verify) setVerify({ email: r.email, external: !!r.external }); else nav(next, { replace: true });
  };

  return (
    <div className="page auth">
      <div className="auth__wrap auth__wrap--wide">
        <header className="auth__head">
          <p className="eyebrow">Techfiesta ’26</p>
          <h1 className="page-title">Create your account</h1>
          <p className="page-lead">One account to register for events, keep your passes and collect coins. NMIMS students use the SAP ID on their college card.</p>
        </header>
        <form className="auth__card" onSubmit={submit} noValidate>
          <div className="auth__grid">
            <ProfileFields v={v} set={set} errors={errors} tried={tried} hideSap={external} />
            {external && <>
              <label className="field"><span>City</span><input value={city} onChange={(e) => { setCity(e.target.value); setServer({}); }} autoComplete="address-level2" /><Err>{tried ? errors.city : null}</Err></label>
              <label className="field"><span>College ID card</span><input type="file" accept="image/*,.pdf" onChange={(e) => { setIdDoc(e.target.files[0] || null); setServer({}); }} /><small className="field__hint">The team checks it before your account is approved.</small><Err>{tried ? errors.idDoc : null}</Err></label>
            </>}
            <PasswordField label="Password" value={pw} onChange={(e) => setPw(e.target.value)} error={tried ? errors.pw || errors.password : null} autoComplete="new-password" hint="At least 8 characters." />
            <PasswordField label="Confirm password" value={pw2} onChange={(e) => setPw2(e.target.value)} error={tried ? errors.pw2 : null} autoComplete="new-password" />
          </div>
          {API_ON && <label className="check"><input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} /> <span>I agree that Techfiesta may store these details to run my registrations.</span></label>}
          <Err>{tried ? errors.consent || errors.form : null}</Err>
          <button className="btn btn--solid btn--block" type="submit" disabled={busy}>{busy ? "Creating account…" : "Create account"}</button>
          <p className="auth__alt">Already have an account? <TLink to={`/login${q}`} className="link">Sign in</TLink></p>
          {!API_ON && <p className="auth__note">Preview build: your account is stored in this browser only until the real sign-in goes live.</p>}
        </form>
      </div>
    </div>
  );
}

/* the 6-digit code from the email; NMIMS accounts are signed in straight away, external ones wait for approval */
function VerifyStep({ email, external, password, onDone }) {
  const [code, setCode] = useState(""), [error, setError] = useState(""), [note, setNote] = useState(""), [busy, setBusy] = useState(false), [pending, setPending] = useState(false);
  const submit = async (e) => {
    e.preventDefault();
    if (!code.trim()) { setError("Enter the code from the email."); return; }
    setBusy(true);
    const r = await verifySignup(email, code);
    if (!r.ok) { setBusy(false); setError(r.error); return; }
    if (r.state !== "ACTIVE") { setBusy(false); setPending(true); return; }
    const l = await logIn(email, password);
    setBusy(false);
    if (l.ok) onDone(); else setError(l.error);
  };
  const resend = async () => { const r = await resendCode(email); setNote(r.ok ? "A new code is on its way." : r.error); setError(""); };
  return (
    <div className="page auth">
      <div className="auth__wrap">
        <header className="auth__head">
          <p className="eyebrow">One more step</p>
          <h1 className="page-title">{pending ? "Waiting for approval" : "Check your email"}</h1>
          <p className="page-lead">{pending ? "Your email is verified. The team checks your college ID and approves the account; you can sign in once it’s approved." : <>We sent a code to <b>{email}</b>. Enter it to finish creating your account.</>}</p>
        </header>
        {pending ? (
          <div className="auth__card"><TLink to="/" className="btn btn--solid btn--block">Back to the site</TLink></div>
        ) : (
          <form className="auth__card" onSubmit={submit} noValidate>
            <label className="field"><span>Verification code</span><input value={code} onChange={(e) => { setCode(e.target.value); setError(""); }} inputMode="numeric" autoComplete="one-time-code" autoFocus /></label>
            <Err>{error}</Err>
            <button className="btn btn--solid btn--block" type="submit" disabled={busy}>{busy ? "Checking…" : external ? "Verify email" : "Verify and sign in"}</button>
            <p className="auth__alt">No email? <button type="button" className="link" onClick={resend}>Send a new code</button>{note && <span role="status"> {note}</span>}</p>
          </form>
        )}
      </div>
    </div>
  );
}
