import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: true,
    port: 4000,
    watch: {
      usePolling: process.env.VITE_USE_POLLING === 'true',
    },
    // 前端一律打相對路徑 /api/*，由 Vite 轉發到後端，開發時不會有 CORS 問題
    proxy: {
      '/api': {
        target: process.env.VITE_API_TARGET ?? 'http://localhost:6001',
        changeOrigin: true,
      },
    },
  },
});
