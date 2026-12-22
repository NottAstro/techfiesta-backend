/* Backend content for the public pages. With VITE_API=1 this loads in the background after the first render,
   then swaps the built-in events, campuses, dates and FAQ for what the team entered in the Admin Portal. Pages keep
   importing EVENTS / FEST / FAQ as before: the arrays are refilled in place, so nothing else had to change.
   Every backend event is hung as a paradox: it borrows a figure (artwork, paradox name, line) from the gallery,
   matched by name where one fits. Event facts come from the backend; where a field is empty there, the details from data/eventInfo.js fill it. */
import { useSyncExternalStore } from "react";
import { API_ON, getOnce } from "./api.js";
import { EVENTS, CATEGORIES, withInfo } from "../data/events.js";
import { FEST } from "../data/fest.js";
import { FAQ } from "../data/faq.js";

export const LIVE = { on: false, sponsors: [], speakers: [] };
const GALLERY = EVENTS.map(({ slug, art, pdx, koan, short }) => ({ slug, art, pdx, koan, short }));
const plain = (md) => (md || "").replace(/\*\*|__|`|#+\s/g, "").trim();

function figureFor(ev, used) {
  const own = GALLERY.find((g) => g.slug === ev.slug);                 // the confirmed events keep their own figure
  if (own) return own;
  const words = ev.slug.split("-");
  const hit = GALLERY.find((g) => !used.has(g.slug) && words.some((w) => w.length > 3 && g.slug.includes(w)));
  const fig = hit || GALLERY.find((g) => !used.has(g.slug)) || GALLERY[used.size % GALLERY.length];
  used.add(fig.slug);
  return fig;
}

function mapEvent(ev, i, used) {
  const fig = figureFor(ev, used);
  // only show a team size the team actually entered; "SOLO" alone is the backend's default for a new event
  const team = ev.min_team_size || ev.max_team_size ? [ev.min_team_size || 1, ev.max_team_size || ev.min_team_size] : null;
  return {
    id: ev.id, slug: ev.slug, title: ev.title, short: GALLERY.find((g) => g.slug === ev.slug)?.short || ev.title.split(/\s[–-]\s/)[0], category: ev.category || "Event",
    by: ev.organising_club || "TechFiesta", art: fig.art, pdx: fig.pdx, koan: fig.koan,
    desc: plain(ev.description) || "Details for this event are announced soon.", about: "",
    slots: (ev.slots || []).filter((s) => s.day && s.start).map((s) => ({ day: s.day, start: s.start, end: s.end || null, note: [s.venue, s.note].filter(Boolean).join(" · ") || undefined })),
    team, capacity: ev.capacity, left: ev.places_remaining,
    open: ev.registration_open, cancelled: !!ev.cancelled, closes: ev.registration_closes_at, coins: ev.base_coin_reward,
    index: i, no: String(i + 1), live: true
  };
}

/* null when the event can be registered for (or when running on the built-in preview data), otherwise the label to show instead */
export function regLabel(e) {
  if (!e.live) return null;
  if (e.cancelled) return "Cancelled";
  if (e.left === 0) return "Full";
  if (!e.open) return "Registration not open yet";
  return null;
}

const fill = (arr, items) => { arr.length = 0; arr.push(...items); };

/* A tiny version store: the arrays above are refilled in place, so React is told when that has happened.
   Pages call useCatalog() to re-render; `ready` is false until the first load has finished (or failed). */
let version = 0, ready = !API_ON;
const listeners = new Set();
const notify = () => { version += 1; listeners.forEach((f) => f()); };
export const useCatalog = () => {
  const v = useSyncExternalStore((f) => { listeners.add(f); return () => listeners.delete(f); }, () => version);
  return { ready, version: v };
};

const safely = (fn) => { try { fn(); } catch (err) { console.warn("Catalog section skipped", err); } };

export async function loadCatalog() {
  if (!API_ON) return;
  try {
    const [fest, events, faq, sponsors] = await Promise.all(["/fest", "/events", "/faq", "/sponsors"].map((p) => getOnce(p).catch(() => ({ ok: false }))));
    safely(() => {
      if (!fest.ok) return;
      const f = fest.data.fest;
      if (f.campuses?.length) FEST.campuses = [...f.campuses.map((c) => c.name), "Other"];
      if (f.start) FEST.start = f.start;
      if (f.email) FEST.email = f.email;
      (f.days || []).forEach((d) => { if (d.day && d.date) FEST.dates[d.day] = d.label || new Date(d.date).toLocaleDateString("en-IN", { day: "numeric", month: "long" }); });
      FEST.provisional = f.provisional !== false;
    });
    safely(() => {
      if (!(events.ok && events.data.results?.length)) return;
      const used = new Set();
      // keep the built-in order (the home page's rooms and posters are laid out by it); new events go last
      const rank = (slug) => { const i = GALLERY.findIndex((g) => g.slug === slug); return i < 0 ? 1e9 : i; };
      const rows = [...events.data.results].sort((a, b) => rank(a.slug) - rank(b.slug));
      fill(EVENTS, rows.map((e, i) => withInfo(mapEvent(e, i, used))));
      fill(CATEGORIES, [...new Set(EVENTS.map((e) => e.category))]);
      LIVE.on = true;
    });
    safely(() => { if (faq.ok && faq.data.results?.length) fill(FAQ, faq.data.results.map((x) => ({ q: x.question, a: plain(x.answer), k: (x.keywords || []).join(" ") + " " + (x.category || "") }))); });
    safely(() => { if (sponsors.ok) LIVE.sponsors = sponsors.data.tiers || []; });
  } finally {
    ready = true;
    notify();
  }
}
