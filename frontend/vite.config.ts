import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { resolve } from 'path'
import { SECURITY_RESPONSE_HEADERS, SECURITY_RESPONSE_HEADERS_DEV } from './csp'

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      '@': resolve(__dirname, 'src'),
    },
  },
  // @xterm/xterm@6 自带预压缩 ESM；Vite 生产构建需同时：
  // 1) minifyIdentifiers: false — 避免闭包变量被重命名
  // 2) build.target >= es2021 — 避免 (r ||= {}) 被降级成 void 0 导致 requestMode 报 ReferenceError
  esbuild: {
    minifyIdentifiers: false,
  },
  build: {
    target: 'es2021',
  },
  server: {
    host: '0.0.0.0',
    port: 5173,
    headers: SECURITY_RESPONSE_HEADERS_DEV,
    proxy: {
      '/api': {
        target: process.env.VITE_API_PROXY || 'http://127.0.0.1:8000',
        changeOrigin: true,
        ws: true,
      },
      '/health': {
        target: process.env.VITE_API_PROXY || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  preview: {
    headers: SECURITY_RESPONSE_HEADERS,
  },
})
