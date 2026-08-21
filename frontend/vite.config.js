import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const BACKEND_PORT = process.env.BACKEND_PORT || '8001'
const FRONTEND_PORT = Number(process.env.FRONTEND_PORT || 5173)

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // Bind every interface and accept any Host header, so the dev server is
    // reachable when it runs inside a container or behind a forwarded port.
    host: true,
    port: FRONTEND_PORT,
    allowedHosts: true,
    proxy: {
      // Keeps the app same-origin: no CORS, and the browser never needs to
      // reach the backend port itself.
      '/api': {
        target: `http://127.0.0.1:${BACKEND_PORT}`,
        changeOrigin: true,
      },
    },
  },
})
