# Mapa del menú con React Flow

Maqueta para probar el design system con `@xyflow/react` 13.1.0. No es código de producto.

Para volver a crear `../react-flow.html`:

```bash
npm ci --ignore-scripts && npm run build
```

- `src/calculo.js`, `tokens.css`, `mapa.css` e `iconos.svg` salen de `preview.html` sin cambios. Si cambias uno, cambia también la maqueta.
- `src/obrero.js` y `orden.js`: ordenan el mapa fuera del hilo de la página. El obrero va dentro del HTML y funciona sin servidor.
- `src/modelo.js`: destinos, consecuencias de un cambio y dónde cabe un paso.
- `src/trazar.js`: líneas después de mover o conectar. No cambia la posición de ningún paso.
- `src/mapa.jsx`, `lista.jsx` y `panel.jsx`: el mapa, la lista (vista inicial en celular y tableta) y el editor. `app.jsx` los une y guarda lo que se puede deshacer.
- `src/elegir.jsx`: la lista con búsqueda de «Lleva a». Escribir y las flechas no cambian nada; solo aplica Entrar o tocar una opción.
- `src/grupos.jsx`: los grupos que se ven con el mapa muy lejos.
- `src/ajustes.css`: lo que React Flow pide distinto a la maqueta. `pagina.css`: todo lo que rodea al mapa.
- `LICENCIAS.txt`: avisos de licencia; también van dentro del HTML.

Reglas que no se deben perder: solo «Ordenar el mapa» cambia los pasos de lugar; mover el mapa, acercarlo o arrastrar un paso no avisa al servidor; soltar, conectar, guardar un nombre, ordenar o deshacer avisa una vez.

Cómo se dibuja según el acercamiento (`lejos` y `grupos` en `calculo.js`): desde 0.78, la tarjeta completa; por debajo, una tarjeta simple con ícono, nombre y marca de aviso; por debajo de 0.3, grupos. Un grupo reúne los pasos del mismo carril y el mismo tramo de columnas; hay de 1 a 6 tramos, uno por cada 155 px de mapa en pantalla. Nada de esto cambia posiciones.

Al ordenar, todo paso al que no se llega desde una entrada va al carril «Pasos sueltos», abajo, y «Saludo» queda en la primera columna de pasos. Si alguien está moviendo un paso cuando el orden termina, el orden espera a que lo suelte.
