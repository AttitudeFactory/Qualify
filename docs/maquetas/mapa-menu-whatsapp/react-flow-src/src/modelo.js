import { K, prep, lk, act, SIN, recorrido, M12, M25, M60, MS } from './calculo.js';
import { lineas, retrazar } from './trazar.js';

const crudos = { 12: M12, 25: M25, 60: M60, sis: MS };
const PT = 42, AIRE_Y = 30, AIRE_X = 40;

export const crudo = s => crudos[s]();
export const preparar = c => prep(structuredClone(c));
export const posiciones = L => Object.fromEntries(Object.entries(L.pos).map(([k, p]) => [k, { ...p }]));

// `sueltos`: pasos dibujados en el carril de abajo. Al conectar uno sigue ahí hasta que la persona ordene el mapa.
// El orden no trae las líneas que van de un paso suelto a uno del recorrido: esas se trazan aquí.
export const armar = (c, L) => {
  const m = preparar(c), r = lineas(m).every(e => L.paths[e.id]) ? { paths: L.paths, sinRuta: [] } : retrazar(m, L.pos, L.ent, L.paths);
  return { crudo: c, m, L, sueltos: new Set(m.nodes.filter(n => n.loose).map(n => n.id)), ruta: recorrido(m), ...r };
};

export const carril = (doc, n) => doc.L.lanes[doc.sueltos.has(n.id) ? doc.L.lanes.length - 1 : lk(doc.m).indexOf(act(n))];
// un paso se mueve solo dentro de su carril: quién actúa depende del tipo de paso, no del lugar
export const limite = (doc, n) => { const c = carril(doc, n); return [[14, c.y + PT - 6], [c.x + c.w - 14, c.y + c.h - 8]]; };

// por qué no se puede conectar; null si se puede
export function motivo(doc, de, i, a) {
  const o = doc.m.by[de], d = doc.m.by[a];
  if (!o || !d) return 'Las entradas no reciben líneas';
  if (de === a) return 'Un paso no puede llevar a sí mismo';
  if (d.kind === 'webhook') return 'Este paso empieza con un aviso de otro sistema';
  if (o.outs[i]?.to === a) return 'Ya lleva a este paso';
  return null;
}

// Aire mínimo: 40 px a los lados, para que quepan la salida de una línea y la llegada de otra, y 30 px arriba y abajo.
const pega = (a, b) => a.x < b.x + b.w + AIRE_X && b.x < a.x + a.w + AIRE_X && a.y < b.y + b.h + AIRE_Y && b.y < a.y + a.h + AIRE_Y;
export const choca = (pos, ent, id) => { const p = pos[id]; for (const k in pos) if (k !== id && pega(p, pos[k])) return true; return Object.values(ent).some(b => pega(p, b)); };

export const mover = (doc, pos) => ({ ...doc, ...retrazar(doc.m, pos, doc.L.ent, doc.paths) });

// Conectar cambia un destino y nada más. Los pasos se quedan donde están, los haya movido una persona o no.
export function conectar(doc, pos, de, i, a) {
  const c = structuredClone(doc.crudo), u = c.nodes.find(x => x.id === de).outs[i], antes = u.to; u.to = a;
  const m = preparar(c), p2 = Object.fromEntries(m.nodes.map(x => [x.id, { ...pos[x.id], h: x.h }]));
  const nuevo = { ...doc, crudo: c, m, ruta: recorrido(m), ...retrazar(m, p2, doc.L.ent, doc.paths) };
  return { doc: nuevo, antes, dejan: doc.ruta.filter(x => doc.m.llega.has(x) && !m.llega.has(x)), vuelven: nuevo.ruta.filter(x => m.llega.has(x) && !doc.m.llega.has(x)) };
}

const y = (v, resto) => (resto ? `${v} ni a ${resto} ${resto === 1 ? 'paso' : 'pasos'} más` : v);
// Qué cambió, a dónde llevaba antes y qué pasa con los clientes.
export function contar(doc, opcion, a, { antes, dejan, vuelven }) {
  const t = id => `«${doc.m.by[id].title}»`, primero = dejan.includes(antes) ? antes : dejan[0], s = [`«${opcion}» ahora lleva a ${t(a)}.`];
  if (antes && antes !== primero) s.push(`Antes llevaba a ${t(antes)}.`);
  if (dejan.length) s.push(`Tus clientes ya no llegan a ${y(t(primero), dejan.length - 1)}.`);
  if (vuelven.length) s.push(`Ahora sí llegan a ${t(vuelven.includes(a) ? a : vuelven[0])}${vuelven.length > 1 ? ` y a ${vuelven.length - 1} más` : ''}.`);
  return s.join(' ');
}

export function renombrar(doc, id, t) {
  const c = structuredClone(doc.crudo); c.nodes.find(n => n.id === id).title = t;
  return { ...doc, crudo: c, m: preparar(c) };
}
export const tipo = n => K[n.kind];
export { SIN };
