// Ordenar tarda más de un segundo en un menú grande. Corre aparte, en un Web Worker, para no detener la pantalla.
import { best } from './calculo.js';
import { preparar } from './modelo.js';
self.onmessage = ({ data: { id, crudo } }) => self.postMessage({ id, L: best(preparar(crudo)) });
