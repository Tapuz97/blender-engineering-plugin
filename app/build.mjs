import { build } from 'esbuild';
import { mkdir, readFile, readdir, writeFile } from 'node:fs/promises';

const result = await build({
  entryPoints: ['src/main.tsx'],
  bundle: true,
  minify: true,
  target: 'es2022',
  platform: 'browser',
  format: 'iife',
  write: false,
  metafile: true,
  legalComments: 'inline',
  define: { 'process.env.NODE_ENV': '"production"' }
});

// Ship a single self-contained document for sandboxed App hosts and loopback.
const packages = new Set(Object.keys(result.metafile.inputs)
  .map(file => file.match(/^node_modules\/(?:@[^/]+\/)?[^/]+/)?.[0])
  .filter(Boolean));
const notices = [];
for (const folder of [...packages].sort()) {
  const file = (await readdir(folder)).find(name => /^license(?:\.\w+)?$/i.test(name));
  if (!file) throw new Error('Missing license in ' + folder);
  notices.push(folder.slice('node_modules/'.length) + '\n' + await readFile(folder + '/' + file, 'utf8'));
}
const css = await readFile('src/style.css', 'utf8');
const icon = await readFile('../assets/icon.svg', 'base64');
const script = result.outputFiles[0].text.replaceAll('</script', '<\\/script');
const document = `<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>Blender Engineering</title>
<link rel="icon" href="data:image/svg+xml;base64,${icon}">
<style>${css}</style></head>
<body><div id="root"></div><script>${script}</script>
<template id="licenses">${notices.join('\n\n').replaceAll('&','&amp;').replaceAll('<','&lt;')}</template></body></html>`;
await mkdir('dist', {recursive:true});
await writeFile('dist/index.html', document);
