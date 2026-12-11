/* A tunnel drawn as a log-spiral: hard-edged pale and black bands winding into a point, with a figure running down it.
   Static geometry and one rotating layer (compositor only), so it costs almost nothing while the page loads. */
const band = (phase, jag) => {
  const k = 0.19, r0 = 3, turns = 5.6, steps = 420, d = Math.PI * 1.25;
  const pt = (t, bump, i) => { const r = r0 * Math.exp(k * t) * bump * (1 + (jag ? (i % 2 ? 0.016 : -0.01) : 0)); return `${(r * Math.cos(t + phase)).toFixed(1)},${(r * Math.sin(t + phase)).toFixed(1)}`; };
  const out = [], inn = [];
  for (let i = 0; i <= steps; i++) { const t = (i / steps) * turns * Math.PI * 2; out.push(pt(t, Math.exp(k * d), i)); inn.push(pt(t, 1, i)); }
  return `M${out.join("L")}L${inn.reverse().join("L")}Z`;
};
const PALE = band(0, true), TINT = band(0.06, true);

export function Spiral({ className = "" }) {
  return (
    <svg className={`spiral ${className}`} viewBox="-120 -120 240 240" aria-hidden="true" focusable="false">
      <g className="spiral__arms">
        <path d={TINT} fill="#6F7DFF" opacity="0.55" transform="translate(-1.6 0.8)" />
        <path d={PALE} fill="#E6EAFF" />
      </g>
      <circle r="5" fill="#04050d" />
    </svg>
  );
}
