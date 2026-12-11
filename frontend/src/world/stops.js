/* Where the camera stops on the home journey. Kept apart from World.js so the UI can read these
   without pulling the whole 3D engine (three.js) into every page. */
import { EVENTS } from "../data/events.js";

const N = EVENTS.length;
export const STOP = { hero: 0, trick: 1, descent: 2, ex0: 3, bottom: 3 + N, top: 4 + N };
export const STOPS = STOP.top + 1;
export const STOP_LABELS = ["The stair", "The trick", "Into the tesseract", ...EVENTS.map((e) => `Nº ${e.no} · ${e.short || e.title}`), "The far wall", "Back to the start"];
