import { useEffect, useState } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { TLink } from "../lib/app.jsx";
import { logIn, safeNext, useAuth, flash, requestReset, verifyReset, completeReset, validatePassword } from "../lib/auth.js";
import { API_ON } from "../lib/api.js";
import { PasswordField, Err } from "../components/AuthFields.jsx";

export default function Login() {
  const user = useAuth();
  const [params] = useSearchParams();
  const nav = useNavigate();
  const [id, setId] = useState(""), [pw, setPw] = useState("");
  const [error, setError] = useState(""), [busy, setBusy] = useState(false), [reset, setReset] = useState(false), [note, setNote] = useState(() => (params.get("changed") === "1" ? "Password changed. Sign in again with your new password." : ""));
  useEffect(() => { flash.passwordChanged = false; }, []);
  const next = safeNext(params, "/profile");
  const q = params.get("next") ? `?next=${encodeURIComponent(params.get("next"))}` : "";
  if (user === undefined) return <div className="page auth" aria-busy="true" />;
  if (user) return <Navigate to={next} replace />;

  if (reset) return <Reset initial={id} onBack={(msg) => { setReset(false); setNote(msg || ""); }} />;

  const submit = async (e) => {
    e.preventDefault();
    if (!id.trim() || !pw) { setError("Enter your email or SAP ID, and your password."); return; }
    setBusy(true);
    const r = await logIn(id, pw);
    setBusy(false);
    if (r.ok) nav(next, { replace: true }); else setError(r.error);
  };

  return (
    <div className="page auth">
      <div className="auth__wrap">
        <header className="auth__head">
          <p className="eyebrow">TechFiesta ’27</p>
          <h1 className="page-title">Welcome back</h1>
          <p className="page-lead">{params.get("next")?.startsWith("/register") ? "Sign in to register for events." : "Sign in to register and see your events."}</p>
        </header>
        <form className="auth__card" onSubmit={submit} noValidate>
          <label className="field"><span>Email or SAP ID</span><input value={id} onChange={(e) => { setId(e.target.value); setError(""); }} autoComplete="username" autoFocus /></label>
          <PasswordField value={pw} onChange={(e) => { setPw(e.target.value); setError(""); }} />
          {API_ON && <button type="button" className="link auth__forgot" onClick={() => setReset(true)}>Forgot password?</button>}
          <Err>{error}</Err>
          {note && <p className="prof__ok" role="status">{note}</p>}
          <button className="btn btn--solid btn--block" type="submit" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
          <p className="auth__alt">New here? <TLink to={`/signup${q}`} className="link">Create an account</TLink></p>
        </form>
      </div>
    </div>
  );
}

/* password reset: email or SAP ID → code from the email → new password */
function Reset({ initial, onBack }) {
  const [step, setStep] = useState(0), [id, setId] = useState(initial), [code, setCode] = useState(""), [token, setToken] = useState(""), [pw, setPw] = useState("");
  const [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const run = async (e) => {
    e.preventDefault(); setError("");
    if (step === 0 && !id.trim()) return setError("Enter your email or SAP ID.");
    if (step === 1 && !code.trim()) return setError("Enter the code from the email.");
    if (step === 2 && validatePassword(pw)) return setError(validatePassword(pw));
    setBusy(true);
    const r = step === 0 ? await requestReset(id.trim()) : step === 1 ? await verifyReset(id.trim(), code) : await completeReset(token, pw);
    setBusy(false);
    if (!r.ok) return setError(r.error);
    if (step === 1) setToken(r.token);
    if (step === 2) return onBack("Password changed. Sign in with the new one.");
    setStep(step + 1);
  };
  const titles = ["Reset your password", "Check your email", "Choose a new password"];
  return (
    <div className="page auth">
      <div className="auth__wrap">
        <header className="auth__head">
          <p className="eyebrow">Account</p>
          <h1 className="page-title">{titles[step]}</h1>
          <p className="page-lead">{step === 0 ? "We’ll email you a code." : step === 1 ? "If an account matches, a code is on its way. Enter it below." : "At least 8 characters."}</p>
        </header>
        <form className="auth__card" onSubmit={run} noValidate>
          {step === 0 && <label className="field"><span>Email or SAP ID</span><input value={id} onChange={(e) => setId(e.target.value)} autoComplete="username" autoFocus /></label>}
          {step === 1 && <label className="field"><span>Code</span><input value={code} onChange={(e) => setCode(e.target.value)} inputMode="numeric" autoComplete="one-time-code" autoFocus /></label>}
          {step === 2 && <PasswordField label="New password" value={pw} onChange={(e) => setPw(e.target.value)} autoComplete="new-password" />}
          <Err>{error}</Err>
          <button className="btn btn--solid btn--block" type="submit" disabled={busy}>{busy ? "One moment…" : step === 2 ? "Save password" : "Continue"}</button>
          <p className="auth__alt"><button type="button" className="link" onClick={() => onBack()}>Back to sign in</button></p>
        </form>
      </div>
    </div>
  );
}
