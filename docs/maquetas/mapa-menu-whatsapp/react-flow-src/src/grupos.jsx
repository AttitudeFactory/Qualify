import { useLayoutEffect, useRef } from 'react';
import { ViewportPortal, useViewport } from '@xyflow/react';
import { SIN, grupos, lejos } from './calculo.js';
import { carril } from './modelo.js';
import { Ic } from './mapa.jsx';

// Con el mapa muy lejos el nombre de un paso no cabe en su caja: se ven grupos (mismo carril y mismo tramo de columnas).
// Son otra forma de dibujar: no cambian posiciones ni avisan al servidor. También son una sola parada de Tab.
export function Grupos({ doc, nodes, tactil, parada, elegida, entrar, enfocar }) {
  const { zoom } = useViewport(), caja = useRef(null), si = lejos(zoom) === 'grupos';
  const pos = si && Object.fromEntries(nodes.filter(n => n.type === 'paso').map(n => [n.id, { ...n.position, w: 240, h: n.data.n.h }]));
  const gs = si ? grupos(doc.m, { ...doc.L, pos }, zoom, tactil ? 44 : 28, n => doc.L.lanes.indexOf(carril(doc, n)), doc.ruta) : [], act = Math.max(0, gs.findIndex(g => g.ids.includes(parada)));
  // al alejar o acercar, el foco no se pierde: pasa del paso a su grupo y del grupo a su paso
  const estaba = !si && !!caja.current?.contains(document.activeElement);
  useLayoutEffect(() => {
    if (si && document.activeElement?.closest('.react-flow__node')) caja.current.querySelector('[tabindex="0"]')?.focus({ preventScroll: true });
    if (estaba) enfocar(parada);
  }, [si]);
  const tecla = (e, i) => {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const k = { ArrowRight: i + 1, ArrowDown: i + 1, ArrowLeft: i - 1, ArrowUp: i - 1, Home: 0, End: gs.length - 1 }[e.key]; if (k === undefined) return;
    e.preventDefault(); e.stopPropagation(); if (gs[k]) { elegida(gs[k].ids[0]); caja.current.children[k].focus({ preventScroll: true }); }
  };
  return <ViewportPortal><div ref={caja}>{gs.map((g, i) => <button key={g.id} type="button" data-g={g.id} className={'n-grupo' + (g.h < 62 ? ' baja' : '')} tabIndex={i === act ? 0 : -1} aria-label={g.lee}
    style={{ left: g.x, top: g.y, width: g.w, height: g.h }} onKeyDown={e => tecla(e, i)} onClick={() => entrar(g.ids)}>
    <span className="nom">{g.nom}</span><span className="cu">{g.cu}{g.avisos > 0 && <span className="ojo t-warn"><Ic n={SIN[0]} />{g.avisos}</span>}</span></button>)}</div></ViewportPortal>;
}
