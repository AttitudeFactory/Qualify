// Pide el orden del mapa al Web Worker. Si el navegador no deja crearlo, lo calcula aquí mismo.
import { best } from './calculo.js';
import { crudo, preparar } from './modelo.js';
let obrero, n = 0; const esperan = new Map();
const aqui = c => new Promise(ok => setTimeout(() => ok(best(preparar(c))), 30));
function crear() {
  const w = new Worker(URL.createObjectURL(new Blob([document.getElementById('obrero').textContent], { type: 'text/javascript' })));
  w.onmessage = ({ data }) => { esperan.get(data.id)?.ok(data.L); esperan.delete(data.id); };
  w.onerror = () => { obrero = null; esperan.forEach(e => aqui(e.c).then(e.ok)); esperan.clear(); };
  return w;
}
export function pedirOrden(c) {
  if (obrero === undefined) try { obrero = crear(); } catch { obrero = null; }
  window.__obrero = !!obrero;
  return obrero ? new Promise(ok => { const id = ++n; esperan.set(id, { ok, c }); obrero.postMessage({ id, crudo: c }); }) : aqui(c);
}
const listos = {};
export const abrir = s => (listos[s] ||= (async () => { const c = crudo(s); return { c, L: await pedirOrden(c) }; })());
