import { memo } from 'react';
import { K, SIN } from './calculo.js';
import { Ic, finales } from './mapa.jsx';
import { carril } from './modelo.js';

// Una columna: una tarjeta por paso, en el orden del recorrido. Cada opción lleva a su paso.
export const Lista = memo(function Lista({ doc, ir, abrir }) {
  const by = doc.m.by, t = id => by[id].title;
  return <div className="lista">
    <section className="paso-l" aria-labelledby="ent"><h2 id="ent">Cómo empieza</h2><ul className="ops">{doc.m.entries.map((e, i) => <li key={i}><button onClick={() => ir(e.to, true)}><Ic n="log-in" /><span>{e.t}</span><span className="va">va a {t(e.to)}</span><Ic n="chevron-right" /></button></li>)}</ul></section>
    <h2 className="titulo">Pasos del menú</h2>
    {doc.ruta.map(id => {
      const n = by[id], [tipo, icono, fam] = K[n.kind], dest = Object.fromEntries(n.back.map(u => [u.to, t(u.to)]));
      return <section className="paso-l" key={id} id={'l-' + id} tabIndex={-1} aria-labelledby={'t-' + id}>
        <p className="de">{carril(doc, n).t}</p>
        <div className="n-cab"><span className={'n-tile fam-' + fam}><Ic n={icono} /></span><div className="n-tit"><h3 id={'t-' + id}>{n.title}</h3><p className="suave chico">{tipo}</p></div>
          <button className="btn" data-editar aria-label={`Editar «${n.title}»`} onClick={() => abrir(id)}><Ic n="pencil" />Editar</button></div>
        {n.sin && <p className="alerta"><Ic n={SIN[0]} />{SIN[1]}</p>}
        <p className="cuerpo-l">{n.body}{n.sys && <span className="suave"> {n.sys}</span>}</p>
        {n.outs.length > 0 && <ul className="ops">{n.outs.map((u, i) => <li key={i}>{u.to ? <button onClick={() => ir(u.to, true)}><span>{u.label}</span><span className="va">{n.back.some(b => b.to === u.to) ? 'vuelve a ' : 'va a '}{t(u.to)}</span><Ic n="chevron-right" /></button> : <button onClick={() => abrir(id, i || undefined)}><span>{u.label}</span><span className="va falta">Falta elegir el paso</span><Ic n="chevron-right" /></button>}</li>)}</ul>}
        <div className="fin-l">{finales({ ...n, back: [] }, dest)}</div>
      </section>;
    })}
  </div>;
}, (a, b) => a.doc === b.doc);
