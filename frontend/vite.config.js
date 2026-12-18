import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

/* The site talks to the Team B backend on the same origin ("/api"). In development (and `vite preview`) this proxy forwards it,
   so there is no CORS and the session/CSRF cookies are first-party. Point TF_BACKEND_URL elsewhere to use another backend.
   changeOrigin stays false on purpose: the backend then sees the browser's own Host and Origin, which its CSRF check compares. */
const backend = process.env.TF_BACKEND_URL || "http://127.0.0.1:8000";
const proxy = { "/api": { target: backend, changeOrigin: false } };

export default defineConfig({
  plugins: [react()],
  // host: true listens on every interface so both localhost and 127.0.0.1 work (set TF_DEV_HOST=localhost to keep it local-only)
  // 5173 is the Admin Portal's port; the public site uses 5174 so both run side by side
  server: { port: 5174, strictPort: true, host: process.env.TF_DEV_HOST || true, proxy },
  preview: { proxy },
  build: { chunkSizeWarningLimit: 1200 }
});
