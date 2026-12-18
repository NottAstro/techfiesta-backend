import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

/* The site talks to the Team B backend on the same origin ("/api"). In development (and `vite preview`) this proxy forwards it,
   so there is no CORS and the session/CSRF cookies are first-party. Point TF_BACKEND_URL elsewhere to use another backend.
   changeOrigin stays false on purpose: the backend then sees the browser's own Host and Origin, which its CSRF check compares. */
const backend = process.env.TF_BACKEND_URL || "http://127.0.0.1:8000";
const proxy = { "/api": { target: backend, changeOrigin: false } };

export default defineConfig({
  plugins: [react()],
  // Use http://localhost:5174 (not 127.0.0.1): the Admin Portal is on 127.0.0.1:5173, and cookies are not port-scoped, so a different host name keeps staff and participant sessions apart.
  // 5173 is the Admin Portal's port; the public site uses 5174 so both run side by side
  server: { port: 5174, strictPort: true, host: process.env.TF_DEV_HOST || "localhost", proxy },
  preview: { proxy },
  build: { chunkSizeWarningLimit: 1200 }
});
