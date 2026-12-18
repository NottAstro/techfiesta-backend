import { useState } from "react";
import { TLink } from "../lib/app.jsx";
import { API_ON } from "../lib/api.js";
import { logOut, verifySignup, resendCode, loadSession } from "../lib/auth.js";
import { Err } from "./AuthFields.jsx";

/* Only an ACTIVE participant account may register, edit a profile or request a room. In backend mode any other account
   (still verifying its email, waiting for approval, rejected, suspended, or a staff account) sees one of these cards instead. */
export const canParticipate = (user) => !API_ON || !user || (user.state === "ACTIVE" && user.role === "PARTICIPANT");

export function AccountGate({ user }) {
  const staff = user.role && user.role !== "PARTICIPANT";
  const [code, setCode] = useState(""), [error, setError] = useState(""), [note, setNote] = useState(""), [busy, setBusy] = useState(false);
  const verify = async (e) => {
    e.preventDefault();
    if (!code.trim()) { setError("Enter the code from the email."); return; }
    setBusy(true);
    const r = await verifySignup(user.email, code);
    setBusy(false);
    if (!r.ok) { setError(r.error); return; }
    await loadSession();                       // the account's new state comes back from /auth/me
  };
  const resend = async () => { const r = await resendCode(user.email); setNote(r.ok ? "A new code is on its way." : r.error); setError(""); };

  let title, lead, body = null;
  if (staff) {
    title = "This is a staff account"; lead = "Staff accounts don’t register for events. Use the Admin Portal for your work, or sign in with a participant account.";
  } else if (user.state === "PENDING_OTP") {
    title = "Verify your email"; lead = <>Enter the code we sent to <b>{user.email}</b> to finish creating your account.</>;
    body = (
      <form onSubmit={verify} noValidate>
        <label className="field"><span>Verification code</span><input value={code} onChange={(e) => { setCode(e.target.value); setError(""); }} inputMode="numeric" autoComplete="one-time-code" /></label>
        <Err>{error}</Err>
        <button className="btn btn--solid btn--block" type="submit" disabled={busy}>{busy ? "Checking…" : "Verify email"}</button>
        <p className="auth__alt">No email? <button type="button" className="link" onClick={resend}>Send a new code</button>{note && <span role="status"> {note}</span>}</p>
      </form>
    );
  } else if (user.state === "PENDING_APPROVAL") {
    title = "Waiting for approval"; lead = "Your email is verified. The team is checking your college ID. You can register once the account is approved.";
  } else if (user.state === "REJECTED") {
    title = "Account not approved"; lead = "The team couldn’t approve this account. Write to the organisers if you think this is a mistake.";
  } else {
    title = "Account not active"; lead = "This account can’t be used right now. Write to the organisers for help.";
  }
  return (
    <div className="page auth">
      <div className="auth__wrap">
        <header className="auth__head">
          <p className="eyebrow">Your account</p>
          <h1 className="page-title">{title}</h1>
          <p className="page-lead">{lead}</p>
        </header>
        <div className="auth__card">
          {body}
          <TLink to="/events" className="btn btn--ghost btn--block">Browse events</TLink>
          <button type="button" className="btn btn--ghost btn--block" onClick={logOut}>Sign out</button>
        </div>
      </div>
    </div>
  );
}
