import { useEffect, useRef, useState } from "react";
import Art from "./Art.jsx";
import { finePointer, reduceMotion } from "../lib/app.jsx";

/* The paradox diagram on an event page: it plays only while it is on screen, leans toward the pointer a little,
   and a tap replays it from the start. All of it is transform/opacity, nothing that causes layout. */
export default function LiveArt({ k, caption }) {
  const box = useRef(null);
  const [live, setLive] = useState(false);
  const [round, setRound] = useState(0);

  useEffect(() => {
    const el = box.current; if (!el) return;
    const io = new IntersectionObserver(([en]) => setLive(en.isIntersecting && !document.hidden), { threshold: 0.25 });
    io.observe(el);
    let raf = 0, tx = 0, ty = 0;
    const apply = () => { raf = 0; el.style.setProperty("--tx", `${tx}px`); el.style.setProperty("--ty", `${ty}px`); };
    const move = (e) => {
      const r = el.getBoundingClientRect();
      tx = ((e.clientX - r.left) / r.width - 0.5) * 10; ty = ((e.clientY - r.top) / r.height - 0.5) * 8;
      if (!raf) raf = requestAnimationFrame(apply);
    };
    const leave = () => { tx = ty = 0; if (!raf) raf = requestAnimationFrame(apply); };
    if (finePointer && !reduceMotion) { el.addEventListener("pointermove", move); el.addEventListener("pointerleave", leave); }
    return () => { io.disconnect(); el.removeEventListener("pointermove", move); el.removeEventListener("pointerleave", leave); cancelAnimationFrame(raf); };
  }, []);

  return (
    <figure className={`evp__art ${live ? "is-live" : ""}`} ref={box}>
      <button type="button" className="evp__replay" onClick={() => setRound((n) => n + 1)} aria-label="Replay the diagram">
        <Art key={round} k={k} />
      </button>
      <figcaption>{caption} <span>· tap to replay</span></figcaption>
    </figure>
  );
}
