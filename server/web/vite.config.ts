import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 开发态：前端 5173，API/图片代理到 FastAPI 8000
// 生产态：npm run build 产物由 FastAPI 直接托管
export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:8000',
      '/images': 'http://127.0.0.1:8000',
    },
  },
  build: {
    outDir: 'dist',
    chunkSizeWarningLimit: 1500,
  },
})
