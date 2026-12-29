// Trazado después de mover o conectar. La maqueta calcula posiciones y líneas a la vez;
// aquí las posiciones ya las decidió la persona y solo hay que llevar las líneas sin pasar por detrás de un paso.
const AIRE = 9;

export const codo = (sx, sy, tx, ty) => {
  if (Math.abs(sy - ty) < 1 && tx > sx) return [[sx, sy], [tx, ty]];
  if (tx > sx + 30) { const m = Math.max(sx + 15, tx - 26); return [[sx, sy], [m, sy], [m, ty], [tx, ty]]; }
  const m = (sy + ty) / 2;
  return [[sx, sy], [sx + 18, sy], [sx + 18, m], [tx - 18, m], [tx - 18, ty], [tx, ty]];
};

const cruza = (p, q, b, a) =>
  Math.min(p[0], q[0]) < b.x + b.w + a && Math.max(p[0], q[0]) > b.x - a &&
  Math.min(p[1], q[1]) < b.y + b.h + a && Math.max(p[1], q[1]) > b.y - a;

export const lineas = m => [...m.entries.map((e, i) => ({ id: 'e' + i, a: 'e' + i, b: e.to })), ...m.edges];

const puntas = (e, pos, ent) => {
  const b = pos[e.b], fin = [b.x - 7, b.y + 26];
  if (!pos[e.a]) { const a = ent[e.a.slice(1)]; return [[a.x + a.w, a.y + 26], fin]; }
  const a = pos[e.a]; return [[a.x + a.w + 5, a.y + 115 + e.row * 30], fin];
};

export function retrazar(m, pos, ent, antes) {
  const cajas = [...Object.values(pos), ...Object.values(ent)], paths = {}, faltan = [], sinRuta = [], todas = lineas(m);
  const igual = (p, q) => Math.abs(p[0] - q[0]) < 1 && Math.abs(p[1] - q[1]) < 1;
  for (const e of todas) {
    const [i, f] = puntas(e, pos, ent), p = antes[e.id];
    const sirve = p && igual(p[0], i) && igual(p[p.length - 1], f) &&
      !p.some((a, k) => k + 1 < p.length && cajas.some(c => cruza(a, p[k + 1], c, -1)));
    if (sirve) paths[e.id] = p; else faltan.push({ e, i, f });
  }
  for (const { e, i, f } of faltan) {
    const usadas = [];
    for (const o of todas) if (paths[o.id]) paths[o.id].forEach((p, k, a) => k + 1 < a.length && usadas.push({ p, q: a[k + 1], junta: o.b === e.b || (o.a === e.a && o.row === e.row) }));
    // Sin ruta limpia no se mueve ningún paso: se dibuja la mejor posible y se avisa.
    let r = camino(i, f, cajas, usadas, false);
    if (!r) { r = camino(i, f, cajas, usadas, true); sinRuta.push(e.id); }
    paths[e.id] = r;
  }
  return { paths, sinRuta };
}

// Camino más corto en una cuadrícula hecha con los bordes de las tarjetas. Doblar, cruzar y encimar cuestan.
// Los costos de cada tramo de la cuadrícula se calculan una vez; la búsqueda se guía por la distancia que falta.
const DOBLAR = 24, CRUZAR = 60, TAPAR = 4000;
function camino(ini, fin, cajas, usadas, porDetras) {
  const s = [ini[0] + 11, ini[1]], t = [fin[0] - 14, fin[1]], X = new Set([s[0], t[0]]), Y = new Set([s[1], t[1]]);
  for (const c of cajas) { for (const d of [14, 25, 36]) { X.add(c.x - 7 - d); X.add(c.x + c.w + 5 + d); } for (const d of [12, 21]) { Y.add(c.y - d); Y.add(c.y + c.h + d); } }
  const ejes = [Float64Array.from(X).sort(), Float64Array.from(Y).sort()], [xs, ys] = ejes, nx = xs.length, ny = ys.length;
  // extra[0]: tramo que va hacia la derecha desde la celda; extra[1]: tramo que baja
  const extra = [new Float32Array(nx * ny), new Float32Array(nx * ny)], celda = (d, a, o) => (d ? a * nx + o : o * nx + a);
  const desde = (v, x) => { let a = 0, b = v.length; while (a < b) { const k = (a + b) >> 1; if (v[k] <= x) a = k + 1; else b = k; } return a; }; // primer índice con v > x
  for (const c of cajas) for (const d of [0, 1]) {
    const v = ejes[d], w = ejes[1 - d], a0 = (d ? c.y : c.x) - AIRE, a1 = (d ? c.y + c.h : c.x + c.w) + AIRE, o0 = (d ? c.x : c.y) - AIRE, o1 = (d ? c.x + c.w : c.y + c.h) + AIRE;
    for (let o = desde(w, o0); o < w.length && w[o] < o1; o++) for (let a = Math.max(0, desde(v, a0) - 1); a + 1 < v.length && v[a] < a1; a++) if (v[a + 1] > a0) extra[d][celda(d, a, o)] += porDetras ? TAPAR : Infinity;
  }
  for (const u of usadas) {
    const d = Math.abs(u.p[0] - u.q[0]) > .5 ? 0 : 1, v = ejes[d], w = ejes[1 - d], lugar = u.p[1 - d], lo = Math.min(u.p[d], u.q[d]), hi = Math.max(u.p[d], u.q[d]);
    // encimar: mismo sentido y a menos de 7 px
    if (!u.junta) for (let o = desde(w, lugar - 7); o < w.length && w[o] < lugar + 7; o++) for (let a = Math.max(0, desde(v, lo) - 1); a + 1 < v.length && v[a] < hi - .5; a++) { const c = Math.min(hi, v[a + 1]) - Math.max(lo, v[a]); if (c > .5) extra[d][celda(d, a, o)] += CRUZAR + 4 * c; }
    // cruzar: el otro sentido
    let b = 0; while (b < w.length && w[b] < lugar) b++; b--;
    if (b >= 0 && b + 1 < w.length) for (let a = desde(v, lo); a < v.length && v[a] < hi; a++) extra[1 - d][celda(1 - d, b, a)] += CRUZAR;
  }
  const n = nx * ny * 2, D = new Float64Array(n).fill(Infinity), de = new Int32Array(n).fill(-1);
  const H = [], sube = (v, k) => { let i = H.push([v, k]) - 1; while (i) { const p = (i - 1) >> 1; if (H[p][0] <= H[i][0]) break; [H[p], H[i]] = [H[i], H[p]]; i = p; } };
  const saca = () => { const r = H[0], u = H.pop(); if (H.length) { H[0] = u; let i = 0; for (;;) { let c = 2 * i + 1; if (c >= H.length) break; if (c + 1 < H.length && H[c + 1][0] < H[c][0]) c++; if (H[i][0] <= H[c][0]) break; [H[i], H[c]] = [H[c], H[i]]; i = c; } } return r; };
  const falta = (i, j) => Math.abs(xs[i] - t[0]) + Math.abs(ys[j] - t[1]);
  const si = (ys.indexOf(s[1]) * nx + xs.indexOf(s[0])) * 2, ti = (ys.indexOf(t[1]) * nx + xs.indexOf(t[0])) * 2, hecho = new Uint8Array(n);
  D[si] = 0; sube(falta(xs.indexOf(s[0]), ys.indexOf(s[1])), si);
  const va = (k, a, b, e, c) => { const m = (b * nx + a) * 2 + e, w = D[k] + c + ((k & 1) === e ? 0 : DOBLAR); if (w < D[m]) { D[m] = w; de[m] = k; sube(w + falta(a, b), m); } };
  while (H.length) {
    const k = saca()[1]; if (hecho[k]) continue; hecho[k] = 1; if (k === ti) break;
    const c = k >> 1, i = c % nx, j = (c - i) / nx;
    if (i + 1 < nx) va(k, i + 1, j, 0, xs[i + 1] - xs[i] + extra[0][c]);
    if (i && k !== si) va(k, i - 1, j, 0, xs[i] - xs[i - 1] + extra[0][c - 1]);
    if (j + 1 < ny) va(k, i, j + 1, 1, ys[j + 1] - ys[j] + extra[1][c]);
    if (j) va(k, i, j - 1, 1, ys[j] - ys[j - 1] + extra[1][c - nx]);
  }
  if (D[ti] === Infinity) return null;
  const r = [fin]; for (let k = ti; k >= 0; k = de[k]) { const c = k >> 1, i = c % nx; r.push([xs[i], ys[(c - i) / nx]]); } r.push(ini); r.reverse();
  return r.filter((p, i) => !i || i === r.length - 1 || !((r[i - 1][0] === p[0] && r[i + 1][0] === p[0]) || (r[i - 1][1] === p[1] && r[i + 1][1] === p[1])));
}
