import fs from 'fs';import { build } from 'esbuild';
const R = f => fs.readFileSync(new URL(f, import.meta.url), 'utf8');
const r = await build({ entryPoints: ['src/app.jsx'], bundle: true, minify: true, write: false, format: 'iife', target: 'es2022', jsx: 'automatic', define: { 'process.env.NODE_ENV': '"production"' }, legalComments: 'inline', metafile: true });
// el que ordena va dentro de la página como texto: así también funciona al abrir el archivo sin servidor
const obrero = (await build({ entryPoints: ['src/obrero.js'], bundle: true, minify: true, write: false, format: 'iife', target: 'es2022' })).outputFiles[0].text;
const css = (await build({ stdin: { contents: ['@import "@xyflow/react/dist/base.css";', ...['tokens', 'pagina', 'mapa', 'ajustes'].map(f => `@import "./src/${f}.css";`)].join(''), loader: 'css', resolveDir: '.' }, bundle: true, minify: true, write: false, target: 'es2022' })).outputFiles[0].text;
const font = [400, 500, 600].map(w => `@font-face{font-family:"IBM Plex Sans";font-weight:${w};src:url(data:font/woff2;base64,${fs.readFileSync(`node_modules/@fontsource/ibm-plex-sans/files/ibm-plex-sans-latin-${w}-normal.woff2`, 'base64')}) format("woff2")}`).join('');
const marca = (id, w, c) => `<marker id="${id}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="${w}" markerHeight="${w}" markerUnits="strokeWidth" orient="auto"><path d="M0 0L10 5L0 10z" style="fill:var(${c})"/></marker>`;
const defs = marca('m', 4.5, '--q-map-edge') + marca('mdim', 4, '--q-map-edge-dim') + marca('mon', 3.7, '--q-map-edge-on') + marca('mbad', 5.5, '--q-map-error');
const js = r.outputFiles[0].text.replace(/<\/script/g, '<\\/script'), lic = R('LICENCIAS.txt').replace(/<\/script/g, '');
const html = `<!DOCTYPE html>
<html lang="es" data-theme="dark"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Mapa del menú con React Flow</title><style>${font}</style><style>${css}</style></head>
<body><svg width="0" height="0" style="position:absolute" aria-hidden="true">${R('src/iconos.svg')}<defs>${defs}</defs></svg><div id="app"></div><script type="text/plain" id="licencias">${lic}</script><script type="text/plain" id="obrero">${obrero.replace(/<\/script/g, '<\\/script')}</script><script>${js}</script></body></html>`;
fs.writeFileSync(process.argv[2] || 'react-flow.html', html);
const by = {}; for (const [k, v] of Object.entries(Object.values(r.metafile.outputs)[0].inputs)) { const p = k.match(/node_modules\/((?:@[^/]+\/)?[^/]+)/)?.[1] ?? 'propio'; by[p] = (by[p] || 0) + v.bytesInOutput; }
fs.writeFileSync('peso.json', JSON.stringify({ html: html.length, js: js.length, css: css.length, by }, null, 1)); console.log(fs.readFileSync('peso.json', 'utf8'));
