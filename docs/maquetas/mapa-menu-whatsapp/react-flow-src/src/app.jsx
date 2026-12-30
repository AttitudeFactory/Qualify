import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { createRoot } from 'react-dom/client';
import { ReactFlow, ReactFlowProvider, useKeyPress, useReactFlow, useUpdateNodeInternals, useViewport } from '@xyflow/react';
import { ZL, leer, lejos, measure } from './calculo.js';
import { armar, carril, choca, conectar, contar, limite, motivo, mover, posiciones, renombrar, tipo } from './modelo.js';
import { lineas } from './trazar.js';
import { abrir, pedirOrden } from './orden.js';
import { ui } from './ui.js';
import { Carriles, Conectando, Editar, Entrada, Franja, Grosor, Ic, Linea, Nombres, Paso, Pista, encima } from './mapa.jsx';
import { Grupos } from './grupos.jsx';
import { Lista } from './lista.jsx';
import { Panel } from './panel.jsx';

const TIPOS = { paso: Paso, entrada: Entrada }, LINEAS = { linea: Linea }, TECLA = ['Meta', 'Control'], MUCHOS = 15, PASO_TECLA = 20;
const FLECHAS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
const useMedia = q => { const [v, set] = useState(() => matchMedia(q).matches); useEffect(() => { const m = matchMedia(q), f = () => set(m.matches); f(); m.addEventListener('change', f); return () => m.removeEventListener('change', f); }, [q]); return v; };
const cajas = nodes => Object.fromEntries(nodes.filter(n => n.type === 'paso').map(n => [n.id, { x: n.position.x, y: n.position.y, w: 240, h: n.data.n.h }]));

// Un paso que no cambió conserva el mismo objeto: así React Flow no lo vuelve a dibujar ni a medir.
function nodos(doc, pos, { editar, va, tab }, antes = {}) {
  const by = doc.m.by;
  return [
    ...doc.m.entries.map((e, i) => { const id = 'e' + i, v = antes[id], { x, y } = doc.L.ent[i]; return v && v.position.x === x && v.position.y === y && v.data.t === e.t ? v : { ...v, id, type: 'entrada', position: { x, y }, data: { t: e.t }, draggable: false, selectable: false, focusable: false, deletable: false, domAttributes: { 'aria-hidden': true } }; }),
    ...doc.m.nodes.map(n => {
      const v = antes[n.id], p = pos[n.id], [a, b] = limite(doc, n);
      // el límite nunca deja fuera el lugar actual: si lo dejara, la librería movería el paso sola
      const extent = [[Math.min(a[0], p.x), Math.min(a[1], p.y)], [Math.max(b[0], p.x + 240), Math.max(b[1], p.y + n.h)]];
      const dest = Object.fromEntries([...n.outs, ...n.back].filter(u => u.to).map(u => [u.to, by[u.to].title])), nombre = leer(n, doc.m), t = n.id === tab ? 0 : -1;
      const firma = JSON.stringify([nombre, n.body, n.sys, n.rows, n.hidden, n.tag, n.back, n.fwd, n.end, n.h, n.sin, editar, va, t, extent]);
      if (v?.data.firma === firma && v.position.x === p.x && v.position.y === p.y) return v;
      return { ...v, id: n.id, type: 'paso', position: { x: p.x, y: p.y }, data: v?.data.firma === firma ? v.data : { n, dest, editar, va, firma }, extent, deletable: false, focusable: false, ariaRole: 'button', ariaLabel: nombre, domAttributes: { tabIndex: t, 'aria-roledescription': undefined } };
    })];
}

function Menu({ size, ini, vista, tactil, grande }) {
  const rf = useReactFlow(), caja = useRef(null), medir = useUpdateNodeInternals(), ctrl = useKeyPress(TECLA);
  const [doc, setDoc] = useState(() => armar(ini.c, ini.L)), grandeMenu = doc.m.nodes.length > MUCHOS;
  const [modo, setModo] = useState('ver'), editar = modo === 'editar' && !tactil && vista === 'mapa', [todas, setTodas] = useState(!grandeMenu), va = !todas;
  const op = useRef(null); op.current = { editar, va, tab: op.current?.tab ?? 'saludo' };
  const [nodes, setNodes] = useState(() => nodos(doc, doc.L.pos, op.current));
  const [edit, setEdit] = useState(null), [msg, setMsg] = useState({ t: '' }), [ordenando, setOrdenando] = useState(false), [avisos, setAvisos] = useState([]), [hay, setHay] = useState(0);
  const docR = useRef(doc), nodR = useRef(nodes), hist = useRef([]), desde = useRef(null), reloj = useRef(null), porMedir = useRef([]), turno = useRef(0), cual = useRef(0), vuelta = useRef(null);
  docR.current = doc; nodR.current = nodes;
  const sel = nodes.find(n => n.selected)?.id ?? null, movido = useRef(null);
  useEffect(() => { ui.set({ sel }); }, [sel]);
  useEffect(() => { ui.set({ edit: edit?.id ?? null }); }, [edit]);
  useEffect(() => () => { turno.current = -1; ui.limpiar(); }, []);

  const decir = (t, mas) => setMsg({ t, ...mas }), avisar = t => setAvisos(a => [...a, t]);
  const cambiaNodos = f => { nodR.current = f(nodR.current); setNodes(nodR.current); };
  const poner = (d, pos) => {
    docR.current = d; setDoc(d);
    cambiaNodos(ns => { const antes = Object.fromEntries(ns.map(n => [n.id, n])), r = nodos(d, pos ?? cajas(ns), op.current, antes); porMedir.current.push(...r.filter(n => n.data !== antes[n.id]?.data).map(n => n.id)); return r; });
  };
  useEffect(() => { if (porMedir.current.length && vista === 'mapa') medir(porMedir.current); porMedir.current = []; }, [nodes, medir, vista]);
  const primera = useRef(true);
  useLayoutEffect(() => { if (primera.current) { primera.current = false; return; } poner(docR.current); }, [editar, va]);

  // ── deshacer ──
  const guardar = que => { hist.current = [...hist.current.slice(-49), { doc: docR.current, pos: cajas(nodR.current), que }]; setHay(hist.current.length); };
  const deshacer = () => {
    const h = hist.current.pop(); if (!h) return;
    turno.current++; setOrdenando(false); setHay(hist.current.length); poner(h.doc, h.pos);
    avisar(`Se deshizo ${h.que}`); decir(`Se deshizo ${h.que}. Todo quedó como estaba antes.`);
  };
  const desR = useRef(deshacer); desR.current = deshacer;
  useEffect(() => {
    const f = e => { if (e.key.toLowerCase() !== 'z' || !(e.metaKey || e.ctrlKey) || e.shiftKey || e.altKey || e.target.closest?.('input:not([aria-expanded=false]),textarea,[contenteditable]')) return; e.preventDefault(); if (!desde.current) desR.current(); };
    window.addEventListener('keydown', f); return () => window.removeEventListener('keydown', f);
  }, []);

  // ── vista ──
  const tam = () => [caja.current.clientWidth, caja.current.clientHeight];
  const ver = (x, y, zoom) => rf.setViewport({ x, y, zoom });
  const centrar = id => { const p = cajas(nodR.current)[id], [w, h] = tam(), z = Math.max(ZL, rf.getZoom()); ver(w / 2 - (p.x + p.w / 2) * z, h / 2 - (p.y + Math.min(p.h, h / z) / 2) * z, z); };
  const inicio = () => {
    const marca = caja.current.querySelector('.react-flow__attribution a'); marca?.setAttribute('aria-label', 'Hecho con React Flow. Abre su página en otra pestaña');
    const id = nodR.current.find(n => n.selected)?.id, p = cajas(nodR.current).saludo, [w, h] = tam();
    if (id || w < 600) centrar(id || 'saludo'); else ver(8, Math.min(8, h * .5 - (p.y + p.h / 2) * ZL), ZL);
  };
  const todo = () => { const [w, h] = tam(), L = docR.current.L, z = Math.min(1, (w - 24) / L.W, (h - 40) / L.H); ver(12 + Math.max(0, (w - 24 - L.W * z) / 2), 8, z); };
  // tocar un grupo acerca a sus pasos y deja el foco en uno que se ve
  const entrar = ids => {
    const c = cajas(nodR.current), b = ids.map(i => c[i]), [w, h] = tam(), x0 = Math.min(...b.map(p => p.x)), y0 = Math.min(...b.map(p => p.y)), an = Math.max(...b.map(p => p.x + p.w)) - x0, al = Math.max(...b.map(p => p.y + p.h)) - y0;
    const z = Math.min(1, Math.max(.42, Math.min((w - 32) / an, (h - 32) / al))), x = Math.max(16, (w - an * z) / 2) - x0 * z, y = Math.max(16, (h - al * z) / 2) - y0 * z;
    const id = ids.find(i => x + (c[i].x + c[i].w) * z <= w && y + (c[i].y + c[i].h) * z <= h) ?? ids[0];
    parada(id); flushSync(() => ver(x, y, z)); requestAnimationFrame(() => enfocar(id));
  };
  const enfocar = id => { movido.current = id; tarjeta(id)?.focus({ preventScroll: true }); };
  const acercar = f => { const z = rf.getZoom(), n = z * f; rf.zoomTo(Math.min(1.6, Math.max(.08, (z < .999 && n > 1) || (z > 1.001 && n < 1) ? 1 : n))); };
  const elegir = id => cambiaNodos(ns => ns.map(n => (!!n.selected === (n.id === id) ? n : { ...n, selected: n.id === id })));
  const parada = id => { if (op.current.tab === id) return; op.current.tab = id; poner(docR.current); };
  const tarjeta = id => (vista === 'mapa' ? caja.current?.querySelector(`.react-flow__node[data-id="${id}"]`) : document.getElementById('l-' + id));
  // en el mapa lo elige y lo centra; en la lista baja hasta la tarjeta
  const ir = (id, foco) => {
    elegir(id); const el = tarjeta(id);
    if (vista === 'mapa') { parada(id); centrar(id); if (foco) el?.focus({ preventScroll: true }); }
    else { el?.scrollIntoView({ block: 'start' }); if (foco) el?.focus({ preventScroll: true }); }
  };

  // ── abrir y cerrar un paso ──
  const editarPaso = (id, foco) => { if (vista === 'mapa') parada(id); vuelta.current = id; setEdit({ id, foco, n: ++cual.current }); };
  const cerrar = () => { const id = vuelta.current; setEdit(null); requestAnimationFrame(() => { const el = vista === 'mapa' ? tarjeta(id) : document.querySelector(`#l-${CSS.escape(id)} [data-editar]`); el?.focus({ preventScroll: vista === 'mapa' }); }); };

  // ── mover ──
  const empezar = (id, tecla) => { const n = nodR.current.find(x => x.id === id); desde.current = { id, ...n.position, tecla }; ui.set({ mov: id, choca: false }); };
  const volver = () => { const d = desde.current; desde.current = null; ui.set({ mov: null, choca: false }); if (d) cambiaNodos(ns => ns.map(n => (n.id === d.id ? { ...n, position: { x: d.x, y: d.y } } : n))); return d; };
  const revisar = id => ui.set({ choca: choca(cajas(nodR.current), docR.current.L.ent, id) });
  const soltar = () => {
    clearTimeout(reloj.current); const d = desde.current; if (!d) return;
    const pos = cajas(nodR.current), p = pos[d.id], t = docR.current.m.by[d.id].title;
    if (p.x === d.x && p.y === d.y) { volver(); return; }
    if (choca(pos, docR.current.L.ent, d.id)) { volver(); decir(`«${t}» volvió a su lugar. Ahí no cabe: quedaría encima o pegado a otro paso.`, { mal: true }); return; }
    desde.current = null; ui.set({ mov: null, choca: false });
    hist.current = [...hist.current.slice(-49), { doc: docR.current, pos: { ...pos, [d.id]: { ...p, x: d.x, y: d.y } }, que: `el movimiento de «${t}»` }]; setHay(hist.current.length);
    const nuevo = mover(docR.current, pos); poner(nuevo, pos);
    avisar(`«${t}» cambió de lugar`); decir(`«${t}» quedó en otro lugar del carril «${carril(nuevo, nuevo.m.by[d.id]).t}».` + (nuevo.sinRuta.length ? ' Una línea pasa por detrás de otro paso. «Ordenar el mapa» lo arregla.' : ''), { des: true, ord: nuevo.sinRuta.length > 0 });
  };
  const moverConTecla = (id, [dx, dy]) => {
    if (!desde.current) empezar(id, true);
    cambiaNodos(ns => ns.map(n => (n.id === id ? { ...n, position: { x: Math.max(n.extent[0][0], Math.min(n.extent[1][0] - 240, n.position.x + dx * PASO_TECLA)), y: Math.max(n.extent[0][1], Math.min(n.extent[1][1] - n.data.n.h, n.position.y + dy * PASO_TECLA)) } } : n)));
    revisar(id); clearTimeout(reloj.current); reloj.current = setTimeout(soltar, 700);
  };

  // ── conectar: cambia un destino y ningún paso se mueve ──
  const unir = (de, i, a) => {
    const no = motivo(docR.current, de, i, a); if (no) { decir(`${no}. No cambió nada.`, { mal: true }); return; }
    const pos = cajas(nodR.current), u = docR.current.m.by[de].outs[i].label, suelto = docR.current.sueltos.has(a);
    guardar(`el cambio de «${u}»`);
    const r = conectar(docR.current, pos, de, i, a), n = r.doc.m.by[de], p2 = Object.fromEntries(r.doc.m.nodes.map(x => [x.id, { ...pos[x.id], h: x.h }]));
    const ord = suelto || r.doc.sinRuta.length > 0 || choca(p2, r.doc.L.ent, de);
    poner(r.doc, p2); avisar(`«${u}» ahora lleva a «${r.doc.m.by[a].title}»`);
    decir(contar(r.doc, u, a, r) + (n.back.some(b => b.to === a) ? ' Es un regreso: se ve como etiqueta, no como línea.' : '') + (ord && vista === 'mapa' ? ' Para que el dibujo quede limpio, usa «Ordenar el mapa».' : ''), { des: true, ord: ord && vista === 'mapa' });
  };

  // ── ordenar: lo único que cambia todos los lugares ──
  const reordenar = async () => {
    const t = ++turno.current; setOrdenando(true); decir('Ordenando el mapa. Puedes seguir trabajando.');
    let c, L; do { c = docR.current.crudo; L = await pedirOrden(c); // si hay un paso en movimiento, espera a que se suelte: así se revisa y se puede deshacer como siempre
      while (desde.current && turno.current === t) await new Promise(r => setTimeout(r, 50));
      if (turno.current !== t) return; } while (docR.current.crudo !== c);
    setOrdenando(false); const antes = cajas(nodR.current);
    if (Object.keys(L.pos).every(k => Math.abs(L.pos[k].x - antes[k].x) < 1 && Math.abs(L.pos[k].y - antes[k].y) < 1)) { decir('El mapa ya estaba ordenado.'); return; }
    guardar('el orden del mapa'); poner(armar(c, L), posiciones(L)); avisar('El mapa se ordenó'); decir('Ordenamos el mapa. Los pasos cambiaron de lugar, pero llevan a los mismos sitios.', { des: true });
    if (caja.current) { const s = nodR.current.find(n => n.selected)?.id; s ? centrar(s) : inicio(); }
  };
  const guardarNombre = (id, t) => {
    const v = docR.current.m.by[id].title; t = t.trim();
    if (!t) return 'vacio'; if (t === v) return 'igual';
    guardar('el cambio de nombre'); poner(renombrar(docR.current, id, t)); avisar('Cambió el nombre de un paso'); decir(`«${v}» ahora se llama «${t}».`, { des: true, mudo: true }); return 'ok';
  };

  const antesE = useRef({});
  const edges = useMemo(() => {
    const ls = lineas(doc.m), suya = e => sel && (e.a === sel || e.b === sel), hayS = ls.some(suya), r = {};
    const v = ls.filter(e => todas || suya(e) || !doc.m.by[e.a]).map(e => {
      const c = suya(e) ? 'on' : todas && hayS ? 'dim' : '', h = !doc.m.by[e.a] ? 'out' : e.hid ? 'mas' : String(e.row), o = antesE.current[e.id], p = doc.paths[e.id];
      return (r[e.id] = o && o.data.p === p && o.data.c === c && o.source === e.a && o.target === e.b && o.sourceHandle === h ? o
        : { id: e.id, source: e.a, target: e.b, sourceHandle: h, targetHandle: 'in', type: 'linea', data: { p, c }, zIndex: c === 'on' ? 1 : 0, interactionWidth: 0, ariaRole: 'presentation', domAttributes: { 'aria-hidden': true, 'aria-label': undefined, 'aria-roledescription': undefined } });
    });
    antesE.current = r; return v;
  }, [doc, sel, todas]);
  const chips = useMemo(() => {
    const by = {}; if (sel) doc.m.edges.filter(e => e.hid && e.a === sel).forEach(e => (by[e.b] = by[e.b] || []).push(e.label));
    return Object.entries(by).map(([b, t]) => { const n = nodes.find(x => x.id === b); return { id: b, x: n.position.x, y: n.position.y, t: t.join(', ') }; });
  }, [doc, sel, nodes]);

  // acceso para las pruebas
  window.__rf = { rf, doc: () => docR.current, pos: () => cajas(nodR.current), unir, medidas: () => { const pos = cajas(nodR.current), d = docR.current; return measure(d.m, { pos, ent: d.L.ent, paths: d.paths, W: d.L.W, H: d.L.H }); } };

  // ── teclado: el mapa es una sola parada de Tab y las flechas siguen el recorrido ──
  const siguiente = (id, k) => {
    const { m, ruta } = docR.current, i = ruta.indexOf(id), n = m.by[id];
    return k === 'ArrowDown' ? ruta[i + 1] : k === 'ArrowUp' ? ruta[i - 1] : k === 'Home' ? ruta[0] : k === 'End' ? ruta[ruta.length - 1]
      : k === 'ArrowRight' ? (n.outs.find(u => u.to && !n.back.some(b => b.to === u.to)) ?? n.outs.find(u => u.to))?.to : m.nodes.find(x => x.outs.some(u => u.to === id))?.id;
  };
  const alTeclado = e => {
    const id = e.target.closest?.('.react-flow__node')?.dataset.id; if (!id) return;
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); if (desde.current?.tecla) soltar(); else editarPaso(id); return; }
    if (e.key === 'Escape') { e.stopPropagation(); if (desde.current?.tecla) { clearTimeout(reloj.current); volver(); decir('El paso volvió a su lugar.'); } else elegir(null); return; }
    if (e.metaKey || e.ctrlKey || e.altKey || !(FLECHAS[e.key] || e.key === 'Home' || e.key === 'End')) return;
    e.preventDefault(); e.stopPropagation();
    if (e.shiftKey) { if (editar && FLECHAS[e.key]) moverConTecla(id, FLECHAS[e.key]); else if (FLECHAS[e.key]) decir('Para mover un paso, elige primero «Mover y conectar».'); return; }
    if (desde.current) soltar();
    const a = siguiente(id, e.key); if (a) ir(a, true);
  };
  const alSoltarTecla = e => { if (e.key === 'Shift' && desde.current?.tecla) soltar(); };
  const alFoco = e => { const n = e.target.closest?.('.react-flow__node'); if (n?.matches(':focus-visible')) { ui.set({ foc: n.dataset.id }); if (movido.current !== n.dataset.id) { movido.current = n.dataset.id; centrar(n.dataset.id); } } };
  const alSalir = () => { movido.current = null; ui.set({ foc: null }); if (desde.current?.tecla) soltar(); };

  // Un dedo baja la página; con dos se mueve y se acerca el mapa.
  useEffect(() => {
    const el = caja.current; if (!el) return;
    const f = e => { if (e.touches.length === 1) e.stopPropagation(); };
    el.addEventListener('touchstart', f, { capture: true, passive: true }); return () => el.removeEventListener('touchstart', f, { capture: true });
  }, [vista]);

  const sin = useMemo(() => doc.ruta.filter(id => doc.m.by[id].sin), [doc.m, doc.ruta]);
  const verSin = () => { const i = Math.max(0, (sin.indexOf(sel) + 1) % sin.length), id = sin[i]; ir(id, vista === 'lista'); decir(`Nadie llega a «${doc.m.by[id].title}». Es el ${i + 1} de ${sin.length}. Para arreglarlo, haz que una opción de otro paso lleve aquí.`); };
  const acciones = <>{msg.des && hay > 0 && <button className="btn" data-des onClick={deshacer}><Ic n="undo-2" />Deshacer</button>}{msg.ord && !ordenando && <button className="btn" onClick={reordenar}><Ic n="refresh-cw" />Ordenar el mapa</button>}</>;
  const aviso = vivo => <div className={'aviso' + (msg.mal ? ' mal' : '')}>{msg.mal && <Ic n="circle-x" />}<p id={vivo ? 'msg' : undefined} aria-live={vivo && !msg.mudo ? 'polite' : 'off'}>{msg.t || (vista === 'mapa' && vivo ? <Leer /> : '')}</p>{acciones}</div>;
  const hoja = !grande, panel = <Panel m={doc.m} edit={edit} hoja={hoja} unir={unir} guardarNombre={guardarNombre} cerrar={cerrar} aviso={hoja && msg.t && !msg.mudo ? aviso(!!edit) : null} />;

  return <>
    <div className="barra">
      <label className="suave ir">Ir a un paso <select id="go" value="" onChange={e => e.target.value && ir(e.target.value)}><option value="">Elegir</option>{doc.m.nodes.map(n => <option key={n.id} value={n.id}>{n.title}</option>)}</select></label>
      {vista === 'mapa' && <button className="btn" id="orden" aria-disabled={ordenando} onClick={() => ordenando || reordenar()}><Ic n={ordenando ? 'hourglass' : 'refresh-cw'} />{ordenando ? 'Ordenando…' : 'Ordenar el mapa'}</button>}
      {vista === 'mapa' && !tactil && <div className="grupo" role="group" aria-label="Qué hace el mouse en el mapa">{[['ver', 'Recorrer'], ['editar', 'Mover y conectar']].map(([k, t]) => <button key={k} className="btn" data-modo={k} aria-pressed={k === modo} onClick={() => setModo(k)}><Check />{t}</button>)}</div>}
      <button className="btn" id="deshacer" disabled={!hay} onClick={deshacer}><Ic n="undo-2" />Deshacer</button>
      {sin.length > 0 && <button className="btn sin" id="sin" onClick={verSin}><Ic n="triangle-alert" />{sin.length} {sin.length === 1 ? 'paso' : 'pasos'} sin llegada. Ver</button>}
    </div>
    <div className={'dos en-' + vista}><div className="col">
      {vista === 'mapa' ? <>
        <p className="suave chico" id="teclas">{tactil ? 'Mueve el mapa con dos dedos. Con uno bajas la página. Toca un paso para elegirlo y luego «Editar».'
          : (editar ? 'Arrastra un paso para moverlo dentro de su carril. Para conectar, arrastra desde el punto de una opción hasta otro paso. ' : 'Arrastra el fondo para mover el mapa. Elige un paso y toca «Editar» para cambiarlo. ')
          + `Con el teclado: las flechas van de un paso a otro, Entrar lo abre${editar ? ' y Mayús con una flecha lo mueve' : ''}.`}</p>
        <a className="salta" href="#tras">Saltar el mapa</a>
        <div className="marco">
          <div className="cuerpo"><Franja L={doc.L} cel={tactil} />
            <div ref={caja} className={'lienzo' + (editar ? ' editar' : '') + (tactil ? ' toque' : '')} onKeyDownCapture={alTeclado} onKeyUp={alSoltarTecla} onFocus={alFoco} onBlur={alSalir}>
              <ReactFlow nodes={nodes} edges={edges} nodeTypes={TIPOS} edgeTypes={LINEAS} aria-label="Mapa del menú" aria-describedby="teclas" disableKeyboardA11y
                onNodesChange={c => { const v = c.applyTo(nodR.current); nodR.current = v; setNodes(v); }}
                onInit={inicio} minZoom={.08} maxZoom={1.6}
                nodesDraggable={editar} nodesConnectable={editar} edgesFocusable={false} edgesReconnectable={false}
                deleteKeyCode={null} selectionKeyCode={null} multiSelectionKeyCode={null} panActivationKeyCode={null} zoomActivationKeyCode={TECLA}
                zoomOnScroll={false} preventScrolling={ctrl} zoomOnDoubleClick={false} connectOnClick={false} nodeDragThreshold={4} autoPanOnNodeFocus={false} selectNodesOnDrag={false}
                isValidConnection={c => !motivo(docR.current, c.source, +c.sourceHandle, c.target)} connectionLineComponent={Conectando}
                onConnect={c => unir(c.source, +c.sourceHandle, c.target)}
                onConnectEnd={(e, c) => { if (!c.isValid) decir(c.toHandle?.type === 'target' ? motivo(docR.current, c.fromNode.id, +c.fromHandle.id, c.toNode.id) + '. No cambió nada.' : 'No cambió nada. Suelta la línea sobre un paso.', { mal: true }); }}
                onNodeClick={(e, n) => { if (n.type !== 'paso') return; parada(n.id); if (e.target.closest('[data-mas]')) editarPaso(n.id, 3); }}
                onNodeMouseEnter={(e, n) => n.type === 'paso' && encima(n.id)} onNodeMouseLeave={() => encima(null)}
                onNodeDragStart={(e, n) => empezar(n.id)} onNodeDrag={(e, n) => revisar(n.id)} onNodeDragStop={soltar}>
                <Grosor caja={caja} /><Carriles L={doc.L} /><Nombres lista={chips} /><Grupos doc={doc} nodes={nodes} tactil={tactil} parada={op.current.tab} elegida={parada} entrar={entrar} enfocar={enfocar} /><Pista docR={docR} />{!tactil && <Editar abrir={editarPaso} />}
              </ReactFlow>
            </div></div>
          <div className="pie">{aviso(!(hoja && edit))}
            <div className="mandos"><button className="btn" aria-label="Alejar" id="zout" onClick={() => acercar(.8)}><Ic n="minus" /></button><button className="btn" aria-label="Acercar" id="zin" onClick={() => acercar(1.25)}><Ic n="plus" /></button><button className="btn" id="fit" onClick={todo}><Ic n="maximize" />Ver todo el menú</button>
              {grandeMenu && <button className="btn" id="todas" aria-pressed={todas} onClick={() => setTodas(v => !v)}><Check />Ver todas las líneas</button>}
              {sel && sel !== edit?.id && <button className="btn uno" id="editar" onClick={() => editarPaso(sel)}><Ic n="pencil" /><span>Editar «{doc.m.by[sel].title}»</span></button>}</div></div>
        </div>
        <span id="tras" tabIndex={-1} /></>
        : <><Lista doc={doc} ir={ir} abrir={editarPaso} />{msg.t && <div className="flota">{aviso(!(hoja && edit))}</div>}</>}
    </div>
      <aside>{panel}
        <section className="hoja" id="cuenta"><h2>Avisos al servidor: <span id="num">{avisos.length}</span></h2><p className="suave chico">{avisos.length ? `Último: ${avisos[avisos.length - 1]}.` : 'Mover el mapa, acercarlo o arrastrar un paso no envía nada.'}</p></section></aside></div>
  </>;
}
const Check = () => <span className="marca"><Ic n="check" /></span>;
const Leer = () => { const { zoom } = useViewport(); return <span id="zmsg">{{ grupos: 'A este tamaño los pasos van en grupos. Toca un grupo para acercarte.', simple: 'A este tamaño ves el nombre de cada paso. Acerca el mapa para ver qué dice.' }[lejos(zoom)] ?? 'A este tamaño puedes leer los pasos.'}</span>; };

function Abrir(p) {
  const [ini, set] = useState(null);
  useEffect(() => { let vivo = true; abrir(p.size).then(v => vivo && set(v)); return () => { vivo = false; }; }, [p.size]);
  return ini ? <ReactFlowProvider><Menu {...p} ini={ini} /></ReactFlowProvider> : <div className="marco espera" role="status"><Ic n="hourglass" />Ordenando el mapa…</div>;
}
const nombre = k => (k === 'sis' ? 'Con otros sistemas' : k + ' pasos');
function App() {
  const [size, setSize] = useState('12'), [tema, setTema] = useState('dark'), [elegida, setVista] = useState(null);
  const tactil = useMedia('(pointer: coarse)'), chica = useMedia('(max-width: 480px)'), ancha = useMedia('(min-width: 1024px)'), vista = elegida ?? (tactil || chica ? 'lista' : 'mapa');
  useEffect(() => { document.documentElement.dataset.theme = tema; }, [tema]);
  return <main>
    <header><div><h1>Mapa del menú con React Flow</h1><p className="suave">Prueba con la librería real. El menú es inventado y nada se guarda ni se envía.</p></div>
      <button className="btn" id="theme" onClick={() => setTema(t => (t === 'dark' ? 'light' : 'dark'))}><Ic n={tema === 'dark' ? 'sun' : 'moon'} />{tema === 'dark' ? 'Ver en claro' : 'Ver en oscuro'}</button></header>
    <div className="barra"><div className="grupo" role="group" aria-label="Tamaño del menú">{['12', '25', '60', 'sis'].map(k => <button key={k} className="btn" data-s={k} aria-pressed={k === size} onClick={() => setSize(k)}><Check />{nombre(k)}</button>)}</div>
      <div className="grupo" role="group" aria-label="Cómo ver el menú">{[['lista', 'Ver la lista', 'list'], ['mapa', 'Ver el mapa', 'map']].map(([k, t, i]) => <button key={k} className="btn" data-v={k} aria-pressed={k === vista} onClick={() => setVista(k)}><Ic n={k === vista ? 'check' : i} />{t}</button>)}</div></div>
    <Abrir key={size} size={size} vista={vista} tactil={tactil} grande={ancha && !tactil} />
    <section className="reglas"><h2>Qué pasa al mover un paso</h2><ul>
      <li><strong>Su carril no cambia.</strong> El carril dice quién actúa, y eso depende del tipo de paso. Por eso el paso solo se mueve dentro de su carril.</li>
      <li><strong>Sus líneas lo siguen</strong> con un codo simple mientras lo arrastras. Al soltarlo se acomodan para no pasar por detrás de otro paso.</li>
      <li><strong>Los demás pasos no se mueven,</strong> ni al soltarlo ni al conectar. Si no cabe donde lo sueltas, vuelve a su lugar.</li>
      <li><strong>Solo «Ordenar el mapa»</strong> pone cada paso en el lugar que calcula Qualify. También se puede deshacer.</li></ul></section>
    <details><summary>Licencias de lo que usa esta página</summary><pre id="lic" /></details>
  </main>;
}
flushSync(() => createRoot(document.getElementById('app')).render(<App />));
document.getElementById('lic').textContent = document.getElementById('licencias').textContent.trim();
