export const PORTRAITS = ["Wink", "Double Puff", "High Voltage", "Good Vibes", "Wild Card", "On Repeat", "Backbeat", "Game On", "Blue Beret", "Gearhead", "Side Step", "Violet Bloom",
  "Live Wire", "Sleight of Hand", "Shutterbug", "Sugar Rush", "Cat Eye", "Kickflip",
  "Orbit", "Home Run", "Frog Mode", "Jasmine Beat", "Amped Up", "Rain Check",
  "Beatbox", "Spark Plug", "Royal Thread", "Butterfly Effect", "Boba Break", "Roller Star"];
export const PALETTE = { bg: ["#9980c9", "#d89377", "#dbb84b", "#74b998", "#81afc9", "#ce836c", "#67bbae", "#e6c45e", "#b19bcd", "#92bed5", "#ad94c3", "#efa182"] };

const variants = (count, prefix = "variant") => Array.from({ length: count }, (_, i) => prefix + String(i + 1).padStart(2, "0"));
export const parts = {
  outfit: ["Portrait", "Tee", "Hoodie", "Varsity", "Kurta", "Overalls"],
  outfitColor: ["6557aa", "254f73", "279487", "c75552", "db9d44", "e7dfcb", "333343"],
  hair: ["none", ...variants(19, "short"), ...variants(26, "long")],
  hairColor: ["20191e", "4b2d26", "965437", "dfba75", "c9cadc", "da6596", "8464be", "348a88"],
  skinColor: ["f9dec9", "efbf96", "d99b70", "be8059", "9b6144", "784632", "563326"],
  eyes: variants(26), eyebrows: variants(15), mouth: variants(30),
  glasses: ["none", ...variants(5)], earrings: ["none", ...variants(6)],
  features: ["none", "freckles", "blush", "mustache", "birthmark"],
  backgroundColor: ["bdabed", "f4c7a9", "a3daca", "9ccae9", "f5d171", "e8a9ba", "29304d"]
};
export function sanitize(value) {
  const portrait = Number.isInteger(value?.portrait) && PORTRAITS[value.portrait] ? value.portrait : 0;
  if (value?.mode !== "custom") return { portrait, bg: portrait % PALETTE.bg.length };
  const result = { mode: "custom", portrait, bg: portrait % PALETTE.bg.length };
  for (const [key, choices] of Object.entries(parts)) {
    result[key] = choices.includes(value[key]) ? value[key] : key === "hair" ? "short12" : choices[0];
  }
  return result;
}

export function avatarFor(user) {
  if (Number.isInteger(user?.avatar?.portrait)) return sanitize(user.avatar);
  const seed = String(user?.id || "guest");
  const hash = Array.from(seed).reduce((n, char) => (31 * n + char.charCodeAt(0)) >>> 0, 0);
  return sanitize({ mode: "custom", portrait: hash % 6, hair: parts.hair[1 + hash % 45], skinColor: parts.skinColor[hash % 7] });
}

export const portraitUrl = (index, small = false) => `/avatars/portrait-${index}${small ? "-s" : ""}.webp`;
