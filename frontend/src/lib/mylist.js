import { useSyncExternalStore } from "react";
import { EVENTS, toMin } from "../data/events.js";

/* The visitor's saved events, kept in localStorage. Pure client state: no account needed. */
const KEY = "tf-mylist";
let list = (() => { try { return JSON.parse(localStorage.getItem(KEY) || "[]").filter((s) => EVENTS.some((e) => e.slug === s)); } catch { return []; } })();
const subs = new Set();
const emit = () => { try { localStorage.setItem(KEY, JSON.stringify(list)); } catch { /* storage off: list lasts for this visit */ } subs.forEach((f) => f()); };

export const useMyList = () => useSyncExternalStore((f) => { subs.add(f); return () => subs.delete(f); }, () => list);
export const toggleSaved = (slug) => { list = list.includes(slug) ? list.filter((s) => s !== slug) : [...list, slug]; emit(); };
export const clearSaved = () => { list = []; emit(); };

/* pairs of saved events whose timings overlap on the same day (an event with no end time is assumed to run 3 hours) */
export function clashes(slugs) {
  const slots = slugs.flatMap((s) => (EVENTS.find((e) => e.slug === s)?.slots || []).map((t) => ({ s, day: t.day, a: toMin(t.start), b: t.end ? toMin(t.end) : toMin(t.start) + 180 })));
  const out = new Set();
  slots.forEach((x, i) => slots.slice(i + 1).forEach((y) => { if (x.s !== y.s && x.day === y.day && x.a < y.b && y.a < x.b) { out.add(x.s); out.add(y.s); } }));
  return out;
}
