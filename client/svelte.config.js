import adapter from '@sveltejs/adapter-static';
import { vitePreprocess } from '@sveltejs/vite-plugin-svelte';

/** SPA build: static files + index.html fallback, served by any web server
 *  (or the API host) with /api proxied to FastAPI. */
export default {
  preprocess: vitePreprocess({ script: true }),
  kit: {
    adapter: adapter({ fallback: 'index.html' })
  }
};
