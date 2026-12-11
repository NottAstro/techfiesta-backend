/* The confirmed TechFiesta events (names and categories exactly as entered by the organising team in the backend
   seed). Nothing else is announced yet, so slots are empty and every page says "to be announced". Each event is
   hung in the museum as a paradox: `art`, `pdx` and `koan` are the gallery figure, not event facts.
   With VITE_API=1 the list is refilled from the backend (lib/live.js) and keeps these figures by slug. */
import { EVENT_INFO } from "./eventInfo.js";

export const CATEGORIES = ["Technical and Main Events", "E-Sports Events"];
const TBA = "Details for this event are announced soon.";

export const EVENTS = [
  { slug: "treasure-hunt-decode-the-unknown", title: "Treasure Hunt – Decode the Unknown", short: "Treasure Hunt", category: "Technical and Main Events", by: "Techfiesta", art: "meno", pdx: "Meno’s Paradox", koan: "How do you search for something you wouldn’t recognise?", desc: TBA, about: "", slots: [], team: null },
  { slug: "fly-race-conquer-drone-o-mania", title: "Fly Race Conquer (Drone-O-Mania)", short: "Drone-O-Mania", category: "Technical and Main Events", by: "Techfiesta", art: "twin", pdx: "The Twin Paradox", koan: "Take the fast way round and you come back younger.", desc: TBA, about: "", slots: [], team: null },
  { slug: "trade-rush-buy-sell-outsmart", title: "Trade Rush – Buy. Sell. Outsmart.", short: "Trade Rush", category: "Technical and Main Events", by: "Techfiesta", art: "dilemma", pdx: "Prisoner’s Dilemma", koan: "Cooperate and you both win. Defect and you win more. Until you don’t.", desc: TBA, about: "", slots: [], team: null },
  { slug: "keystone-flash-the-keys-escape-the-room", title: "Keystone – Flash the Keys. Escape the Room.", short: "Keystone", category: "Technical and Main Events", by: "Techfiesta", art: "catch22", pdx: "Catch-22", koan: "You need experience to get the job. You need the job to get experience.", desc: TBA, about: "", slots: [], team: null },
  { slug: "the-last-testcase-algorithmic-survival", title: "The Last Testcase – Algorithmic Survival", short: "The Last Testcase", category: "Technical and Main Events", by: "Techfiesta", art: "zeno", pdx: "Achilles & the Tortoise", koan: "Always halfway to halfway.", desc: TBA, about: "", slots: [], team: null },
  { slug: "ghost-in-the-packet-trace-exploit-capture", title: "Ghost in the Packet – Trace. Exploit. Capture.", short: "Ghost in the Packet", category: "Technical and Main Events", by: "Techfiesta", art: "liar", pdx: "The Liar Paradox", koan: "This statement is false. Now work out which one.", desc: TBA, about: "", slots: [], team: null },
  { slug: "nmshark-pitch-negotiate-dominate", title: "NMShark – Pitch. Negotiate. Dominate.", short: "NMShark", category: "Technical and Main Events", by: "Techfiesta", art: "survivor", pdx: "Survivorship Bias", koan: "You only ever hear from the ones that made it. Pitch anyway.", desc: TBA, about: "", slots: [], team: null },
  { slug: "hackathon-24-hrs", title: "Hackathon – 24 Hrs", short: "Hackathon", category: "Technical and Main Events", by: "Techfiesta", art: "theseus", pdx: "Ship of Theseus", koan: "Replace every plank mid-voyage. Is it still the same ship?", desc: TBA, about: "", slots: [], team: null },
  { slug: "valorant", title: "Valorant", short: "Valorant", category: "E-Sports Events", by: "Techfiesta", art: "dilemma", pdx: "Prisoner’s Dilemma", koan: "Cooperate and you both win. Defect and you win more. Until you don’t.", desc: TBA, about: "", slots: [], team: null },
  { slug: "minecraft-bedwars", title: "Minecraft Bedwars", short: "Minecraft Bedwars", category: "E-Sports Events", by: "Techfiesta", art: "tower", pdx: "Leaning Tower of Lire", koan: "Stack it further out than it has any right to stay up.", desc: TBA, about: "", slots: [], team: null },
  { slug: "minecraft-border-shrink-pvp", title: "Minecraft Border Shrink PVP", short: "Border Shrink PVP", category: "E-Sports Events", by: "Techfiesta", art: "zeno", pdx: "Achilles & the Tortoise", koan: "Always halfway to halfway.", desc: TBA, about: "", slots: [], team: null },
  { slug: "bgmi", title: "BGMI", short: "BGMI", category: "E-Sports Events", by: "Techfiesta", art: "survivor", pdx: "Survivorship Bias", koan: "You only ever hear from the ones that made it. Pitch anyway.", desc: TBA, about: "", slots: [], team: null },
  { slug: "fifa-solo-doubles", title: "FIFA – Solo + Doubles", short: "FIFA", category: "E-Sports Events", by: "Techfiesta", art: "twin", pdx: "The Twin Paradox", koan: "Take the fast way round and you come back younger.", desc: TBA, about: "", slots: [], team: null },
  { slug: "arvr-games", title: "ARVR Games", short: "ARVR Games", category: "E-Sports Events", by: "Techfiesta", art: "moravec", pdx: "Moravec’s Paradox", koan: "Beating a grandmaster was easy. Opening the door is the hard part.", desc: TBA, about: "", slots: [], team: null },
  { slug: "f1-racing", title: "F1 Racing", short: "F1 Racing", category: "E-Sports Events", by: "Techfiesta", art: "wheel", pdx: "Wagon-wheel Effect", koan: "Twenty-four frames a second, and the wheel still spins backwards.", desc: TBA, about: "", slots: [], team: null },
];

/* fills an event's blanks from EVENT_INFO (description, club, team, timing, places); never overwrites a value */
export function withInfo(e) {
  const x = EVENT_INFO[e.slug];
  if (!x) return e;
  const blankDesc = !e.desc || e.desc === TBA;
  return {
    ...e,
    desc: blankDesc ? x.desc : e.desc,
    by: !e.by || e.by === "Techfiesta" ? x.by || e.by || "Techfiesta" : e.by,
    team: e.team || x.team || null,
    when: e.when || x.when, capText: x.capacity,
    points: x.points, note: x.note, draft: x.source === "draft" && blankDesc,
  };
}
EVENTS.splice(0, EVENTS.length, ...EVENTS.map(withInfo));

EVENTS.forEach((e, i) => { e.index = i; e.no = String(i + 1); });

export const bySlug = (slug) => EVENTS.find((e) => e.slug === slug);

/* "13:30" → "1:30 PM" */
export function fmtTime(t) {
  if (!t) return "";
  const [h, m] = t.split(":").map(Number);
  const hh = ((h + 11) % 12) + 1;
  return `${hh}:${String(m).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`;
}
export const fmtSlot = (s) => (s.end ? `${fmtTime(s.start)} – ${fmtTime(s.end)}` : `${fmtTime(s.start)} onwards`) + (s.note ? ` · ${s.note}` : "");
/* events may have no time yet: never assume a first slot */
export const firstSlot = (e) => (e && e.slots && e.slots[0]) || null;
export const whenText = (e) => { const s = firstSlot(e); return s ? `Day ${String(s.day).padStart(2, "0")} · ${fmtSlot(s)}` : e?.when || "Date and time to be announced"; };
export const toMin = (t) => { const [h, m] = t.split(":").map(Number); return h * 60 + m; };
