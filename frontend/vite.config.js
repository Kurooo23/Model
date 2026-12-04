import process from 'node:process'
import { fileURLToPath, URL } from 'node:url'
import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const proxyTarget = (env.VITE_PROXY_TARGET || 'http://localhost:3000')
    .trim()
    .replace(/\/+$/, '')
  const wsTarget = proxyTarget.replace(/^http/i, 'ws')

  return {
    plugins: [vue()],
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url)),
      },
    },
    server: {
      proxy: {
        '/api': {
          target: proxyTarget,
          changeOrigin: true,
          rewrite: (path) => path.replace(/^\/api/, ''),
        },
        '/cctv-stream': {
          target: wsTarget,
          ws: true,
          changeOrigin: true,
          rewrite: (path) => path.replace(/^\/cctv-stream/, '/stream'),
        },
      },
    },
  }
})
