// Estado que cambia seguido (mouse encima, foco, paso que se mueve). Cada tarjeta escucha solo lo suyo.
import { useSyncExternalStore } from 'react';
const vacio = { hov: null, foc: null, sel: null, edit: null, mov: null, choca: false };
let s = vacio;
const oyen = new Set();
export const ui = { get: () => s, set: p => { if (Object.keys(p).every(k => s[k] === p[k])) return; s = { ...s, ...p }; oyen.forEach(f => f()); }, limpiar: () => ui.set(vacio) };
export const useUi = f => useSyncExternalStore(c => { oyen.add(c); return () => oyen.delete(c); }, () => f(s));
