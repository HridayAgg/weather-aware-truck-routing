/// <reference types="vitest/config" />
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  base: './',
  plugins: [react()],
  server: { proxy: { '/api': { target: process.env.HAULSAFE_API ?? 'http://127.0.0.1:8000', changeOrigin: true } } },
  build: {
    outDir: 'dist',
    chunkSizeWarningLimit: 1100,
    rolldownOptions: {
      output: { codeSplitting: { groups: [{ name: 'maplibre', test: /node_modules[\\/]maplibre-gl/ }, { name: 'react', test: /node_modules[\\/]react(-dom)?[\\/]/ }] } },
    },
  },
  test: { environment: 'node', include: ['src/**/*.test.ts'] },
})
