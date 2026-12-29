import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { Ic } from './mapa.jsx';

const llano = t => t.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().trim();

// «Lleva a»: lista con búsqueda (combobox de ARIA). Escribir filtra y las flechas señalan; solo Entrar o tocar una opción aplica.
export function Elegir({ i, etiqueta, valor, opciones, alElegir }) {
  const uid = useId(), campo = useRef(null), lista = useRef(null);
  const [q, setQ] = useState(null), [en, setEn] = useState(-1), abierta = q !== null; // q: lo escrito; null es cerrada
  const titulo = opciones.find(o => o.id === valor)?.title ?? '', busca = llano(q ?? ''), ven = abierta ? opciones.filter(o => llano(o.title).includes(busca)) : [];
  const abrir = () => { if (abierta) return; setQ(''); setEn(opciones.findIndex(o => o.id === valor)); };
  const cerrar = () => { setQ(null); setEn(-1); };
  const elegir = o => { cerrar(); if (o.id !== valor) alElegir(o.id); };

  // Va en la capa de arriba para que la hoja no la recorte. Se abre hacia donde hay más lugar.
  useLayoutEffect(() => {
    if (!abierta) return;
    const el = lista.current, poner = () => {
      const r = campo.current.getBoundingClientRect(), v = window.visualViewport, y0 = v?.offsetTop ?? 0, y1 = y0 + (v?.height ?? innerHeight), aba = y1 - r.bottom - 12, arr = r.top - y0 - 12, baja = aba >= 240 || aba >= arr;
      Object.assign(el.style, { left: r.left + 'px', width: r.width + 'px', maxHeight: Math.max(92, Math.min(320, baja ? aba : arr)) + 'px', top: baja ? r.bottom + 4 + 'px' : 'auto', bottom: baja ? 'auto' : innerHeight - r.top + 4 + 'px' });
    };
    el.showPopover(); poner();
    window.addEventListener('scroll', poner, true); window.addEventListener('resize', poner); window.visualViewport?.addEventListener('resize', poner);
    return () => { window.removeEventListener('scroll', poner, true); window.removeEventListener('resize', poner); window.visualViewport?.removeEventListener('resize', poner); };
  }, [abierta]);
  useEffect(() => { if (abierta) lista.current.querySelector('[data-en]')?.scrollIntoView({ block: 'nearest' }); }, [abierta, en, q]);

  const tecla = e => {
    if (e.nativeEvent.isComposing || e.metaKey || e.ctrlKey) return;
    const va = n => { e.preventDefault(); if (ven.length) setEn((n + ven.length) % ven.length); };
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { if (!abierta) { e.preventDefault(); abrir(); } else va(e.key === 'ArrowDown' ? en + 1 : en < 0 ? -1 : en - 1); }
    else if (e.key === 'Enter') { e.preventDefault(); if (!abierta) abrir(); else if (ven[en]) elegir(ven[en]); }
    else if (e.key === 'Escape' && abierta) { e.preventDefault(); e.stopPropagation(); cerrar(); }
  };
  return <div className="elegir">
    <label id={uid + 'e'} htmlFor={uid + 'c'}>{etiqueta}</label>
    <div className="caja-e"><input ref={campo} id={uid + 'c'} data-out={i} role="combobox" autoComplete="off" autoCapitalize="none" spellCheck={false} aria-autocomplete="list" aria-expanded={abierta} aria-controls={uid + 'l'}
      aria-activedescendant={ven[en] ? uid + 'o' + ven[en].id : undefined} placeholder={abierta ? titulo || 'Escribe para buscar' : 'Falta elegir el paso'} value={q ?? titulo}
      onClick={abrir} onBlur={cerrar} onKeyDown={tecla} onChange={e => { const t = abierta ? e.target.value : e.nativeEvent.data ?? ''; setQ(t); setEn(llano(t) ? 0 : -1); }} /><Ic n="chevron-down" /></div>
    <div ref={lista} popover="manual" className="opciones" onMouseDown={e => e.preventDefault()} hidden={!abierta}>
      <ul id={uid + 'l'} role="listbox" aria-labelledby={uid + 'e'}>{ven.map((o, k) => <li key={o.id} id={uid + 'o' + o.id} role="option" aria-selected={o.id === valor} data-en={k === en || undefined} onMouseMove={() => k !== en && setEn(k)} onClick={() => elegir(o)}><span>{o.title}</span>{o.id === valor && <Ic n="check" />}</li>)}</ul>
      <p role="status">{abierta && !ven.length ? 'Ningún paso tiene ese nombre.' : ''}</p></div>
  </div>;
}
