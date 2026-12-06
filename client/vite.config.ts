import { sveltekit } from '@sveltejs/kit/vite';
import { defineConfig } from 'vite';
import pkg from './package.json';
// @ts-ignore: no Node types in this project.
import { execSync } from 'node:child_process';

declare const process: { env: Record<string, string | undefined> };

const api = process.env.LEGO_API_PROXY || 'http://127.0.0.1:5080';

function git(args: string): string {
  try { return String(execSync(`git ${args}`, { stdio: ['ignore', 'pipe', 'ignore'] })).trim(); } catch { return ''; }
}
const dirty = git('status --porcelain') !== '';
const commit = process.env.LEGO_BUILD || (git('rev-parse --short HEAD') + (dirty ? '+local' : ''));
const changed = dirty ? '' : git('log -1 --format=%cI');

export default defineConfig({
  plugins: [sveltekit()],
  // Shown in About: the version, the build (commit) and when the code last changed.
  define: {
    __APP_VERSION__: JSON.stringify(pkg.version),
    __APP_BUILD__: JSON.stringify(commit),
    __APP_BUILT__: JSON.stringify(changed || new Date().toISOString())
  },
  server: {
    port: 5180,
    strictPort: true,
    proxy: { '/api': api, '/health': api, '/docs': api, '/openapi.json': api }
  }
});
