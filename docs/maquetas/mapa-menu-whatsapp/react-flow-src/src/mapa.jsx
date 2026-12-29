import { memo, useEffect, useLayoutEffect } from 'react';
import { Handle, Position, ViewportPortal, useConnection, useInternalNode, useViewport } from '@xyflow/react';
import { K, TAGS, alerta, lejos, rp } from './calculo.js';
import { codo } from './trazar.js';
import { SIN, motivo } from './modelo.js';
import { ui, useUi } from './ui.js';

export const Ic = ({ n }) => <svg className="ic" aria-hidden="true"><use href={'#i-' + n} /></svg>;
const Renglon = ({ i, t, tono = '' }) => <div className={'n-tag ' + tono}><Ic n={i} /><span>{t}</span></div>;
export const finales = (n, dest) => {
  const tg = TAGS[n.tag], va = [...new Set(n.back.map(u => dest[u.to]))].join(' y a ');
  return <>{va && <Renglon i="corner-up-left" t={'Vuelve a ' + va} />}
    {n.kind === 'handoff' && <Renglon i="flag" t="Sigue una persona" />}
    {n.kind === 'flow' && <Renglon i="flag" t="Al enviarlo, te llega al chat" />}
    {n.end && <Renglon i="flag" t="Aquí termina" />}
    {tg && <Renglon i={tg[1]} t={tg[2]} tono={tg[0]} />}</>;
};
// La línea del tipo también dice qué está pasando con el paso, siempre con ícono y texto.
export const Tipo = ({ n, est }) => {
  const [i, t, c] = est === 'choca' ? ['circle-x', 'Aquí no cabe'] : est === 'mueve' ? ['move', 'Moviendo'] : est === 'no' ? ['circle-x', 'No se puede'] : est === 'ok' ? ['circle-check', 'Suelta aquí'] : est === 'edit' ? ['pencil', 'Editando ahora'] : n.sin ? [...SIN, 'avisa'] : [null, K[n.kind][0]];
  return <div className={'n-kind ' + (c || '')}>{i && <Ic n={i} />}<span>{t}</span></div>;
};

// De lejos se ve esta tarjeta en la misma caja. Los estilos deciden cuál se muestra, así acercar no vuelve a dibujar los pasos.
const Simple = ({ n }) => { const a = alerta(n); return <div className="n-lejos" aria-hidden="true"><div className="nom" style={{ WebkitLineClamp: n.h > 190 ? 4 : n.h > 130 ? 3 : 2 }}><div><Ic n={K[n.kind][1]} />{n.title}</div></div>{a && <span className={'ojo ' + a[0]}><Ic n={a[1]} /></span>}</div>; };

export const Paso = memo(function Paso({ id, data: { n, dest, editar, va }, selected }) {
  const edit = useUi(s => s.edit === id), mueve = useUi(s => (s.mov === id ? (s.choca ? 'choca' : 'mueve') : ''));
  const con = useConnection(c => (c.inProgress && c.toHandle?.type === 'target' && c.toNode?.id === id ? (c.isValid ? 'ok' : 'no') : ''));
  const de = useConnection(c => (c.inProgress && c.fromNode.id === id ? c.fromHandle.id : null));
  const [, ki, f] = K[n.kind], est = mueve || con || (edit ? 'edit' : '');
  const cls = ['node', selected && 'is-sel', edit && 'is-edit', mueve && 'is-move', con === 'ok' && 'is-ok', (con === 'no' || mueve === 'choca') && 'is-no'].filter(Boolean).join(' ');
  return (
    <div className={cls} style={{ '--alto': n.h + 'px' }}>
      <Handle type="target" position={Position.Left} id="in" isConnectable={editar} isConnectableStart={false} isConnectableEnd={n.kind !== 'webhook'}
        className={'port l' + (n.kind === 'webhook' ? ' oculto' : '') + (con === 'ok' ? ' on' : '')} />
      <div className="n-head"><span className={'n-tile fam-' + f}><Ic n={ki} /></span>
        <div className="n-tit"><div className="n-name">{n.title}</div><Tipo n={n} est={est} /></div></div>
      <div className="n-body">{n.body}{n.sys && <><br /><span className="suave">{n.sys}</span></>}</div>
      {n.rows.map((u, i) => {
        const vuelve = u.to && n.back.some(b => b.to === u.to);
        return <div className="n-out" key={i}><span>{u.label}{!u.to && <span className="suave"> · falta el paso</span>}</span>{va && u.to && <span className="va">{vuelve ? 'vuelve a ' : 'va a '}{dest[u.to]}</span>}
          <Handle type="source" position={Position.Right} id={String(i)} isConnectable={editar} isConnectableEnd={false} className={'port r' + (vuelve && !editar ? ' oculto' : '') + (de === String(i) ? ' on' : '')} /></div>;
      })}
      {n.hidden > 0 && <div className="n-out n-mas" data-mas><span>y {n.hidden} más</span><Ic n="chevron-down" />{n.fwd.some(u => u.i >= 3) && <Handle type="source" position={Position.Right} id="mas" isConnectable={false} className="port r" />}</div>}
      {finales(n, dest)}
      <Simple n={n} />
    </div>
  );
});

export const Entrada = memo(({ data }) => (
  <div className="entry"><Handle type="target" position={Position.Left} id="in" isConnectableStart={false} isConnectableEnd={false} className="port l oculto" />
    <Ic n="log-in" /><span>{data.t}</span><Handle type="source" position={Position.Right} id="out" isConnectable={false} className="sale" /></div>
));

// Mientras la tarjeta se mueve, sus puntas ya no coinciden con el trazado guardado: se dibuja un codo simple.
export const Linea = memo(function Linea({ id, sourceX, sourceY, targetX, targetY, data }) {
  const p = data.p, f = p[p.length - 1], quieta = Math.abs(p[0][0] - sourceX) < 2 && Math.abs(p[0][1] - sourceY) < 2 && Math.abs(f[0] + 2 - targetX) < 2 && Math.abs(f[1] - targetY) < 2;
  return <path data-e={id} className={'edge ' + data.c} markerEnd={`url(#m${data.c})`} d={rp(quieta ? p : codo(sourceX, sourceY, targetX - 2, targetY - 1))} />;
});

export function Conectando({ fromX, fromY, toX, toY, toHandle, connectionStatus }) {
  const sobre = toHandle?.type === 'target', ok = sobre && connectionStatus === 'valid', no = sobre && !ok;
  return <path className={'edge ' + (ok ? 'on' : no ? 'bad' : 'conn')} markerEnd={no ? 'url(#mbad)' : 'url(#mon)'} d={rp(codo(fromX + 5, fromY, ok ? toX - 7 : toX, toY))} />;
}

// Lo que sigue va fuera del dibujo que se acerca y se aleja: se lee y se toca igual a cualquier tamaño.
const lugar = (n, { x, y, zoom }) => { const p = n.internals.positionAbsolute; return { izq: p.x * zoom + x, arr: p.y * zoom + y, der: (p.x + 240) * zoom + x, aba: (p.y + (n.measured.height || 0)) * zoom + y }; };

export function Pista({ docR }) {
  const c = useConnection(), vp = useViewport(), mov = useUi(s => (s.choca ? s.mov : null)), m = useInternalNode(mov ?? '');
  const con = c.inProgress && c.toHandle?.type === 'target', n = con ? c.toNode : mov && m; if (!n) return null;
  const no = !con || !c.isValid, l = lugar(n, vp);
  return <div className={'pista ' + (no ? 'no' : 'ok')} style={{ left: `clamp(8px, ${l.izq}px, max(8px, calc(100% - 330px)))`, top: l.arr > 44 ? l.arr - 36 : l.aba + 8 }}>
    <Ic n={no ? 'circle-x' : 'circle-check'} />{!con ? 'Aquí no cabe' : no ? motivo(docR.current, c.fromNode.id, +c.fromHandle.id, n.id) : 'Suelta para conectar'}</div>;
}

// Con el teclado se abre con Entrar, así que este botón es solo para el mouse.
export const LEGIBLE = .78;
export function Editar({ abrir }) {
  const id = useUi(s => { const v = s.mov ? null : s.hov || s.foc || s.sel; return v === s.edit ? null : v; }), n = useInternalNode(id ?? ''), vp = useViewport(), con = useConnection(c => c.inProgress);
  if (!n || con || vp.zoom < LEGIBLE) return null;
  const l = lugar(n, vp); if (l.aba < 0) return null;
  return <button className="n-edit fijo" tabIndex={-1} aria-hidden="true" style={{ left: l.der, top: l.arr >= 30 ? l.arr - 30 : l.aba }} onMouseEnter={() => encima(id)} onMouseLeave={() => encima(null)} onClick={() => abrir(id)}><Ic n="pencil" />Editar</button>;
}
let espera; export const encima = id => { clearTimeout(espera); if (id) ui.set({ hov: id }); else espera = setTimeout(() => ui.set({ hov: null }), 90); };

// Deja el acercamiento a mano de los estilos, para que líneas y bordes no se adelgacen al alejar.
export function Grosor({ caja }) {
  const { zoom } = useViewport(), f = () => { const e = caja.current; if (!e) return; e.style.setProperty('--q-map-z', Math.min(1, zoom)); e.dataset.lejos = lejos(zoom); };
  useLayoutEffect(f, [zoom, caja]); useEffect(f, [caja]); // al montar, la caja todavía no existe en el primero
  return null;
}

export const Carriles = memo(({ L }) => <ViewportPortal><div aria-hidden="true">{L.lanes.map((l, i) => <div key={i} className="lane" style={{ left: l.x, top: l.y, width: l.w, height: l.h }} />)}</div></ViewportPortal>);

export const Nombres = memo(({ lista }) => <ViewportPortal>{lista.map(c => <div key={c.id} className="chip" style={{ position: 'absolute', left: c.x, top: c.y - 24 }}>{c.t}</div>)}</ViewportPortal>);

// Franja fija con el nombre de cada carril: vive al lado del mapa y sigue su posición vertical.
export function Franja({ L, cel }) {
  const { y: py, zoom: z } = useViewport();
  return <div id="rail">{L.lanes.map((l, i) => {
    const y = py + l.y * z, h = l.h * z, corto = h < 74;
    return <div className="rl" key={i} style={{ top: y, height: h }}><p style={{ top: Math.max(4, Math.min(Math.max(10, 10 - y), h - (corto ? 24 : cel ? 70 : 64))), visibility: h < 22 ? 'hidden' : undefined }}>{l.t}<small hidden={corto}>{l.s}</small></p></div>;
  })}</div>;
}
