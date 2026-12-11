import { createAvatar } from "@dicebear/core";
import * as adventurer from "@dicebear/adventurer";
import { parts, sanitize } from "./avatar.js";
import { dressedPortrait } from "./outfit.js";

/* Kept apart from Avatar.jsx so the DiceBear library is only downloaded when a built-from-parts avatar is drawn. */
export function customSource(input) {
  const a = sanitize(input);
  const options = { seed: "Techfiesta", size: 512 };
  for (const key of Object.keys(parts)) {
    if (key !== "outfit" && key !== "outfitColor" && a[key] !== "none") options[key] = [a[key]];
  }
  for (const key of ["glasses", "earrings", "features", "hair"]) {
    options[key + "Probability"] = a[key] === "none" ? 0 : 100;
  }
  if (a.outfit !== "Portrait") {
    delete options.backgroundColor;
    const head = createAvatar(adventurer, options).toString().replace(/<svg[^>]*>/, '<svg width="762" height="762" viewBox="0 0 762 762" fill="none">');
    return "data:image/svg+xml;charset=utf-8," + encodeURIComponent(dressedPortrait(head, a));
  }
  return createAvatar(adventurer, options).toDataUri();
}
