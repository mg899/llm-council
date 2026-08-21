import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The dev server proxies /api to the backend, so the frontend can use relative
// URLs (no hardcoded port, no CORS dependency). Point VITE_BACKEND_URL at a
// different host/port if you changed PORT in .env.
const BACKEND = process.env.VITE_BACKEND_URL || 'http://127.0.0.1:8001'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // Bind every interface and accept any Host header, so the dev server is
    // reachable from a browser when it runs in a container or behind a
    // forwarded port. Only this port needs to be exposed: /api is proxied to
    // the backend from inside, so the backend can stay on loopback.
    host: true,
    port: Number(process.env.FRONTEND_PORT || 5173),
    allowedHosts: true,
    proxy: {
      '/api': {
        target: BACKEND,
        changeOrigin: true,
      },
    },
  },
})
