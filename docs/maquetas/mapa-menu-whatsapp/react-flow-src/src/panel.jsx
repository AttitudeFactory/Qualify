import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { tipo } from './modelo.js';
import { Ic } from './mapa.jsx';
import { Elegir } from './elegir.jsx';

// El mismo contenido en los dos sitios: al lado del mapa en pantallas anchas, hoja inferior en las demás.
export function Panel({ m, edit, hoja, unir, guardarNombre, cerrar, aviso }) {
  const n = edit && m.by[edit.id], caja = useRef(null), dlg = useRef(null);
  useLayoutEffect(() => { if (hoja && n && !dlg.current.open) dlg.current.showModal(); }, [hoja, n]);
  // abrir lleva el foco al panel; «y N más» lo lleva a la primera opción que no se veía
  useEffect(() => { if (!edit) return; const el = caja.current.querySelector(edit.foco ? `[data-out="${edit.foco}"]` : 'h2'); el.focus(); if (edit.foco) el.scrollIntoView({ block: 'center' }); }, [edit?.n, hoja]);
  if (!n) return hoja ? null : <section className="hoja"><h2>Ningún paso abierto</h2><p className="suave chico">Elige un paso y toca «Editar». Aquí verás lo que puedes cambiar.</p></section>;
  const cuerpo = <div ref={caja} className="contenido" id="panel" onKeyDown={e => { if (e.key === 'Escape' && !e.defaultPrevented) { e.preventDefault(); e.stopPropagation(); cerrar(); } }}>
    <div className="cabeza"><div><h2 tabIndex={-1}>Editar «{n.title}»</h2><p className="suave chico">{tipo(n)[0]}</p></div><button className="btn" id="listo" onClick={cerrar}>Listo</button></div>
    <div className="campos"><Nombre key={edit.id} id={edit.id} titulo={n.title} guardar={guardarNombre} />
      {n.outs.length ? <fieldset><legend>{n.outs.length === 1 ? 'Lleva a' : `Lleva a: ${n.outs.length} opciones`}</legend>{n.outs.map((u, i) => <Elegir key={edit.id + i} i={i} etiqueta={u.label} valor={u.to} opciones={m.nodes.filter(x => x.id !== edit.id && x.kind !== 'webhook')} alElegir={a => unir(edit.id, i, a)} />)}</fieldset> : <p className="suave chico">Este paso no lleva a otro.</p>}
      {!hoja && <p className="suave chico">Puedes elegir otro paso sin perder este. Cambia al tocar «Editar».</p>}</div>
    {aviso}</div>;
  return hoja ? <dialog ref={dlg} className="inferior" aria-label={`Editar «${n.title}»`} onCancel={e => { e.preventDefault(); cerrar(); }} onClick={e => { if (e.target === dlg.current) cerrar(); }}>{cuerpo}</dialog> : <section className="hoja" aria-label="Paso abierto">{cuerpo}</section>;
}

function Nombre({ id, titulo, guardar }) {
  const [v, setV] = useState(titulo), [nota, setNota] = useState(['', '']);
  useEffect(() => { setV(titulo); }, [titulo]);
  const fin = () => { const r = guardar(id, v); if (r === 'vacio') { setV(titulo); setNota(['mal', 'El paso necesita un nombre. Dejamos el que tenía.']); } else if (r === 'ok') setNota(['bien', 'Nombre guardado.']); else setV(titulo); };
  const tecla = e => {
    if (e.key === 'Enter' && !e.nativeEvent.isComposing) { e.preventDefault(); fin(); }
    if (e.key === 'Escape' && v !== titulo) { e.preventDefault(); e.stopPropagation(); setV(titulo); setNota(['', 'No cambiamos el nombre.']); }
  };
  return <><label>Nombre del paso<input id="nm" maxLength={60} value={v} aria-describedby="nota" onChange={e => { setV(e.target.value); setNota(['', '']); }} onKeyDown={tecla} onBlur={fin} /></label>
    <p id="nota" className={'nota ' + nota[0]} role="status">{nota[0] && <Ic n={nota[0] === 'mal' ? 'circle-alert' : 'circle-check'} />}{nota[1] || 'Entrar lo guarda. Escape lo deja como estaba.'}</p></>;
}
