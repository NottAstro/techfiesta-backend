import { useEffect, useRef, useState } from "react";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { TLink, world, reduceMotion, lenis } from "../lib/app.jsx";
import { STOP } from "../world/stops.js";
import { EVENTS, fmtSlot } from "../data/events.js";
import { FEST, dayLabel } from "../data/fest.js";
import Countdown from "../components/Countdown.jsx";
import Rooms from "../components/Rooms.jsx";
import { pad2 } from "../components/misc.jsx";

const smooth = (x) => x * x * (3 - 2 * x);
const clamp = (v) => Math.min(1, Math.max(0, v));

export default function Home({ ready }) {
  const root = useRef(null);

  /* scroll position → camera stop */
  useEffect(() => {
    if (!world) return;
    let anchors = [];
    const measure = () => { if (!root.current) return;
      anchors = [...root.current.querySelectorAll("[data-stop]")].map((el) => ({
        stop: +el.dataset.stop,
        y: Math.max(0, el.getBoundingClientRect().top + scrollY + el.offsetHeight / 2 - innerHeight / 2)
      })).sort((a, b) => a.y - b.y);
    };
    world.stopSource = () => {
      const y = scrollY;
      if (!anchors.length || y <= anchors[0].y) return 0;
      for (let k = 0; k < anchors.length - 1; k++) {
        const A = anchors[k], B = anchors[k + 1];
        if (y < B.y) return A.stop + (B.stop - A.stop) * smooth(clamp((y - A.y) / (B.y - A.y)));
      }
      return anchors[anchors.length - 1].stop;
    };
    world.setMode({ type: "journey" });
    measure();
    const ro = new ResizeObserver(measure); ro.observe(root.current);
    document.fonts?.ready.then(measure);
    return () => { ro.disconnect(); world.stopSource = () => world.sCur; };
  }, []);

  /* opening rewind: hold the page still, caption it, let any input skip it */
  const [rewinding, setRewinding] = useState(false);
  useEffect(() => {
    if (!world) return;
    const off = world.on("rewind", (on) => { setRewinding(on); on ? lenis.stop() : lenis.start(); });
    const skip = () => world.skipRewind();
    addEventListener("wheel", skip, { passive: true }); addEventListener("pointerdown", skip); addEventListener("keydown", skip); addEventListener("touchstart", skip, { passive: true });
    return () => { off(); removeEventListener("wheel", skip); removeEventListener("pointerdown", skip); removeEventListener("keydown", skip); removeEventListener("touchstart", skip); };
  }, []);

  /* clicking a painting opens that event's own page in a new tab */
  useEffect(() => {
    if (!world) return;
    return world.on("click", (i) => window.open(`/events/${EVENTS[i].slug}`, "_blank", "noopener"));
  }, []);

  /* hold to take the triangle apart */
  useEffect(() => {
    const down = (e) => {
      if (!world || world.sCur > 0.6 || e.target.closest?.("a,button,[data-ui]")) return;
      world.breakApart(true);
    };
    const up = () => { if (world && world.broken > 0.01) world.breakApart(false); };
    addEventListener("pointerdown", down); addEventListener("pointerup", up);
    return () => { removeEventListener("pointerdown", down); removeEventListener("pointerup", up); };
  }, []);

  /* overlay motion */
  useEffect(() => {
    if (!ready) return;
    const ctx = gsap.context(() => {
      // premise words light up as you read; with reduced motion they are simply lit
      const words = root.current.querySelectorAll(".premise__text .w");
      if (reduceMotion) gsap.set(words, { opacity: 1 });
      else gsap.to(words, { opacity: 1, ease: "none", stagger: 0.1, duration: 0.5, scrollTrigger: { trigger: ".premise__text", start: "top 80%", end: "bottom 45%", scrub: true } });
      const float = (el, trigger) => gsap.timeline({ scrollTrigger: { trigger, start: "top bottom", end: "bottom top", scrub: true } })
        .fromTo(el, { y: 90, opacity: 0 }, { y: 0, opacity: 1, ease: "none", duration: 0.32 })
        .to(el, { y: 0, opacity: 1, duration: 0.36 })
        .to(el, { y: -90, opacity: 0, ease: "none", duration: 0.32 });
      if (!reduceMotion) {
        root.current.querySelectorAll(".s-ex").forEach((s) => float(s.querySelector(".placard"), s));
        float(".dive__title", ".s-dive");
        float(".bottom__text", ".s-bottom");
        gsap.fromTo(".s-hero .hero__ui", { opacity: 1 }, { opacity: 0, ease: "none", scrollTrigger: { trigger: ".s-hero", start: "top top", end: "bottom 40%", scrub: true } });
        gsap.from(".s-hero .hero__ui > *", { y: 24, opacity: 0, duration: 1.1, ease: "expo.out", stagger: 0.1, delay: 1.6 });
      }
      root.current.querySelectorAll(".n").forEach((el) => {
        const to = +el.dataset.count, o = { v: 0 };
        if (reduceMotion) { el.textContent = to; return; }
        ScrollTrigger.create({ trigger: el, start: "top 85%", once: true, onEnter: () => gsap.to(o, { v: to, duration: 1.8, ease: "power3.out", onUpdate: () => (el.textContent = Math.round(o.v)) }) });
      });
            gsap.from(".end__title, .end__cta, .end__sub", { y: 60, opacity: 0, stagger: 0.1, duration: 1.2, ease: "expo.out", scrollTrigger: { trigger: ".s-end", start: "top 35%", once: true } });
    }, root);
    ScrollTrigger.refresh();
    return () => ctx.revert();
  }, [ready]);

  const premise = "It only works from one angle. Walk around it and the staircase that climbs forever is thirty-two ordinary blocks. That is the whole fest. It was Ambiora. Now it is";

  return (
    <div className={`home ${rewinding ? "is-rewinding" : ""}`} ref={root}>
      <div className="rewind-cap mono" aria-live="polite">{rewinding && <><span className="rewind-cap__dot" />Rewinding through the tesseract <em>· click to skip</em></>}</div>
      {/* 0 · hero */}
      <section className="s s-hero" data-stop="0">
        <div className="hero__ui">
          <div className="hero__bottom">
            <div className="hero__left">
              <h1 className="sr">{FEST.name} {FEST.edition} — {FEST.theme}</h1>
              <p className="hero__tag">{FEST.tagline}</p>
              <div className="hero__cta">
                <TLink to="/events" className="btn btn--solid">Explore events <i>→</i></TLink>
                <TLink to="/register" className="btn btn--ghost">Register</TLink>
              </div>
            </div>
            <div className="hero__right">
              <Countdown compact />
            </div>
          </div>
        </div>
      </section>

      {/* 1 · the trick */}
      <section className="s s-premise" id="premise" data-stop="1">
        <div className="premise__col">
          <p className="mono eyebrow">About the theme</p>
          <p className="premise__text">
            {premise.split(" ").map((w, i) => <span className="w" key={i}>{w} </span>)}
            <em className="w">{FEST.name}.</em>
          </p>
        </div>
      </section>


      {/* into the tesseract */}
      <section className="s s-dive" data-stop={STOP.descent}>
        <p className="mono eyebrow">The events</p>
        <h2 className="dive__title"><span>{EVENTS.length} events.</span><span>Scroll to walk</span><span>through them.</span></h2>
      </section>

      {/* the rooms: pinned panel, camera walks the corridor */}
      <Rooms />

      {/* bottom */}
      <section className="s s-bottom" data-stop={STOP.bottom}>
        <p className="mono eyebrow">Techfiesta in numbers</p>
        <p className="bottom__text">
          <span className="n" data-count="3">0</span> days, <span className="n" data-count="15">0</span> events, <span className="n" data-count="7">0</span> clubs and a <span className="n" data-count="24">0</span>-hour hackathon.
        </p>
      </section>

      {/* plan your visit — a solid slab over the world */}
      <section className="plan" data-ui>
        <div className="plan__head">
          <p className="mono eyebrow">Plan your visit</p>
          <h2>Plan your three days</h2>
          <Countdown />
        </div>
        <ul className="plan__list">
          <li><TLink to="/events"><b>All events</b><span>Every event, with timings and how to join</span><i aria-hidden="true">→</i></TLink></li>
          <li><TLink to="/schedule"><b>Schedule</b><span>Three days, hour by hour</span><i aria-hidden="true">→</i></TLink></li>
          <li><TLink to="/register"><b>Register</b><span>One form for every event</span><i aria-hidden="true">→</i></TLink></li>
        </ul>
      </section>

      {/* top */}
      <section className="s s-end" data-stop={STOP.top}>
        <h2 className="end__title">Ready to register?</h2>
        {/* the reveal moves the wrapper; the button's own transform belongs to the magnetic hover */}
        <div className="end__cta"><TLink to="/register" className="btn btn--solid btn--xl mono" data-cursor="Go">Register for {FEST.name} ’{FEST.edition.slice(2)} <i>→</i></TLink></div>
        <p className="end__sub">For team events, only the team leader registers for everyone.</p>
      </section>
    </div>
  );
}
