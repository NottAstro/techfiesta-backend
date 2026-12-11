import { FEST } from "./fest.js";

/* Shared by the Contact page and the "Have a question?" assistant. */
export const FAQ = [
  { q: "Who can take part?", a: "Students from every NMIMS campus — Techfiesta is inter-NMIMS this year. Some events may have their own limits; they’re listed on each event’s page.", k: "eligible participate who can join campus students" },
  { q: "When is Techfiesta?", a: "The dates for this edition are announced soon. The schedule page fills in as event timings are confirmed.", k: "date when days time schedule" },
  { q: "Can I enter more than one event?", a: "Yes, as long as the timings don’t clash. The schedule shows everything hour by hour, so you can check before you register.", k: "multiple many more than one clash" },
  { q: "Do I need a team?", a: "Depends on the event. Team sizes are announced with each event’s details. For team events, the team leader registers for everyone.", k: "team size squad members solo valorant bgmi fifa" },
  { q: "Where is it?", a: `${FEST.host}, ${FEST.city}.`, k: "where venue location place address shirpur" },
  { q: "Will accommodation be arranged for other campuses?", a: "Travel and stay details for visiting campuses are shared along with registration.", k: "stay accommodation hostel travel room" },
  { q: "What should I bring?", a: "Your college ID. Anything else an event needs is listed on its page once details are out.", k: "bring carry laptop id phone" },
  { q: "How do I sponsor Techfiesta?", a: `Write to ${FEST.email} with “Sponsorship” in the subject, or see the Sponsors page for the partnership tiers.`, k: "sponsor partner brand company deck" },
  { q: "Is there a hackathon?", a: "Yes, a 24-hour hackathon. Its date and details are announced soon.", k: "hackathon code vyuh coding 24" }
];

export function answer(query) {
  const words = query.toLowerCase().split(/\W+/).filter((w) => w.length > 2);
  if (!words.length) return [];
  return FAQ.map((f) => ({ f, score: words.reduce((s, w) => s + ((f.q + " " + f.k).toLowerCase().includes(w) ? 2 : f.a.toLowerCase().includes(w) ? 1 : 0), 0) }))
    .filter((x) => x.score > 0).sort((a, b) => b.score - a.score).slice(0, 3).map((x) => x.f);
}
