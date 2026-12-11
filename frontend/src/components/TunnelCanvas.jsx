import { useEffect, useRef, useState } from "react";
import { Spiral } from "./Spiral.jsx";
import { reduceMotion } from "../lib/app.jsx";

/* A spiral tunnel drawn by one small fragment shader at half resolution: log-spiral bands with ragged glittering edges,
   a touch of colour fringing, grain and a vignette, all in the site's blue-violet. Runs only while the loader is up. */
const FRAG = `precision mediump float;
uniform vec2 uRes; uniform float uT;
float h(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float n(vec2 p){ vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
  return mix(mix(h(i), h(i + vec2(1.0, 0.0)), f.x), mix(h(i + vec2(0.0, 1.0)), h(i + vec2(1.0, 1.0)), f.x), f.y); }
float tun(vec2 p, float t, out float glint){
  float r = length(p) + 1e-4, a = atan(p.y, p.x) + t * 0.16, lr = log(r);
  float b = a / 6.2832 * 2.0 + lr * 1.25 - t * 0.42;
  float edge = (n(vec2(a * 22.0, lr * 7.0 - t * 1.6)) - 0.5) * 0.16 + (n(vec2(a * 70.0, lr * 20.0)) - 0.5) * 0.05;
  float f = fract(b + edge);
  float lit = smoothstep(0.02, 0.05, f) * (1.0 - smoothstep(0.52, 0.56, f));
  glint = pow(n(vec2(a * 150.0, lr * 44.0 - t * 4.0)), 1.6) * 0.7 + n(vec2(a * 40.0, lr * 12.0 - t * 2.0)) * 0.5;
  return lit;
}
void main(){
  vec2 p = (gl_FragCoord.xy - 0.5 * uRes) / uRes.y;
  p += 0.012 * vec2(sin(uT * 0.7), cos(uT * 0.9));
  float g1, g2, g3;
  float lr = tun(p * 1.0, uT, g1), lg = tun(p * 0.994, uT, g2), lb = tun(p * 0.988, uT, g3);
  float r = length(p);
  float depth = smoothstep(0.015, 0.32, r);
  vec3 lo = vec3(0.020, 0.024, 0.075), hi = vec3(0.92, 0.95, 1.0), tint = vec3(0.30, 0.34, 0.70);
  vec3 col = vec3(0.0);
  col.r = mix(lo.r, mix(tint.r, hi.r, g1), lr);
  col.g = mix(lo.g, mix(tint.g, hi.g, g2), lg);
  col.b = mix(lo.b, mix(tint.b, hi.b, g3), lb);
  col *= 0.25 + 0.75 * depth;
  col *= 1.0 - 0.55 * smoothstep(0.35, 1.0, r);
  col += (h(gl_FragCoord.xy + uT) - 0.5) * 0.10;
  gl_FragColor = vec4(col, 1.0);
}`;

export default function TunnelCanvas() {
  const ref = useRef(null);
  const [fallback, setFallback] = useState(false);

  useEffect(() => {
    const c = ref.current;
    const gl = c.getContext("webgl", { antialias: false, alpha: false, powerPreference: "low-power" });
    if (!gl) { setFallback(true); return; }
    const sh = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); return s; };
    const pr = gl.createProgram();
    gl.attachShader(pr, sh(gl.VERTEX_SHADER, "attribute vec2 p; void main(){ gl_Position = vec4(p, 0.0, 1.0); }"));
    gl.attachShader(pr, sh(gl.FRAGMENT_SHADER, FRAG));
    gl.linkProgram(pr);
    if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) { setFallback(true); return; }
    gl.useProgram(pr);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    const loc = gl.getAttribLocation(pr, "p");
    gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
    const uRes = gl.getUniformLocation(pr, "uRes"), uT = gl.getUniformLocation(pr, "uT");

    const size = () => {                                   // half resolution: the grain hides it, and it is 4x cheaper
      const s = 0.5 * Math.min(devicePixelRatio || 1, 2);
      c.width = Math.max(2, Math.round(c.clientWidth * s)); c.height = Math.max(2, Math.round(c.clientHeight * s));
      gl.viewport(0, 0, c.width, c.height); gl.uniform2f(uRes, c.width, c.height);
    };
    size(); addEventListener("resize", size);
    let raf = 0, t0 = performance.now();
    const draw = () => { gl.uniform1f(uT, reduceMotion ? 2.0 : (performance.now() - t0) / 1000); gl.drawArrays(gl.TRIANGLES, 0, 3); if (!reduceMotion) raf = requestAnimationFrame(draw); };
    draw();
    return () => { cancelAnimationFrame(raf); removeEventListener("resize", size); gl.getExtension("WEBGL_lose_context")?.loseContext(); };
  }, []);

  return fallback ? <Spiral /> : <canvas ref={ref} className="tunnel" aria-hidden="true" />;
}
