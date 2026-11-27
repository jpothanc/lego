import { sveltekit } from '@sveltejs/kit/vite';
import { defineConfig } from 'vite';

declare const process: { env: Record<string, string | undefined> };

const api = process.env.LEGO_API_PROXY || 'http://127.0.0.1:5080';

export default defineConfig({
  plugins: [sveltekit()],
  server: {
    port: 5180,
    strictPort: true,
    proxy: { '/api': api, '/health': api, '/docs': api, '/openapi.json': api }
  }
});
