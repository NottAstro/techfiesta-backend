import { FEST } from "../data/fest.js";

/* the festival logo, drawn for dark backgrounds (public/logo.webp); size it with the class */
export default function Logo({ className = "", alt = FEST.name }) {
  return <img className={`logo ${className}`} src="/logo.webp" width="720" height="580" alt={alt} decoding="async" />;
}
