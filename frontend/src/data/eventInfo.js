/* Event details for the public pages, keyed by slug.
   source "deck": copied from the organising team's "Tech Fiesta '27" deck (all of it marked tentative there).
   source "draft": the deck lists only the name, so the description was written for the site; it states no format
   or team size, and should be replaced when the team publishes the real details.
   Backend content wins: lib/live.js uses these only where the Admin Portal has nothing for that field. */
export const EVENT_INFO = {
  "treasure-hunt-decode-the-unknown": {
    source: "deck",
    desc: "A thrilling campus adventure where teams solve riddles, decode clues, and complete challenges to find the hidden treasure using teamwork, logic, and quick thinking.",
    when: "18 February 2027 · 4 hours",
    team: [3, 4], capacity: "30 teams",
  },
  "trade-rush-buy-sell-outsmart": {
    source: "deck",
    by: "The Finance Club",
    desc: "Trade Rush is a stock market simulation where participants trade shares among themselves, just like in a real market. With limited shares available, values move with every buy and sell, creating a dynamic market that tests your strategy and decision-making.",
    when: "One day · 9:00 AM – 3:00 PM",
    points: [
      "Analyse market movements and swings",
      "Make quick, strategic trading decisions",
      "Use smart strategies to stay ahead of the market",
      "Learn how stock markets and trading really work",
      "Compete to become the market champion",
    ],
    note: "Organised by The Finance Club with the Techfiesta team.",
  },
  "fly-race-conquer-drone-o-mania": {
    source: "deck",
    desc: "Drone-O-Mania is a one-day drone racing competition that tests your speed, precision, control and piloting skills. Pilots race their own drones on a set course.",
    when: "One day · about 6–8 hours",
    points: [
      "Three rounds of racing",
      "Finish the course in the shortest time while following the rules",
      "Winners decided on performance, completion time and the committee’s criteria",
    ],
    note: "Rules, round formats, timings and evaluation criteria may change at the organising committee’s discretion.",
  },
  "keystone-flash-the-keys-escape-the-room": {
    source: "deck",
    by: "App Development Club",
    desc: "Program a real keyboard’s firmware using Zephyr-based ZMK or QMK. Build layers, combos and macros, hide a secret key sequence, then flash it and escape a locked room using only your keys.",
    when: "3 hours",
    points: ["Swap boards with a rival team and crack their firmware too"],
  },
  "the-last-testcase-algorithmic-survival": {
    source: "deck",
    by: "Coding Club",
    desc: "A fast-paced competitive programming challenge where every second counts. Solve progressively harder algorithmic problems, optimise your solutions, and climb a live leaderboard to claim the top spot.",
    when: "3 hours",
  },
  "ghost-in-the-packet-trace-exploit-capture": {
    source: "deck",
    by: "Coding Club",
    desc: "A Capture the Flag (CTF) competition in digital investigation. Tackle challenges in reverse engineering, cryptography, digital forensics, OSINT and Linux to uncover hidden flags, earn points and top the leaderboard.",
    when: "3 hours",
  },
  "nmshark-pitch-negotiate-dominate": {
    source: "deck",
    by: "SOBUS",
    desc: "A real-time, Shark Tank-inspired business, finance and technology event. Teams pitch their ideas to real investors, defend their financial projections and validate estimates on a live financial dashboard, then handle surprise business challenges under time pressure.",
    when: "18–19 February 2027 · 10:00 AM – 1:00 PM",
    points: ["Entrepreneurial thinking", "Financial analysis", "Negotiation", "Decision-making under pressure"],
  },
  "hackathon-24-hrs": {
    source: "draft",
    desc: "Twenty-four hours to take an idea from a blank screen to a working demo. Form a team, pick a problem worth solving, and build through the night, then show what you made.",
    when: "24 hours",
  },
  valorant: {
    source: "draft",
    desc: "Tactical 5v5 shooting where aim matters, but calls, timing and teamwork win rounds. Bring your squad and play it out on the big screen.",
  },
  "minecraft-bedwars": {
    source: "draft",
    desc: "Guard your bed, gather resources and break into your rivals’ bases. The last team with a bed standing takes it.",
  },
  "minecraft-border-shrink-pvp": {
    source: "draft",
    desc: "A Minecraft PvP battle where the world border keeps closing in. Gear up fast, fight smart, and be the last player inside the shrinking ring.",
  },
  bgmi: {
    source: "draft",
    desc: "Drop in, loot up and outlast every other squad. A battle royale where positioning and teamwork matter as much as aim.",
  },
  "fifa-solo-doubles": {
    source: "draft",
    desc: "Football on the console, in solo and doubles. Pick your side, read the game and finish your chances.",
  },
  "arvr-games": {
    source: "draft",
    desc: "Step into augmented and virtual reality and play games that put you inside the action.",
  },
  "f1-racing": {
    source: "draft",
    desc: "Take the wheel in a Formula 1 racing game and chase the fastest lap. Clean lines, late braking, no excuses.",
  },
}
