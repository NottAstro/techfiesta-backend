import { useSyncExternalStore } from "react";
import { sanitize } from "./avatar.js";
import { API_ON, api } from "./api.js";

/* Sign-in for the front end only. Accounts live in this browser's localStorage, so it is a stand-in for the real backend:
   every function here is async and returns { ok, error, field } so swapping in real API calls later changes this file only.
   Passwords are salted and hashed (SHA-256) before being stored; that is a placeholder, not real account security. */
const USERS = "tf-users", SESSION = "tf-session", PASSES = "tf-passes";
const read = (k, d) => { try { return JSON.parse(localStorage.getItem(k) || "null") ?? d; } catch { return d; } };
const write = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* storage off: the session lasts for this visit only */ } };

let users = read(USERS, []);
let sessionId = read(SESSION, null);
let snapshot = users.find((u) => u.id === sessionId) || null;
const subs = new Set();
const publish = () => { snapshot = users.find((u) => u.id === sessionId) || null; subs.forEach((f) => f()); };
const publicUser = ({ pw, salt, ...u }) => u;
let view = API_ON ? undefined : snapshot && publicUser(snapshot);
const refresh = () => { if (API_ON) return; publish(); view = snapshot && publicUser(snapshot); subs.forEach((f) => f()); };

/* ─── backend mode: the account comes from GET /api/auth/me; avatar and passes stay in this browser ─── */
const YEAR_CODES = ["1", "2", "3", "4", "5", "PG"], YEAR_LABELS = ["1st year", "2nd year", "3rd year", "4th year", "5th year", "Postgraduate"];
export const yearCode = (label) => YEAR_CODES[YEAR_LABELS.indexOf(label)] || label;
const yearLabel = (code) => YEAR_LABELS[YEAR_CODES.indexOf(code)] || code || "";
const AVATARS = "tf-avatars";
function fromAccount(a) {
  if (!a) return null;
  const external = a.participant_type === "EXTERNAL";
  return {
    id: a.unique_user_id, uid: a.unique_user_id, role: a.role, state: a.state, type: a.participant_type,
    name: a.name || "", email: a.email || "", phone: a.phone || "", sap: a.sap || "",
    campus: external ? "Other" : a.campus || "", campusOther: external ? [a.institution, a.city].filter(Boolean).join(", ") : "",
    program: a.program || "", year: yearLabel(a.year), avatar: read(AVATARS, {})[a.unique_user_id]
  };
}
function setAccount(a) { view = fromAccount(a); subs.forEach((f) => f()); }
export async function loadSession() {
  const r = await api("/auth/me");
  setAccount(r.ok ? r.data.account : null);
}
if (API_ON) loadSession();
const fail = (r) => ({ ok: false, error: r.error, field: r.field, code: r.code });

/* undefined while the backend is still answering, null when signed out */
export const useAuth = () => useSyncExternalStore((f) => { subs.add(f); return () => subs.delete(f); }, () => view);
export const getUser = () => view;

async function hash(pw, salt) {
  const data = new TextEncoder().encode(salt + pw);
  if (globalThis.crypto?.subtle) return [...new Uint8Array(await crypto.subtle.digest("SHA-256", data))].map((b) => b.toString(16).padStart(2, "0")).join("");
  let h = 2166136261; for (const b of data) { h ^= b; h = Math.imul(h, 16777619); } return String(h >>> 0);   // plain-http fallback
}
const newSalt = () => Array.from(crypto.getRandomValues(new Uint8Array(8)), (b) => b.toString(16).padStart(2, "0")).join("");

/* ─── validation shared by sign up and profile ─── */
export const campusOf = (u) => (u.campus === "Other" ? u.campusOther || "Other" : u.campus);
export function validateProfile(v) {
  const e = {};
  if (v.name.trim().length < 2) e.name = "Your full name, please.";
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(v.email.trim())) e.email = "That email doesn’t look right.";
  if (!/^[6-9]\d{9}$/.test(v.phone.replace(/\D/g, "").slice(-10))) e.phone = "A 10-digit Indian mobile number.";
  if (!/^\d{8,12}$/.test(v.sap.trim())) e.sap = "Your SAP ID: 8 to 12 digits, numbers only.";
  if (!v.campus) e.campus = "Which campus are you from?";
  if (v.campus === "Other" && v.campusOther.trim().length < 2) e.campusOther = "Tell us which campus or college.";
  if (!v.year) e.year = "Pick your year.";
  return e;
}
export const validatePassword = (pw) => (pw.length < 8 ? "At least 8 characters." : null);

const clean = (v) => ({ name: v.name.trim(), email: v.email.trim().toLowerCase(), phone: v.phone.replace(/\D/g, "").slice(-10), sap: v.sap.trim(), campus: v.campus, campusOther: v.campus === "Other" ? v.campusOther.trim() : "", program: (v.program || "").trim(), year: v.year });
const taken = (v, selfId) => {
  const c = clean(v);
  if (users.some((u) => u.id !== selfId && u.email === c.email)) return { field: "email", error: "An account with this email already exists." };
  if (users.some((u) => u.id !== selfId && u.sap === c.sap)) return { field: "sap", error: "That SAP ID already has an account." };
  return null;
};

/* ─── actions ─── */
export async function signUp(v, password, extra = {}) {
  if (API_ON) {
    const c = clean(v);
    if (c.campus === "Other") {
      const f = new FormData();
      Object.entries({ name: c.name, email: c.email, phone: c.phone, institution: c.campusOther, city: extra.city || "", year: yearCode(c.year), program: c.program, password, consent: "true" }).forEach(([k, x]) => f.append(k, x));
      if (extra.idDoc) f.append("id_document", extra.idDoc);
      const r = await api("/auth/signup/external", { method: "POST", form: f });
      if (!r.ok) return fail({ ...r, field: { institution: "campusOther", id_document: "idDoc" }[r.field] || r.field });
      return { ok: true, verify: true, external: true, email: c.email };
    }
    const r = await api("/auth/signup/nmims", { method: "POST", body: { ...c, campusOther: undefined, year: yearCode(c.year), password, consent: true } });
    return r.ok ? { ok: true, verify: true, email: c.email } : fail(r);
  }
  const t = taken(v); if (t) return { ok: false, ...t };
  const salt = newSalt();
  const user = { id: "u" + Date.now().toString(36) + Math.random().toString(36).slice(2, 5), ...clean(v), salt, pw: await hash(password, salt), createdAt: Date.now() };
  users = [...users, user]; sessionId = user.id; write(USERS, users); write(SESSION, sessionId); refresh();
  return { ok: true };
}

export async function verifySignup(email, otp) {
  const r = await api("/auth/otp/verify", { method: "POST", body: { email, otp: otp.trim() } });
  return r.ok ? { ok: true, state: r.data.account.state, uid: r.data.account.unique_user_id } : fail(r);
}
export async function resendCode(email) {
  const r = await api("/auth/otp/resend", { method: "POST", body: { email } });
  return r.ok ? { ok: true } : fail(r);
}
export async function requestReset(id) { const r = await api("/auth/password/reset/request", { method: "POST", body: { id } }); return r.ok ? { ok: true } : fail(r); }
export async function verifyReset(id, otp) { const r = await api("/auth/password/reset/verify", { method: "POST", body: { id, otp: otp.trim() } }); return r.ok ? { ok: true, token: r.data.reset_token } : fail(r); }
export async function completeReset(token, pw) { const r = await api("/auth/password/reset/complete", { method: "POST", body: { reset_token: token, new_password: pw, new_password_confirm: pw } }); return r.ok ? { ok: true } : fail(r); }

export async function logIn(id, password) {
  if (API_ON) {
    const r = await api("/auth/login", { method: "POST", body: { id: id.trim(), password } });
    if (!r.ok) return fail(r);
    setAccount(r.data.account);
    return { ok: true };
  }
  const key = id.trim().toLowerCase();
  const u = users.find((x) => x.email === key || x.sap === key);
  if (!u || (await hash(password, u.salt)) !== u.pw) return { ok: false, field: "password", error: "That email, SAP ID or password isn’t right." };
  sessionId = u.id; write(SESSION, sessionId); refresh();
  return { ok: true };
}

export async function logOut() {
  if (API_ON) { await api("/auth/logout", { method: "POST" }); setAccount(null); return; }
  sessionId = null; write(SESSION, null); refresh(); }

export async function updateProfile(v) {
  if (API_ON) {
    const c = clean(v), me = view || {};
    const body = {};
    for (const k of ["name", "phone", "program", "year", "campus"]) if (c[k] !== me[k]) body[k] = k === "year" ? yearCode(c[k]) : c[k];
    if (me.type === "EXTERNAL") delete body.campus;
    if (!Object.keys(body).length) return { ok: true };
    const r = await api("/auth/profile", { method: "PATCH", body });
    if (!r.ok) return fail(r);
    setAccount(r.data.account);
    return { ok: true };
  }
  const me = users.find((u) => u.id === sessionId); if (!me) return { ok: false, error: "Not signed in." };
  const t = taken(v, me.id); if (t) return { ok: false, ...t };
  users = users.map((u) => (u.id === me.id ? { ...u, ...clean(v) } : u)); write(USERS, users); refresh();
  return { ok: true };
}

export function updateAvatar(cfg) {
  if (API_ON) {
    if (!view) return { ok: false, error: "Not signed in." };
    const all = read(AVATARS, {}); all[view.id] = sanitize(cfg); write(AVATARS, all);
    view = { ...view, avatar: all[view.id] }; subs.forEach((f) => f());
    return { ok: true };
  }
  const me = users.find((u) => u.id === sessionId); if (!me) return { ok: false, error: "Not signed in." };
  const avatar = sanitize(cfg);
  users = users.map((u) => (u.id === me.id ? { ...u, avatar } : u)); write(USERS, users); refresh();
  return { ok: true };
}

/* set when a password change signed this browser out, so the redirect to /login can say why */
export const flash = { passwordChanged: false };

export async function changePassword(current, next) {
  if (API_ON) {
    const r = await api("/auth/password/change", { method: "POST", body: { current, next } });
    // the backend ends every session of this account on success: forget the local account so the page routes to sign-in
    if (r.ok) { flash.passwordChanged = true; setAccount(null); return { ok: true, signedOut: true }; }
    return fail({ ...r, field: r.field === "next" ? "next" : "current" });
  }
  const me = users.find((u) => u.id === sessionId); if (!me) return { ok: false, error: "Not signed in." };
  if ((await hash(current, me.salt)) !== me.pw) return { ok: false, field: "current", error: "That isn’t your current password." };
  const salt = newSalt(); const pw = await hash(next, salt);
  users = users.map((u) => (u.id === me.id ? { ...u, salt, pw } : u)); write(USERS, users); refresh();
  return { ok: true };
}

/* registration passes, kept per account */
export const getPasses = (userId) => (API_ON ? [] : read(PASSES, {})[userId] || []);   // preview passes are never shown next to a real account
export function addPass(userId, pass) { if (API_ON) return; const all = read(PASSES, {}); all[userId] = [pass, ...(all[userId] || [])]; write(PASSES, all); }

/* only follow ?next= to a path inside this site */
export const safeNext = (params, fallback = "/events") => { const n = params.get("next") || ""; return n.startsWith("/") && !n.startsWith("//") ? n : fallback; };
