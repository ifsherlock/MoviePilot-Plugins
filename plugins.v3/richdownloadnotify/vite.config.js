import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import federation from '@originjs/vite-plugin-federation'

export default defineConfig({
  plugins: [
    vue(),
    federation({
      name: 'RichDownloadNotify',
      filename: 'remoteEntry.js',
      exposes: {
        './Page': './src/components/Page.vue',
        './Config': './src/components/Config.vue',
      },
      shared: {
        vue: {
          requiredVersion: false,
          generate: false,
        },
      },
      format: 'esm',
    }),
  ],
  build: {
    target: 'esnext',
    cssCodeSplit: true,
  },
  experimental: {
    renderBuiltUrl(_filename, { hostType, type }) {
      if (hostType === 'js' && type === 'asset') return { relative: true }
    },
  },
  server: {
    proxy: {
      '/__demo': 'http://127.0.0.1:8766',
    },
  },
})
