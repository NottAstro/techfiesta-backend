import { useEffect, useMemo, useState } from "react";
import { portraitUrl, sanitize } from "../lib/avatar.js";

const loadRender = () => import("../lib/avatarRender.js");

/* resolves to a picture address; portraits are plain small images, custom avatars load the renderer on demand */
export async function avatarSource(input) {
  const a = sanitize(input);
  if (a.mode !== "custom") return portraitUrl(a.portrait);
  return (await loadRender()).customSource(a);
}

export default function Avatar({ a, size, title = "" }) {
  const clean = useMemo(() => sanitize(a), [a]);
  const sync = clean.mode !== "custom" ? portraitUrl(clean.portrait, size <= 160) : "";
  const [src, setSrc] = useState("");
  useEffect(() => {
    if (sync) return;
    let live = true;
    loadRender().then((m) => live && setSrc(m.customSource(clean)));
    return () => { live = false; };
  }, [clean, sync]);
  return <img className="portrait-img" width={size} height={size} alt={title} src={sync || src || undefined} loading="lazy" decoding="async" draggable={false} />;
}
