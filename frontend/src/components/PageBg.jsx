import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { bySlug } from "../data/events.js";

/* Faded photo behind every page except Home (which has the 3D scene). Photos: Unsplash, see Footer credit.
   The layer stays invisible until its image has downloaded, then fades in, so nothing ever pops or shows half-loaded. */
const BY_PATH = { "/events": "stage", "/schedule": "beams", "/register": "arrows", "/about": "optic", "/contact": "circuit", "/sponsors": "keys", "/login": "login", "/signup": "signup", "/profile": "profile" };
const BY_CAT = { Hackathon: "code", Gaming: "game", Workshop: "robot", Competition: "stair" };
const small = () => matchMedia("(max-width: 899px)").matches;

export default function PageBg() {
  const { pathname, search } = useLocation();
  const slug = pathname.startsWith("/events/") ? pathname.split("/")[2] : null;
  const editingAvatar = pathname === "/profile" && new URLSearchParams(search).get("tab") === "avatar";
  const name = pathname === "/" || editingAvatar ? null : slug ? BY_CAT[bySlug(slug)?.category] || "stage" : BY_PATH[pathname] || "stage";
  const [on, setOn] = useState(null);                 // the name whose image has finished loading
  useEffect(() => {
    if (!name) return;
    const img = new Image();
    img.onload = img.onerror = () => setOn(name);
    img.src = `/bg/${name}-${small() ? "sm" : "lg"}.webp`;
  }, [name]);
  if (!name) return null;
  return <div className={`pagebg ${on === name ? "is-on" : ""}`} aria-hidden="true" key={name}
    style={{ "--bg-lg": `url(/bg/${name}-lg.webp)`, "--bg-sm": `url(/bg/${name}-sm.webp)` }} />;
}
