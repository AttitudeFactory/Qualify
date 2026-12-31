# Auditoría de diseño y código: qué cambiar según los datos

`[MEDIDO 2026-12-31 · código en 0a80dc68 · sin cambios en el producto]`

**Una sola propuesta pasó la prueba:** que el Planificador deje de leer dos veces la misma lista. Son
14 líneas y, con 200 piezas, el servidor carga esa pantalla un 37 % más rápido en los casos lentos
(p95). Lo que nota una persona es menos: la mediana en el navegador baja de 126 a 103 ms.

Al dividir `creative_state.py` no se detectó diferencia de rendimiento, y todavía no sabemos si hace
más rápidos a los agentes. En lo demás, los datos no justifican un cambio.

Los datos y los programas para repetir todo están en [`auditoria-codigo/`](auditoria-codigo/README.md).

## 1. Las tres propuestas principales

1. **Hacer H12, el Planificador.** Es la única con ganancia demostrada.
2. **Probar H01, dividir `creative_state.py` por temas, antes de decidir.** Primero 2 corridas de
   agentes y, si el costo es razonable, 24. No conviene dividirlo solo porque es grande.
3. **No optimizar las variables de «Crear pieza» (RL-22).** Ni quitando casi todo su costo la
   mejora superó el ruido.

## 2. Tabla ordenada

El retorno es la mejora ÷ (líneas × riesgo). El riesgo, de 1 a 3, es un juicio, no una medición.

### Quick wins

| Orden | Propuesta | Ganancia | Líneas | Riesgo | Retorno | Estado |
|---|---|---|---|---|---|---|
| 1 | H12 · pasar la lista ya leída | p95 −37 % | 14 | 1 | 2,64 | **pasa** |

### Big changes

| Propuesta | Lo que se sabe | Líneas | Riesgo | Estado |
|---|---|---|---|---|
| H01 · dividir `CreativeState` con mixins | Dividir todos los temas grandes dejaría 50 % menos de archivo por PR (mediana de 5). El prototipo solo movió `clip`: archivo 43 % más corto, sin diferencia de rendimiento detectada (ruido 48 %) | 8.626 movidas solo por `clip` | 2 | falta medir agentes |
| H04 · separar `MediaProducer` por tipo de pieza | Archivo 32 % más corto (mediana de 5 PR) | sin prototipo | — | falta medir agentes |

Las 15 opciones están en `opciones.csv`.

## 3. Fichas

### H12 · El Planificador lee dos veces la misma lista

- **Problema.** `load_week` (`Qualify/planner_provider.py:799`) pide las piezas que se pueden
  programar. Después llama a `list_unscheduled` (`planner/service.py:751`), que las vuelve a pedir.
- **Prueba.** 10 personas a ritmo humano, 200 piezas, 5 vueltas de cada versión, alternadas:

| | Antes | Después | Cambio | Vueltas que mejoran | Ruido (antes / después) |
|---|---|---|---|---|---|
| Cargar el Planificador en el servidor, p95 (**criterio**) | 574 ms | 362 ms | **−37 %** | 5 de 5 | 26 % / 21 % |
| Cargar el Planificador, mediana | 323 ms | 189 ms | −42 % | — | — |
| Actualizar la semana en el servidor, p95 | 506 ms | 291 ms | −42 % | 5 de 5 | 31 % / 45 % |
| Ver el Planificador en el navegador, p95 | 803 ms | 557 ms | −31 %, no supera el ruido | 4 de 5 | 25 % / 51 % |
| Ver el Planificador en el navegador, mediana | 126 ms | 103 ms | −18 % | — | — |
| Consultas al cargar | 57 | 42 | −15 | — | — |
| Memoria del servidor | 399,9 MB | 400,2 MB | igual | — | — |

- **Lo que no se cumplió.** Con 60 piezas también mejoró en las 5 vueltas (381 a 227 ms), pero el
  ruido llegó a 96 %: por sí sola, esa prueba no alcanza. Un primer intento con 200 piezas dio −33 %
  con ruido de hasta 73 % y tampoco pasó. Por eso se repitió con grabaciones más largas y el
  mismo indicador. El límite de
  20 % sí estaba escrito antes; que el indicador fuera este se eligió al ver ese primer intento.
- **Con la máquina saturada** la carga en el servidor solo baja 12 % (ruido 38 %) y el navegador no
  mejora (+2 %).
- **La lista repetida trae como máximo 100 piezas**, aunque el negocio tenga 200.
- **Opciones.** Dejar como está, o pasar la lista ya leída. No hace falta caché ni un patrón nuevo.
- **Esfuerzo.** 11 líneas agregadas y 3 quitadas, en 2 archivos. El prototipo da el mismo resultado
  que el código actual en 4.760 pruebas, 868 de ellas con base de datos.
- **Riesgo: bajo.** No cambia la regla que decide qué está pendiente ni nada que publique. Las dos
  listas salen ahora de una sola lectura. Todavía no hay una prueba que cuente las lecturas.
- **Para volver atrás:** revertir el commit.
- **Para que no regrese:** una prueba que cuente cuántas veces se lee la lista en una carga.

### H01 · `CreativeState` concentra casi todo «Crear pieza» (RL-23, m-25398486)

- **Problema.** 21.108 líneas, 1.258 métodos y 519 campos. Es el 27 % del enredo (líneas × commits)
  del código de producción y lo tocaron 124 PR en 60 días. Está todo mezclado: varios temas usan 390
  de los 518 campos en uso.

| Opción | Resultado |
|---|---|
| Dejarlo | Referencia |
| Guardar variables en caché | No pasa: ver H02 |
| Dividir en archivos con mixins | No se detectó diferencia de rendimiento. **Falta medir agentes** |
| Estados independientes y servicios | Poca base: solo `kit` se separa fácil (273 líneas). `clip`, el tema grande, comparte el 83 % de sus campos |

- **Prototipo.** Movió el tema `clip` (8.626 líneas) a otro archivo, con el mismo contenido. Las
  variables, los eventos y las dependencias quedaron idénticos.
- **Rendimiento.** El p95 de todos los eventos del recorrido por «Crear pieza» pasó de 106 a
  141 ms, con 48 % de ruido y 3 de 5 vueltas mejores. No hay ganancia ni pérdida demostrada, pero
  **con ese ruido no se puede descartar una pérdida moderada**. La memoria no cambia.
- **Costo que no estaba previsto.** Fallan 92 de 5.309 pruebas. En 91, la prueba reemplaza funciones
  por su ubicación vieja; con la ubicación nueva pasan. La otra es una lista de archivos permitidos.
  Hay que ajustar 9 archivos de pruebas.
- **La duda importante.** Dividir acorta el archivo, pero no el código que hay que entender: por
  definición, ese es el mismo. Si los agentes ya leen solo la parte que necesitan, la ganancia
  puede ser cero. Solo se sabe con el experimento de la sección 6.
- **Se paga en:** no se puede calcular hasta medir a los agentes. Hay que sumar los conflictos con
  los PR abiertos: el archivo recibe unos 2 al día.
- **Para volver atrás:** revertir el movimiento, que es mecánico. Se complica si ya hay PR encima.
- **Para que no regrese:** una prueba en CI que no deje crecer el archivo.

### H04 · `MediaProducer` y su función `_clip`

- **Problema.** 6.088 líneas. `_clip` tiene 661 y es la función más compleja de estos archivos (149).
- **Dividir `_clip` en pasos: descartada.** Ninguno de los 5 PR se ahorraba leer líneas,
  porque ninguno tocó esa función. Con estos PR no se sabe si ayudaría a los que sí la cambian.
- **Separar por tipo de pieza:** pasa el filtro (−32 % del archivo en 4 de 5 PR), con la misma duda
  que H01. No tiene prototipo, así que va después de H01.
- **Riesgo, si se hace:** este código genera piezas que cuestan dinero. Necesita más cuidado que H01.

### H02 · Variables que se recalculan siempre (RL-22, m-25398481)

- **Medido.** Las 36 que se recalculan (34 propias y 2 más) suman unos 0,3 ms en cada cambio de pantalla. Las 5 más costosas suman 0,12 ms:
  `reel_edit_preview`, `gen_exhausted`, `reel_merge_shown`, `video_seconds_notice` y
  `reel_edit_index`.
- **Límite de la mejora.** Se probó no recalcular ninguna salvo las 3 del botón de avanzar, algo que no
  se puede publicar porque la pantalla dejaría de actualizarse. Cargar «Crear pieza» en el servidor
  bajó 21 % (5 de 5 vueltas) con 44 % de ruido, y entrar en el navegador subió 6 %. No pasa.
- **Límite.** El recorrido fue el de imagen: no abre el editor de reels, y varias de estas variables
  son de reels.
- **Conclusión:** por ahora no hay datos que justifiquen RL-22. Guardar solo 5 tendría que ganar menos.

### H09 y H10 · Demoras que ya no aparecen

- **Abrir un chat con 10 personas:** mediana de 273 ms y p95 de 582 ms. No se repitieron los 3,1 a
  5,2 s escritos antes, que se midieron en un Mac con otros trabajos.
- **Inicio con 200 piezas:** p95 de 411 ms en el navegador. Antes de RL-25 llegaba a 5 s. Con la
  máquina saturada sube a 1,9 s.
- **Conclusión:** no hay nada que arreglar por ahora.

### H11 · Más hilos

Con 16 en vez de 6, abrir un chat empeora 30 % y solo mejora en 1 de 5 vueltas. Con 200 piezas, unas
lecturas mejoran y otras empeoran. Descartada.

## 4. Lo que estaba escrito, frente a los datos

| Lo escrito | Resultado |
|---|---|
| Los hilos no son el límite (`medicion-rendimiento-usuarios-simulados.md`) | **Confirmado** en esta prueba: más hilos no ayudan de forma clara |
| Los 6 hilos eran una sospecha ya descartada (`epica-rendimiento-entorno-local.md`) | **Confirmado** para 10 personas |
| RL-25 corrigió la demora con 200 piezas | **Confirmado**: de hasta 5 s a 0,4 s. Los equipos son distintos, así que no es una resta exacta |
| Abrir un chat tarda 3,1 a 5,2 s con 10 personas | **No se repite** en Linux con 2 núcleos |
| RL-22: revisar las 34 variables | **Revisado, sin respaldo para cambiarlas**: el límite de la mejora no supera el ruido |
| Un mixin divide el archivo, pero conserva sus variables (`qualify-reflex`) | **Confirmado**: el estado queda idéntico |
| Un estado separado no evita bloqueos (`qualify-reflex`) | **Sin validar**: no se hizo ese prototipo |
| `CreativeState` no debe crecer | **Sin validar** como mejora para agentes; en rendimiento no se detectó diferencia |
| `gc.freeze` acorta las pausas, sin ganancia demostrada en el tiempo total | **Sin validar** aquí |
| Un proceso alcanza; para más hace falta Redis (`docker-compose.prod.yml`) | **Sin validar**: solo se probó con uno |

No hay un ADR que explique por qué `CreativeState` tiene esta forma. Tampoco había una medición de
«Crear pieza»: ahora sí. Entrar tarda 105 ms de mediana y 376 ms de p95.

## 5. Descartado, código sin uso y límites

**Descartado por no acortar lo suficiente** (mínimo: −30 % en 3 de 5 PR): H03 servicio de contenido
(−17 %), H05 pantallas del generador (−24 %), H06 asistente de marca (−19 %), H07 menú de WhatsApp
(−10 %) y H08 chats de WhatsApp (−11 %).

**Código sin uso:** `_create_form()` y `_create_blocked()` (`Qualify/creative_pages.py:790` y `:902`).
Un comentario dice que se guardan a propósito para más adelante; solo los nombra una prueba.

**Para revisar aparte:** al reiniciar, el servidor muchas veces no cerró en 12 segundos. Sin nadie
conectado cerró en 2. No se buscó la causa ni se comprobó si pasa en producción.

**Límites de estas mediciones**

- Se hicieron en un contenedor con 2 núcleos para el servidor, como producción, pero no en
  producción. No sabemos cuántos negocios tienen 200 piezas ni cuántas personas entran a la vez.
- Son 1 navegador real y 9 personas grabadas.
- Dos clics de «Crear pieza» no respondieron en 15 s, uno en cada versión. No se encontró la causa.
- No se midió crear una pieza de principio a fin: eso usa proveedores pagados.
- `main` ya tiene 35 commits más que el código medido. Ninguno toca los dos archivos de H12, pero las
  demás cifras son del código medido.
- Los límites de 20 %, 25 %, 30 % y 400 líneas son acuerdos, no datos.

## 6. Experimento con agentes: preparado, sin correr

**Pregunta:** ¿un agente hace la misma tarea con 25 % menos tokens o minutos si `creative_state.py`
está dividido?

1. **Piloto: 2 corridas**, una por versión, de la misma tarea. Sirve para conocer el costo real.
2. **H01: 24 corridas** (4 tareas × 3 veces × 2 versiones), alternadas.
3. **H04: otras 24**, solo si H01 gana. Primero hay que hacer su prototipo.

**Costo de referencia:** unos US$0,67 por corrida; US$1,3 el piloto, US$16 H01 y US$32 las 48. Sale
de una sesión de lectura de hoy a precio de Sonnet. Escribir código y correr pruebas costará más, y
el piloto dirá cuánto.

**Tareas.** Son PR ya integrados. `medicion/tareas_experimento.py` comprobó que sus pruebas fallan
con el código viejo y pasan con el nuevo:

| Área | Listas | Hay que decirle al agente los nombres que esperan las pruebas |
|---|---|---|
| H01 | `7486a51ab`, `347aa7e5a` | `a2faf862f`, `eaf27bfce` |
| H04 | `8eb477c6c`, `98b309e13` | `86e445d68`, `3581ed21d` |

En la versión dividida hay que ajustar antes las pruebas de `7486a51ab`: 17 de 22 usan la ubicación
vieja. Cada corrida empieza en una sesión limpia, sin saber que es un experimento y sin el historial
posterior de git, donde está la respuesta.

**Gana si** la mediana de tokens o de minutos baja al menos 25 %, la otra no sube y no hay más fallos.
