import Logo from "./Logo.jsx";
import { useEffect, useRef } from "react";
import gsap from "gsap";
import { world, lenis, reduceMotion, bootWorld, boot } from "../lib/app.jsx";
import { FEST } from "../data/fest.js";
import TunnelCanvas from "./TunnelCanvas.jsx";

/* First visit to the home page only: a spiral tunnel (one tiny shader, half resolution), while the 3D scene loads.
   It opens by itself. Only transform/opacity animate, so it stays smooth on weak phones. */
export default function Loader({ onDone }) {
  const root = useRef(null), bar = useRef(null);

  useEffect(() => {
    let alive = true;
    const o = { v: 0 };
    const paint = () => bar.current && (bar.current.style.transform = `scaleX(${o.v})`);
    const fill = gsap.to(o, { v: 0.9, duration: reduceMotion ? 0 : 2.4, ease: "power2.out", onUpdate: paint });
    bootWorld().then(() => {
      if (!alive) return;
      fill.kill();
      gsap.to(o, {
        v: 1, duration: 0.3, ease: "power1.out", onUpdate: paint,
        onComplete: () => {
          if (!alive) return;
          boot.gated = false;
          document.documentElement.classList.add("is-ready");
          lenis.start();
          world?.assemble({ rewind: true });                  // home opens with the rewind through the tesseract
          const el = root.current; if (!el) return;
          el.classList.add("is-out");                         // the tunnel swallows the screen as it leaves
          gsap.to(el, { opacity: 0, duration: 0.7, ease: "power2.inOut", onComplete: () => { el.style.display = "none"; } });
          onDone();
        }
      });
    });
    return () => { alive = false; fill.kill(); };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="loader" ref={root} role="status" aria-label="Loading">
      <TunnelCanvas />
      <div className="loader__foot">
        <Logo className="loader__logo" alt={`${FEST.name} ’${FEST.edition.slice(2)}`} />
        <p className="loader__tag">Every way in leads back to the start</p>
        <div className="loader__bar"><span ref={bar} /></div>
      </div>
    </div>
  );
}
