import { defineConfig, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';
import path from 'node:path';

/**
 * Strip legacy .woff and .ttf fallbacks from KaTeX CSS so Vite only emits modern
 * .woff2 fonts (20 files instead of 60), cutting ~950 KB while keeping full crisp
 * math rendering across all desktop and mobile browsers.
 */
function katexWoff2Only(): Plugin {
  return {
    name: 'katex-woff2-only',
    enforce: 'pre',
    transform(code, id) {
      if (!id.endsWith('katex.min.css') && !id.endsWith('katex.css')) return null;
      const stripped = code.replace(
        /,url\(fonts\/[^)]+\.woff\)\s*format\("woff"\),url\(fonts\/[^)]+\.ttf\)\s*format\("truetype"\)/g,
        '',
      );
      return { code: stripped, map: null };
    },
  };
}

export default defineConfig({
  plugins: [katexWoff2Only(), react()],
  base: '/',
  build: {
    outDir: path.resolve(__dirname, '../backend/app/static/monitor'),
    emptyOutDir: true,
    assetsDir: 'assets',
    assetsInlineLimit: 0,
    sourcemap: false,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (
            id.includes('node_modules/markdown-it') ||
            id.includes('node_modules/katex') ||
            id.includes('node_modules/dompurify')
          ) {
            return 'richtext';
          }
          return undefined;
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:8000',
      '/health': 'http://127.0.0.1:8000',
    },
  },
});
