import path from 'node:path';
import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

const backendTarget = process.env.BACKEND_URL || 'http://localhost:8000';

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    host: '0.0.0.0',
    port: 5173,
    // Public site is served through octaos.org. Vite 6 rejects unknown Host headers.
    allowedHosts: ['.octaos.org'],
    proxy: {
      '/api': {
        target: backendTarget,
        changeOrigin: true,
        // Send X-Forwarded-For/Host so the API sees the real client (rate limits) and origin (CSRF check).
        xfwd: true,
      },
      '/openapi.json': {
        target: backendTarget,
        changeOrigin: true,
      },
    },
  },
  test: {
    globals: true,
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
  },
});
