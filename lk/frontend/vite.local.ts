import { readFileSync } from 'node:fs'
import { Agent } from 'node:https'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const cert = readFileSync('../.tls/cert.pem')
const key = readFileSync('../.tls/key.pem')
export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5443,
    strictPort: true,
    https: { cert, key },
    fs: { allow: [process.cwd()] },
    proxy: {
      '/api/v1/': {
        target: 'https://127.0.0.1:8443',
        changeOrigin: true,
        agent: new Agent({ ca: cert }),
      },
    },
  },
})
