import { useEffect, useLayoutEffect, useRef, useState } from "react";
import gsap from "gsap";
import { TLink, useWorldMode, reduceMotion } from "../lib/app.jsx";
import { EVENTS, fmtSlot, toMin } from "../data/events.js";
import { FEST, dayLabel } from "../data/fest.js";
import { SplitTitle, pad2 } from "../components/misc.jsx";
import { useCatalog } from "../lib/live.js";

const START = 10 * 60, END = 18 * 60, SPAN = END - START;
const HOURS = Array.from({ length: (END - START) / 60 + 1 }, (_, i) => 10 + i);
const DAYS = [1, 2, 3];
const rowsFor = (day) => EVENTS.flatMap((e) => e.slots.filter((s) => s.day === day).map((s) => ({ e, s }))).sort((a, b) => toMin(a.s.start) - toMin(b.s.start));

/* until the team enters timings, the page says so and lists the confirmed events */
export default function Schedule() {
  useCatalog();   // re-render when the backend catalog arrives
  return EVENTS.some((e) => e.slots.length) ? <Timetable /> : <ScheduleTBA />;
}

function ScheduleTBA() {
  useWorldMode({ type: "ambient", place: "pit", label: "The pit" });
  return (
    <div className="page schedule">
      <header className="page-head">
        <p className="mono eyebrow">Schedule</p>
        <SplitTitle text="The schedule is announced soon" className="page-title" />
        <p className="page-lead">Dates and timings appear here as soon as the team confirms them. These {EVENTS.length} events are confirmed so far.</p>
      </header>
      <ul className="sched-tba">
        {EVENTS.map((e) => (
          <li key={e.slug}><a href={`/events/${e.slug}`} target="_blank" rel="noopener"><b>{e.short || e.title}</b><span>{e.category}{e.when ? ` · ${e.when}` : ""}</span></a></li>
        ))}
      </ul>
    </div>
  );
}

function Timetable() {
  useWorldMode({ type: "ambient", place: "pit", label: "The pit" });
  const [day, setDay] = useState(1);
  const [view, setView] = useState(() => (innerWidth < 900 ? "list" : "timeline"));
  const tabs = useRef(null), ind = useRef(null), body = useRef(null), strip = useRef(null);
  const dayRef = useRef(day), lock = useRef(0);
  dayRef.current = day;

  const rows = rowsFor(day);

  // the timeline holds all three days side by side; scrolling it sideways moves between them
  const panelLeft = (d) => strip.current?.children[d - 1]?.offsetLeft ?? 0;
  const goDay = (d, instant) => {
    setDay(d);
    if (view !== "timeline" || !strip.current) return;
    lock.current = Date.now() + (instant || reduceMotion ? 50 : 700);
    strip.current.scrollTo({ left: panelLeft(d), behavior: instant || reduceMotion ? "auto" : "smooth" });
  };
  const onStripScroll = () => {
    const el = strip.current;
    if (!el || Date.now() < lock.current) return;
    let d = 1;
    [...el.children].forEach((c, i) => { if (c.offsetLeft - el.scrollLeft <= el.clientWidth / 2) d = i + 1; });
    if (d !== dayRef.current) setDay(d);
  };

  useLayoutEffect(() => { if (view === "timeline" && strip.current) strip.current.scrollLeft = panelLeft(dayRef.current); }, [view]);

  // a mouse wheel over the timeline steps one day at a time; past the first or last day the page scrolls as usual
  useEffect(() => {
    const el = strip.current;
    if (view !== "timeline" || !el) return;
    let acc = 0, last = 0, held = false;
    const onWheel = (ev) => {
      if (ev.ctrlKey || Math.abs(ev.deltaX) >= Math.abs(ev.deltaY)) return;   // pinch, or a sideways swipe the browser already handles
      const now = performance.now(), gap = now - last;
      last = now;
      if (held) { if (gap < 250) { ev.preventDefault(); return; } held = false; }
      if (gap > 250) acc = 0;
      const dir = Math.sign(ev.deltaY), d = dayRef.current;
      if ((dir < 0 && d === 1) || (dir > 0 && d === DAYS.length)) return;
      ev.preventDefault();
      acc += ev.deltaY * (ev.deltaMode === 1 ? 40 : 1);
      if (Math.abs(acc) < 40) return;
      acc = 0; held = true;
      goDay(d + dir);
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [view]);

  useEffect(() => {
    const btn = tabs.current.querySelector(".is-on");
    if (btn) gsap.to(ind.current, { x: btn.offsetLeft, width: btn.offsetWidth, duration: reduceMotion ? 0 : 0.5, ease: "expo.out" });
  }, [day, view]);

  useEffect(() => {
    if (!reduceMotion && body.current) gsap.fromTo(body.current.querySelectorAll(".tl__row, .ls__row"), { opacity: 0, x: -30 }, { opacity: 1, x: 0, duration: 0.8, ease: "expo.out", stagger: 0.05 });
  }, [view, view === "list" ? day : 0]);

  return (
    <div className="page schedule">
      <header className="page-head">
        <p className="mono eyebrow">Schedule · {FEST.provisional ? "provisional" : "final"}</p>
        <SplitTitle text="Three days, hour by hour" className="page-title" />
        <p className="page-lead">{FEST.provisional ? "Timings are carried over from the last edition and will be confirmed with registration." : "Every event, hour by hour."}</p>
      </header>

      <div className="sched" data-ui>
        <div className="sched__bar">
          <div className="tabs" ref={tabs} role="tablist" aria-label="Day">
            <span className="tabs__ind" ref={ind} aria-hidden="true" />
            {DAYS.map((d) => (
              <button key={d} role="tab" aria-selected={day === d} className={day === d ? "is-on" : ""} onClick={() => goDay(d)}>
                <b>Day {pad2(d)}</b><span className="mono">{dayLabel(d)}</span>
              </button>
            ))}
          </div>
          <div className="seg seg--light" role="radiogroup" aria-label="View">
            {["timeline", "list"].map((v) => <button key={v} role="radio" aria-checked={view === v} className={view === v ? "is-on" : ""} onClick={() => setView(v)}>{v === "timeline" ? "Timeline" : "List"}</button>)}
          </div>
        </div>

        <div ref={body} key={view === "timeline" ? "timeline" : `${day}-list`}>
          {view === "timeline" ? (
            <div className="tl-strip" ref={strip} onScroll={onStripScroll} data-lenis-prevent>
              {DAYS.map((d) => (
            <section className="tl-day" key={d} aria-label={`Day ${d}`}>
            <p className="tl-day__name mono">Day {pad2(d)} · {dayLabel(d)}</p>
            <div className="tl" role="table" aria-label={`Day ${d} timeline`}>
              <div className="tl__axis" aria-hidden="true">
                {HOURS.map((h) => <span key={h} style={{ left: `${((h * 60 - START) / SPAN) * 100}%` }} className="mono">{h > 12 ? h - 12 : h}{h >= 12 ? "pm" : "am"}</span>)}
              </div>
              {rowsFor(d).map(({ e, s }) => {
                const a = toMin(s.start), b = s.end ? toMin(s.end) : END;
                const left = ((a - START) / SPAN) * 100, width = ((Math.min(b, END) - a) / SPAN) * 100;
                return (
                  <div className="tl__row" key={e.slug + s.start} role="row">
                    <div className="tl__lane" aria-hidden="true">{HOURS.map((h) => <i key={h} style={{ left: `${((h * 60 - START) / SPAN) * 100}%` }} />)}</div>
                    <TLink to={`/events/${e.slug}`} className={`tl__bar ${s.end ? "" : "is-open"} k-${e.category.toLowerCase()}`} style={{ left: `${left}%`, width: `${width}%` }} data-cursor="Open" role="cell">
                      <b>{e.short ? `${e.short}${s.label ? ` — ${s.label}` : ""}` : e.title}</b>
                      <span className="mono">{fmtSlot(s)}</span>
                    </TLink>
                  </div>
                );
              })}
            </div>
            </section>
              ))}
            </div>
          ) : (
            <ol className="ls">
              {rows.map(({ e, s }) => (
                <li key={e.slug + s.start}>
                  <TLink to={`/events/${e.slug}`} className="ls__row" data-cursor="Open">
                    <span className="ls__t mono">{fmtSlot(s)}</span>
                    <span className="ls__name">{e.short ? `${e.short}${s.label ? ` — ${s.label}` : ""}` : e.title}</span>
                    <span className="ls__pdx mono">{e.pdx}</span>
                    <span className="ls__by mono">{e.by}</span>
                    <span className="ls__go" aria-hidden="true">→</span>
                  </TLink>
                </li>
              ))}
            </ol>
          )}
        </div>
        <div className="legend mono" aria-hidden="true">{["Competition", "Hackathon", "Gaming", "Workshop"].map((k) => <span key={k} className={`k-${k.toLowerCase()}`}><i />{k}</span>)}<span><i className="open" />Runs on past 6 pm</span></div>
      </div>
    </div>
  );
}
