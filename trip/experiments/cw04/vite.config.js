import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('.', import.meta.url))

export default defineConfig({
  root,
  base: '/',
  plugins: [react()],
  server: { host: '127.0.0.1', port: 5174, strictPort: true, open: false },
  build: { outDir: 'dist', emptyOutDir: true },
})
