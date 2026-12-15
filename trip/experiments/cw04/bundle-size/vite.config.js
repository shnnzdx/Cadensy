import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const root = fileURLToPath(new URL('.', import.meta.url))
const engine = process.env.CW04_BUNDLE_ENGINE || 'baseline'

export default defineConfig({
  root,
  base: './',
  plugins: [react()],
  build: {
    outDir: path.resolve(root, `dist/${engine}`),
    emptyOutDir: true,
    rollupOptions: { input: path.resolve(root, `${engine}.html`) },
  },
})
