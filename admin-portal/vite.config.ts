import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// Vite's fs.allow takes directories (a file entry never matches), so these six are the narrowest allowances
// that let the drift tests read backend source as text: apps/core (errors.py, views.py), apps/accounts
// (authentication.py), apps/access (capabilities.py), apps/festival (models.py), apps/audit (export.py) and
// apps/sidequest (results.py, the FR-SQ-34 sentence, slice 4.8b).
// Keep in step with the import.meta.glob calls in tests.
const DRIFT_TEST_DIRS = ['../backend/apps/core', '../backend/apps/accounts', '../backend/apps/access', '../backend/apps/festival', '../backend/apps/audit', '../backend/apps/sidequest', '../backend/apps/analytics']

// Dev server: loopback only (A-4). Do not add --host, server.allowedHosts: true or server.cors, and keep
// server.fs.strict on (its default).
export default defineConfig(({ mode }) => ({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    // strict stays on. Without this list Vitest denies the ?raw drift tests that read backend source as text
    // (A-8; confirmed by removing it). Applied in Vitest mode only, and only to the directories above.
    fs: { strict: true, allow: mode === 'test' ? ['.', ...DRIFT_TEST_DIRS] : undefined },
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        // changeOrigin MUST stay false. It keeps the Host header as 127.0.0.1:5173, the same host as the
        // browser's Origin header, so Django's CSRF Origin check passes with no change to
        // CSRF_TRUSTED_ORIGINS and no CORS. Setting it to true would rewrite Host to 127.0.0.1:8000 and
        // break that match.
        changeOrigin: false,
      },
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    // Process a stylesheet only when a test asks for its text (?inline or ?raw): the CSS scan and the contrast test
    // need the real text, whereas `css: false` returns an empty string for every stylesheet. Plain imports stay
    // unprocessed, so no stylesheet is injected into jsdom (jsdom would apply the mobile-first `display: none`
    // on the nav and hide it from the accessibility tree).
    css: { include: [/\.css\?(inline|raw)/] },
  },
}))
