import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// /api goes to the FastAPI backend, so the app needs no CORS setup or hardcoded host
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': { target: 'http://127.0.0.1:8000', rewrite: (p) => p.replace(/^\/api/, '') },
    },
  },
})
