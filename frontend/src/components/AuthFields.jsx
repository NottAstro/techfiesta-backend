import { useState } from "react";
import { FEST } from "../data/fest.js";

export const YEARS = ["1st year", "2nd year", "3rd year", "4th year", "5th year", "Postgraduate"];
export const blankProfile = { name: "", email: "", phone: "", sap: "", campus: "", campusOther: "", program: "", year: "" };

export function Err({ children }) { return children ? <span className="field__err" role="alert">{children}</span> : null; }

/* password with a show/hide toggle */
export function PasswordField({ label = "Password", value, onChange, error, autoComplete = "current-password", hint }) {
  const [show, setShow] = useState(false);
  return (
    <label className="field">
      <span>{label}</span>
      <span className="pw">
        <input type={show ? "text" : "password"} value={value} onChange={onChange} autoComplete={autoComplete} />
        <button type="button" onClick={() => setShow((s) => !s)} aria-pressed={show}>{show ? "Hide" : "Show"}</button>
      </span>
      {hint && !error && <small className="field__hint">{hint}</small>}
      <Err>{error}</Err>
    </label>
  );
}

/* the details shared by sign up and the profile page. `tried` turns error messages on. */
export function ProfileFields({ v, set, errors, tried, lockSap, hideSap, lockEmail }) {
  const e = (k) => (tried ? errors[k] : null);
  return (
    <>
      <label className="field"><span>Full name</span><input value={v.name} onChange={set("name")} autoComplete="name" /><Err>{e("name")}</Err></label>
      {!hideSap && <label className="field"><span>SAP ID</span><input value={v.sap} onChange={set("sap")} inputMode="numeric" autoComplete="off" disabled={lockSap} placeholder="e.g. 70012345678" /><Err>{e("sap")}</Err></label>}
      <label className="field"><span>Email</span><input type="email" value={v.email} onChange={set("email")} autoComplete="email" disabled={lockEmail} /><Err>{e("email")}</Err></label>
      <label className="field"><span>Mobile</span><input type="tel" inputMode="numeric" value={v.phone} onChange={set("phone")} autoComplete="tel" placeholder="98xxxxxxxx" /><Err>{e("phone")}</Err></label>
      <label className="field"><span>Campus</span>
        <select value={v.campus} onChange={set("campus")}><option value="">Choose…</option>{FEST.campuses.map((c) => <option key={c} value={c}>{c === "Other" ? "Other college (not NMIMS)" : c}</option>)}</select>
        <Err>{e("campus")}</Err>
      </label>
      {v.campus === "Other" && (
        <label className="field"><span>College name</span><input value={v.campusOther} onChange={set("campusOther")} autoComplete="organization" placeholder="Name of your campus or college" /><Err>{e("campusOther")}</Err></label>
      )}
      <label className="field"><span>Programme <i>(optional)</i></span><input value={v.program} onChange={set("program")} placeholder="B.Tech CSE, MBA Tech…" /></label>
      <label className="field"><span>Year</span>
        <select value={v.year} onChange={set("year")}><option value="">Choose…</option>{YEARS.map((y) => <option key={y}>{y}</option>)}</select>
        <Err>{e("year")}</Err>
      </label>
    </>
  );
}
