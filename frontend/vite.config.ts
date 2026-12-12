import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig(({ mode }) => ({
  plugins: [vue()],
  build: {
    rollupOptions: { input: ['index.html', 'navigation-demo/index.html'] },
  },
  server: {
    host: '127.0.0.1',
    proxy: {
      '/api': loadEnv(mode, '.', 'ICOSP_').ICOSP_ISOLATED_DEV === '1'
        ? 'http://127.0.0.1:18181'
        : 'http://127.0.0.1:18081',
    },
  },
}))
