import { useState } from "react";
import Avatar, { avatarSource } from "./Avatar.jsx";
import { PORTRAITS, parts, sanitize } from "../lib/avatar.js";

const labels = { hair: "Hairstyle", hairColor: "Hair colour", skinColor: "Skin tone", eyes: "Eyes", eyebrows: "Brows", mouth: "Mouth", glasses: "Glasses", earrings: "Earrings", features: "Face details", outfit: "Outfit", outfitColor: "Clothing colour", backgroundColor: "Backdrop" };

export default function AvatarEditor({ saved, onSave, name }) {
  const [draft, setDraft] = useState(() => sanitize(saved));
  const [field, setField] = useState("hair");
  const [message, setMessage] = useState("");
  const custom = draft.mode === "custom";
  const dirty = JSON.stringify(draft) !== JSON.stringify(sanitize(saved));
  function change(patch) {
    setDraft(sanitize({ ...draft, ...patch }));
    setMessage("");
  }
  async function download() {
    try {
      const img = new Image();
      img.src = await avatarSource(draft);
      await img.decode();
      const canvas = document.createElement("canvas");
      canvas.width = canvas.height = 512;
      canvas.getContext("2d").drawImage(img, 0, 0, 512, 512);
      const link = document.createElement("a");
      link.href = canvas.toDataURL("image/png");
      link.download = "paradox-avatar.png";
      link.click();
    } catch { setMessage("Download failed. Please try again."); }
  }
  return <div className="sticker-studio">
    <figure className="sticker-print">
      <Avatar a={draft} size={420} title="Your avatar preview" />
      <figcaption><strong>{name}</strong><span>Paradox ’26</span></figcaption>
    </figure>
    <section className="sticker-controls">
      <h2>Avatar studio</h2>
      <div className="studio-switch">
        <button aria-pressed={custom} onClick={() => change({mode:"custom"})}>Build your own</button>
        <button aria-pressed={!custom} onClick={() => change({mode:"sticker"})}>Comic stickers</button>
      </div>
      {custom ? <>
        <div className="studio-parts">{Object.entries(labels).map(([key, label]) =>
          <button key={key} aria-pressed={field === key} onClick={() => setField(key)}>{label}</button>)}</div>
        <div key={field} className="studio-options" data-lenis-prevent aria-label={labels[field]}>{parts[field].map((value, i) =>
          <button key={value} aria-label={labels[field] + " " + value} aria-pressed={draft[field] === value}
            onClick={() => change(field === "outfitColor" && draft.outfit === "Portrait" ? {outfit: "Tee", outfitColor: value} : {[field]:value})}>
            {field.endsWith("Color") ? <span className="studio-swatch" style={{background:"#"+value}} /> :
              <><Avatar a={{...draft,[field]:value}} size={68}/><small>{value === "none" ? "None" : (field === "features" || field === "outfit") ? value : i + 1}</small></>}
          </button>)}</div>
        <small className="studio-credit">Adventurer artwork by <a href="https://www.instagram.com/lischi_art/">Lisa Wischofsky</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></small>
      </> : <div className="sticker-grid" data-lenis-prevent>{PORTRAITS.map((label, i) =>
        <button key={label} aria-pressed={draft.portrait === i} onClick={() => change({portrait:i})}><Avatar a={{portrait:i}} size={128}/><span>{label}</span></button>)}</div>}
      <div className="sticker-actions">
        <button className="btn btn--solid btn--sm" disabled={!dirty} onClick={() => {const result = onSave(draft); setMessage(result.ok ? "Avatar saved." : result.error);}}>Save avatar</button>
        <button className="btn btn--ghost btn--sm" disabled={!dirty} onClick={() => {setDraft(sanitize(saved));setMessage("");}}>Undo</button>
        <button className="btn btn--ghost btn--sm" onClick={download}>Download PNG</button>
      </div><p role="status">{message || (dirty ? "Unsaved changes" : "")}</p>
    </section>
  </div>;
}
