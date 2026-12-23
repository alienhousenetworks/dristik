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
  build: {
    target: 'es2020',
    sourcemap: 'hidden',
    cssCodeSplit: true,
    chunkSizeWarningLimit: 600,
    rollupOptions: {
      output: {
        manualChunks(id) {
          // Small modules that every page and the chart/diagram libraries share. Without a home of
          // their own they land in vendor-charts, and the sign-in page then downloads all of it.
          if (
            id.includes('vite/preload-helper') ||
            id.includes('commonjsHelpers') ||
            /\/node_modules\/(clsx|tailwind-merge|zustand|use-sync-external-store|react-is|react-compiler-runtime)\//.test(id)
          ) {
            return 'vendor-react';
          }
          if (!id.includes('node_modules')) return;

          if (
            id.includes('/node_modules/react/') ||
            id.includes('/node_modules/react-dom/') ||
            id.includes('/node_modules/scheduler/') ||
            id.includes('/node_modules/react-router/') ||
            id.includes('/node_modules/react-router-dom/') ||
            id.includes('/node_modules/@remix-run/')
          ) {
            return 'vendor-react';
          }

          if (id.includes('/node_modules/@tanstack/react-query')) {
            return 'vendor-query';
          }

          if (/\/node_modules\/d3-(color|interpolate)\//.test(id)) return 'vendor-d3';
          if (/\/node_modules\/d3-(dispatch|drag|ease|selection|timer|transition|zoom)\//.test(id)) return 'vendor-flow';

          if (
            id.includes('/node_modules/recharts/') ||
            id.includes('/node_modules/d3-') ||
            id.includes('/node_modules/victory-vendor/')
          ) {
            return 'vendor-charts';
          }

          if (id.includes('/node_modules/lucide-react/')) {
            return 'vendor-icons';
          }

          if (id.includes('/node_modules/@xyflow/')) {
            return 'vendor-flow';
          }

          // Everything else follows the pages that import it: a catch-all chunk would make the
          // sign-in page download the chart and diagram libraries' dependencies.
          return undefined;
        },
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
