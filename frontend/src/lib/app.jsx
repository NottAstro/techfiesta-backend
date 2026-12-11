import { createContext, useCallback, useContext, useEffect, useRef } from "react";
import { useLocation, useNavigate, useNavigationType } from "react-router-dom";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import Lenis from "lenis";

gsap.registerPlugin(ScrollTrigger);

/* ─── singletons ─── */
export const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
export const finePointer = matchMedia("(hover: hover) and (pointer: fine)").matches;

export const lenis = new Lenis({ lerp: 0.1, smoothWheel: !reduceMotion });
lenis.on("scroll", ScrollTrigger.update);
lenis.stop();

/* The 3D world is the heavy part (three.js, shaders). It is loaded only when the home page needs it, and it
   sleeps whenever another page is open — so event pages, the schedule, registration etc. never pay for it. */
export let world = null;
export const boot = { gated: false };          // true while the opening loader owns the first reveal
let booting = null;

export function bootWorld() {
  if (booting) return booting;
  booting = (async () => {
    try {
      const [{ World }] = await Promise.all([
        import("../world/World.js"),
        Promise.all([document.fonts.load("800 100px Syne"), document.fonts.load("700 100px Syne"), document.fonts.load("500 20px Manrope"), document.fonts.load("700 20px Manrope")]).catch(() => {})
      ]);
      world = new World(document.getElementById("webgl"));
      if (import.meta.env.DEV) window.__world = world;
      await world.bake();
    } catch (err) {
      console.warn("WebGL unavailable", err);
      document.documentElement.classList.add("no-webgl");
      world = null;
    }
    return world;
  })();
  return booting;
}

/* show and run the world, or hide it and stop all of its work */
export function setWorldActive(on) {
  document.documentElement.classList.toggle("world-on", !!(on && world));
  if (world) {
    world.active = !!on;
    if (on) { world.sCur = world.stopSource(); world.resize(); }
  }
}

gsap.ticker.lagSmoothing(0);
gsap.ticker.add((t) => { lenis.raf(t * 1000); if (world?.active) world.tick(); });
addEventListener("resize", () => { if (world?.active) world.resize(); ScrollTrigger.refresh(); });

/* ─── page titles ─── */
export const PAGE_NAMES = { "/": "Paradox", "/events": "Events", "/schedule": "Schedule", "/register": "Register", "/about": "About", "/contact": "Contact", "/sponsors": "Partners", "/login": "Sign in", "/signup": "Create account", "/profile": "Profile" };
export const nameFor = (path) => PAGE_NAMES[path] || (path.startsWith("/events/") ? "Event" : "Lost");

/* ─── navigation ─── */
const Ctx = createContext(null);
export const useApp = () => useContext(Ctx);

export function AppProvider({ children }) {
  const navigate = useNavigate();
  const location = useLocation();
  const navType = useNavigationType();
  const busy = useRef(false);
  const viaCurtain = useRef(false);
  const positions = useRef(new Map()); // scroll position per history entry, so Back lands where you were

  useEffect(() => {
    const key = location.key;
    const save = () => positions.current.set(key, scrollY);
    addEventListener("scroll", save, { passive: true });
    return () => removeEventListener("scroll", save);
  }, [location.key]);

  const go = useCallback((to, { curtain = true, replace = false } = {}) => {
    if (busy.current) return;
    const path = to.split("?")[0];
    if (to === location.pathname + location.search) { lenis.scrollTo(0, { duration: 1 }); return; }
    const el = document.getElementById("curtain");
    // a quick dip to black only when the 3D world is involved (it needs a moment to appear or go); other pages swap instantly
    const worldInvolved = path === "/" || location.pathname === "/";
    if (!curtain || reduceMotion || !el || !worldInvolved) { navigate(to, { replace }); return; }
    busy.current = true; viaCurtain.current = true;
    gsap.timeline({ onComplete: () => navigate(to) }).set(el, { visibility: "visible" }).fromTo(el, { opacity: 0 }, { opacity: 1, duration: 0.25, ease: "power2.out" });
  }, [location.pathname, location.search, navigate]);

  // after every route change: restore scroll (Back/Forward) or go to top, refresh scroll maths, set the title, lift the curtain
  useEffect(() => {
    const onHome = location.pathname === "/";
    const saved = navType === "POP" ? positions.current.get(location.key) : undefined;
    if (!location.pathname.startsWith("/events/")) document.title = onHome ? "Techfiesta ’26 — Paradox" : `${nameFor(location.pathname)} — Techfiesta ’26`;   // an event page names itself
    lenis.options.smoothWheel = onHome && !reduceMotion;        // the dive is smoothed; ordinary pages scroll natively
    lenis.scrollTo(0, { immediate: true, force: true });
    requestAnimationFrame(() => requestAnimationFrame(() => {
      ScrollTrigger.refresh();
      if (saved) lenis.scrollTo(saved, { immediate: true, force: true });
    }));
    if (document.documentElement.classList.contains("is-ready")) lenis.start();
    busy.current = false;
    const el = document.getElementById("curtain");
    if (!el) return;
    if (viaCurtain.current) {
      viaCurtain.current = false;
      gsap.to(el, { opacity: 0, duration: 0.35, delay: 0.12, ease: "power2.in", onComplete: () => gsap.set(el, { visibility: "hidden" }) });
    } else gsap.set(el, { visibility: "hidden", opacity: 0 });
  }, [location.key]); // eslint-disable-line react-hooks/exhaustive-deps

  /* back: previous in-app page if there is one, otherwise a sensible parent */
  const back = useCallback((fallback = "/") => {
    if ((window.history.state?.idx ?? 0) > 0) navigate(-1); else go(fallback);
  }, [navigate, go]);

  return <Ctx.Provider value={{ go, back, lenis }}>{children}</Ctx.Provider>;
}

/* Link that runs the curtain when the 3D world is involved. Modified clicks (new tab etc.) behave normally. */
export function TLink({ to, children, curtain = true, replace, onClick, ...rest }) {
  const { go } = useApp();
  return (
    <a href={to} {...rest} onClick={(e) => {
      onClick?.(e);
      if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
      e.preventDefault(); go(to, { curtain, replace: !!replace });
    }}>{children}</a>
  );
}

/* Pages used to steer the 3D camera. Only the home page has a world now, so this does nothing. */
export function useWorldMode() {}
