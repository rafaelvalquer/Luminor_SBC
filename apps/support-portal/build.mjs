import { cp, mkdir } from 'node:fs/promises';
import { build } from 'esbuild';

await mkdir('dist', { recursive: true });
await Promise.all([
  cp('public/index.html', 'dist/index.html'),
  cp('public/portal.css', 'dist/portal.css'),
  build({
    entryPoints: ['public/portal.mjs'],
    outfile: 'dist/portal.mjs',
    bundle: true,
    format: 'esm',
    platform: 'browser',
    target: 'es2022',
  }),
]);
