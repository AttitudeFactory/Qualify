# Auditoría de diseño y código: qué cambiar según los datos

`[MEDIDO 2026-12-31 · código en 0a80dc68 · H12 en producción desde el 2027-01-01]`

**Una sola propuesta pasó la prueba:** que el Planificador deje de leer dos veces la misma lista. Son
14 líneas y, con 200 piezas, el servidor carga esa pantalla un 37 % más rápido en los casos lentos
(p95). Lo que nota una persona es menos: la mediana en el navegador baja de 126 a 103 ms.

**Ya está en producción** desde el 2027-01-01 ([PR 1353](https://github.com/AttitudeFactory/Qualify/pull/1353)).
Las cifras son del prototipo, en un entorno de prueba: no se ha medido la mejora en producción.

Al dividir `creative_state.py` no se detectó diferencia de rendimiento. Tampoco apareció una ventaja
clara para los agentes en la prueba piloto, de una corrida por versión: alcanza para no invertir más
ahora, no para descartarla. En lo demás, los datos no justifican un cambio.

Los datos y los programas para repetir todo están en [`auditoria-codigo/`](auditoria-codigo/README.md).

## 1. Las tres propuestas principales

1. **Hacer H12, el Planificador. Hecho**
   ([m-25460656](https://project.larksuite.com/5h2wsx/issue/detail/25460656)). Es la única con
   ganancia demostrada.
2. **Dejar H01 como está: no dividir `creative_state.py` por ahora, ni pagar las 24 corridas.** En el
   piloto los agentes leyeron menos del 6 % de esa clase, así que acortar el archivo ahorra poco
   (sección 6).
3. **No optimizar las variables de «Crear pieza» (RL-22).** Ni quitando casi todo su costo la
   mejora superó el ruido.

## 2. Tabla ordenada

El retorno es la mejora ÷ (líneas × riesgo). El riesgo, de 1 a 3, es un juicio, no una medición.

### Quick wins

| Orden | Propuesta | Ganancia | Líneas | Riesgo | Retorno | Estado |
|---|---|---|---|---|---|---|
| 1 | H12 · pasar la lista ya leída | p95 −37 % | 14 | 1 | 2,64 | **pasa; hecho** |

### Big changes

| Propuesta | Lo que se sabe | Líneas | Riesgo | Estado |
|---|---|---|---|---|
| H01 · dividir `CreativeState` con mixins | Dividir todos los temas grandes dejaría 50 % menos de archivo por PR (mediana de 5). El prototipo solo movió `clip`: archivo 43 % más corto, sin diferencia de rendimiento detectada (ruido 48 %) | 8.626 movidas solo por `clip` | 2 | piloto sin ventaja clara; en pausa |
| H04 · separar `MediaProducer` por tipo de pieza | Archivo 32 % más corto (mediana de 5 PR) | sin prototipo | — | en pausa, sin medir agentes |

Las 15 opciones están en `opciones.csv`.

## 3. Fichas

### H12 · El Planificador lee dos veces la misma lista (m-25460656)

- **Estado.** En producción desde el 2027-01-01 ([PR 1353](https://github.com/AttitudeFactory/Qualify/pull/1353)).
  La versión final tiene 17 líneas agregadas y 4 quitadas; lo que sigue describe el código y el
  prototipo medidos.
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
  listas salen ahora de una sola lectura.
- **Para volver atrás:** revertir el commit.
- **Para que no regrese:** `test_loading_the_week_reads_the_schedulable_posts_once`
  (`Qualify/test_waiting_counts.py`) falla si una carga lee la lista más de una vez.

### H01 · `CreativeState` concentra casi todo «Crear pieza» (RL-23, m-25398486)

- **Problema.** 21.108 líneas, 1.258 métodos y 519 campos. Es el 27 % del enredo (líneas × commits)
  del código de producción y lo tocaron 124 PR en 60 días. Está todo mezclado: varios temas usan 390
  de los 518 campos en uso.

| Opción | Resultado |
|---|---|
| Dejarlo | Referencia |
| Guardar variables en caché | No pasa: ver H02 |
| Dividir en archivos con mixins | No se detectó diferencia de rendimiento. Con agentes, el piloto no mostró una ventaja clara |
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
  definición, ese es el mismo. El piloto apunta a eso: los agentes ya leen solo la parte que
  necesitan (sección 6).
- **Se paga en:** no se puede calcular con una corrida por versión. Hay que sumar los conflictos con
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

Con 16 en vez de 6, abrir un chat salió 30 % más lento, con un ruido de 34 %, y solo mejoró en 1 de 5
vueltas: no se demostró una mejora ni un daño. Con 200 piezas, unas lecturas mejoran y otras empeoran.
Descartada por falta de ganancia.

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
- `main` siguió avanzando desde el código medido y las cifras son de ese código. La excepción son dos
  filas de `filtro_agentes.csv` (H07 y H08), que usan los PR 1328 y 1317, posteriores; con los PR de
  antes las medianas son las mismas.
- Los límites de 20 %, 25 %, 30 % y 400 líneas son acuerdos, no datos.

## 6. Experimento con agentes: piloto hecho, 24 corridas en pausa

**Pregunta:** ¿un agente hace la misma tarea con 25 % menos tokens o minutos si `creative_state.py`
está dividido?

**Piloto (2026-12-31).** Dos agentes Sonnet repitieron el PR `7486a51ab` con el mismo encargo, cada
uno en una copia sin historial. Una tenía el archivo como estaba antes de ese PR y la otra, `clip`
separado con el prototipo.

| | Archivo actual | Dividido | Cambio |
|---|---|---|---|
| Pruebas del PR real que pasan | 38 de 38 | 38 de 38 | igual |
| Fallos nuevos en las pruebas del área¹ | 0 | 0 | igual |
| Tiempo hasta empezar a escribir | 110 s | 105 s | −5 % |
| Líneas de la clase leídas por rango² | 604 | 969 | +60 % |
| Tokens procesados | 1,29 M | 1,09 M | −15 % |
| Tokens escritos | 22.062 | 21.251 | −4 % |
| Costo | US$0,70 | US$0,96 | +36 % |
| Tiempo total | 3,5 min | 15,2 min | no comparable³ |

¹ Son 115 archivos de pruebas. Los dos agentes adaptaron igual 3 pruebas que el PR real dejó
intactas; sin ese ajuste fallan en las dos versiones.
² `creative_state.py` más los archivos que salen de él. Sin contar lo que mostraron las búsquedas.
³ El segundo agente decidió correr todas las pruebas de `Qualify/`: 12 de sus 15 minutos fueron
espera. Eso además venció la caché y sumó unos US$0,32. Sin esa espera habría costado unos US$0,64.

**Qué dice.** Ninguno abrió el archivo entero: buscaron y leyeron rangos, entre 3 % y 5 % de la clase.
El filtro de la sección 5 supone que un archivo más corto se lee menos, y aquí no pasó. La baja de
15 % en tokens no viene de esa clase, porque la versión dividida leyó más de ella.

**Qué no dice.** Una corrida por versión no separa el efecto de la suerte: qué pruebas corre cada
agente pesó más que el archivo. Por eso `opciones.csv` sigue sin cifras de agentes.

**Si se retoma, las 24 corridas** de H01 (4 tareas × 3 veces × 2 versiones) costarían entre US$17 y
US$23 según el piloto. Antes hay que fijar qué pruebas corre el agente, para que la espera no decida
el resultado, y buscar tareas.

**Corrección.** La versión anterior de esta sección daba 8 PR como tareas posibles. Se había comprobado
que sus pruebas servían, pero no que tocaran el archivo por dividir. De los 4 de H01 solo lo tocan
`7486a51ab`, ya usado, y `eaf27bfce`, al que hay que agregarle los nombres que esperan las pruebas:
faltan dos. De los 4 de H04 ninguno toca `media.py`: faltan todos.

**Cuándo retomarlo:** si los agentes empiezan a fallar o a rehacer trabajo por no encontrar algo en ese
archivo. H04 iba después de H01, así que también queda en pausa.

**Gana si** la mediana de tokens o de minutos baja al menos 25 %, la otra no sube y no hay más fallos.
