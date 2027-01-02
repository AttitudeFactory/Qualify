# Rendimiento de la app con usuarios simulados

`[MEDIDO 2026-12-24 a 2026-12-27 · m-25398469 (RL-15), m-25408094 (RL-26), m-25408095 (RL-27) y m-25414577 (RL-29)]` · Épica:
[Rendimiento y entorno local](epica-rendimiento-entorno-local.md)

## Resumen

- **Los hilos no son el límite.** La espera p95 fue de 5 a 10 ms con 60 piezas por negocio; el
  objetivo era menos de 50 ms.
- **El servidor se pausa.** Con 5 usuarios a la vez o más, el p99 de la pausa del event loop fue
  de 200 a 500 ms; el objetivo es menos de 100 ms. La causa principal es el recolector de memoria
  de Python: suma el 89,7 % del tiempo en pausas de 100 ms o más. Con el equipo ocupado en otras
  cosas su parte baja mucho. RL-28 corrigió lo que más lo disparaba. Ver «Qué pausa el servidor».
- **Más piezas, pantallas más lentas.** La lista de piezas hacía tres consultas por pieza: con 200
  piezas, los datos de Inicio tardaban hasta 5 s. RL-25 lo corrigió el 2026-12-25 (commit
  `c4d0d989`): ahora usa un número fijo de consultas. Con ese cambio, la
  [auditoría de diciembre](auditoria-diseno-codigo-2026-12.md) midió un p95 de 411 ms en el
  navegador con 200 piezas, en otro equipo.
- **Algunos toques en un chat no abrían los mensajes.** Fallaba la app: al volver a «Por responder»
  la lista bajaba de golpe y el toque caía en otra cosa. Corregido en RL-27: 460 de 460 toques
  abrieron su chat. Ver «Chats que no abrían».

## Por qué con usuarios simulados

El plan era leer una semana de uso real en producción. Hoy no hay clientes usando la app, así que
esa semana no mostraría nada útil. El fundador decidió el 2026-12-24 medir con pruebas
automatizadas, en un repositorio aparte de Qualify.

## Cómo se midió

- Código de Qualify en el commit `7dcbb80`, con imágenes construidas como las de producción y un entorno Docker
  aislado: base de datos, Redis y red propios, sin claves de proveedores y con negocios inventados
  (50 chats de 20 mensajes y 12 productos cada uno).
- Cada usuario simulado es un navegador que entra a su propio negocio y recorre Inicio, Por
  responder, Planificador y Galería.
- Cada corrida dura 2 minutos. Los números de la app salen de `runtime.metrics`, los mismos
  registros que tiene producción.
- El repositorio de pruebas es el repositorio privado `AttitudeFactory/qualify-automation`.
  Comandos, desde su carpeta:

```bash
uv run qa build --repo <carpeta de Qualify> --ref 7dcbb80
uv run qa up && uv run qa check
uv run qa seed --users 10 --pieces 60
uv run qa run --users 5 --minutes 2
uv run qa report
uv run qa down
```

## Resultados

Tiempos en milisegundos. Los p95 y p99 de la app son el límite superior de su rango: «300» quiere
decir «300 o menos». El nombre de cada corrida es la fecha y hora de su informe, en UTC-3.

### Con más usuarios (60 piezas por negocio)

| Corrida | Usuarios | Pasos / fallos | Pausa del servidor, p99 (máx.) | Espera de hilos, p95 | Conexiones a la base | Galería, p95 | Planificador, p95 |
|---|---|---|---|---|---|---|---|
| 20261224-233207 | 5 | 174 / 0 | 200 (396) | 5 | 13 | 700 | 500 |
| 20261224-234208 | 5 | 174 / 0 | 300 (431) | 5 | 13 | 500 | 700 |
| 20261224-233506 | 8 | 271 / 0 | 300 (553) | 7 | 15 | 1000 | 2000 |
| 20261224-234507 | 8 | 269 / 0 | 500 (555) | 10 | 15 | 2000 | 2000 |
| 20261224-233807 | 10 | 316 / 2 | 500 (529) | 10 | 16 | 2000 | 2000 |

Lo que esperó el usuario en la pantalla más lenta (Inicio), p95: 355 y 365 ms con 5 usuarios, 776
y 710 ms con 8, y 1136 ms con 10.

### Con más piezas (5 usuarios)

| Corrida | Piezas | Pasos / fallos | Pausa del servidor, p99 (máx.) | Espera de hilos, p95 | Galería, p95 | Inicio, p95 | Contador de pendientes, p95 | Envío de Galería |
|---|---|---|---|---|---|---|---|---|
| 20261224-235006 | 20 | 172 / 0 | 300 (859) | 7 | 200 | 500 | 300 | 154 KB |
| 20261224-235507 | 60 | 158 / 2 | 500 (1280) | 10 | 2000 | 2000 | 700 | 483 KB |
| 20261225-000006 | 200 | 168 / 0 | 300 (638) | 20 | 3000 | 5000 | 2000 | 1,5 MB |

La corrida de 60 piezas de esta tabla coincidió con otros trabajos del computador, que llegó al
97 % de uso. Para comparar por número de piezas sirven mejor las dos de 5 usuarios de la tabla
anterior.

## Objetivos

| Objetivo | Hoy | ¿Se cumple? | Valor que queda |
|---|---|---|---|
| Espera de hilos, p95 | 5 a 20 ms | Sí | Menos de 50 ms |
| Pausa del event loop, p99 | 200 a 500 ms con 5 usuarios o más | **No** | Menos de 100 ms |
| Conexiones a la base | 13 a 16 | Sí | Menos de 70 |
| Memoria libre del servidor | Sin medir: no se puede comprobar en un Mac | Sin dato | Más de 500 MB |

## Qué se decide con esto

| Historia | Decisión | Dato |
|---|---|---|
| RL-16 — más hilos | Se cierra sin hacer | Espera p95 de 5 a 20 ms, bajo el límite de 50 ms |
| RL-17 — hilos aparte para proveedores | Sigue en Backlog | Las pruebas no llaman a proveedores |
| RL-18 — tiempo máximo por consulta | Sigue en Backlog | La consulta más lenta entre las 20 que más tiempo sumaron tardó 52 ms: nada se acerca a un tope de segundos, con pocos datos |
| RL-20 — índice de mensajes | Sigue en Backlog | Contar los mensajes recibidos tardó de 1 a 3 ms de media (máx. 20 ms), con 1.000 mensajes por negocio. Falta el EXPLAIN con datos reales |
| RL-21 — `/r2media` desde `api` | Sigue en Backlog | Las pruebas no cargan imágenes de R2 |
| RL-22 y RL-23 — Crear pieza | Siguen en Backlog | Las pruebas no abren «Crear pieza» |

Trabajo nuevo, en este orden:

1. **RL-25** ([m-25408088](https://project.larksuite.com/5h2wsx/issue/detail/25408088)): leer las
   piezas en pocas consultas y no tres por pieza. Hecha y vuelta a medir el 2026-12-31.
2. **RL-26** ([m-25408094](https://project.larksuite.com/5h2wsx/issue/detail/25408094)): encontrar
   qué pausa el servidor. Hecha: el resultado está en «Qué pausa el servidor», y sus dos arreglos
   son RL-28 y RL-29.
3. **RL-27** ([m-25408095](https://project.larksuite.com/5h2wsx/issue/detail/25408095)): chats que
   no abrieron en las pruebas. Hecha: el resultado está en «Chats que no abrían».

La pausa de merges de rendimiento queda levantada: protegía la semana de uso real que ya no se
mide.

## Chats que no abrían

`[MEDIDO 2026-12-26 · m-25408095 (RL-27)]`

**Qué pasaba.** Si el dueño salía de «Por responder» con un chat abierto y volvía por el menú, la
app mostraba primero el chat viejo y lo cerraba 0,1 a 0,2 s después. Al cerrarlo reaparecían los
avisos de arriba y la lista bajaba unos 520 px. Un toque hecho en ese momento caía en un aviso, no
en el chat.

**Evidencia.** En una corrida de 9 minutos con 5 usuarios, 5 de 355 toques no abrieron su chat. En
los cinco, el toque cayó en un aviso y el navegador no envió al servidor la orden de abrir. Otros
8 tardaron más de 10 s, pero sí llegaron: eso es carga, no este fallo. El salto se repitió en 8 de
8 vueltas con un solo usuario.

**El arreglo.** El chat se oculta al salir, así que la lista aparece ya en su sitio. Además, un
toque hecho antes de que la app lea las cuentas ya no se pierde, y el último toque gana sobre uno
anterior que siga cargando.

| Prueba con el arreglo (commit `497b7bd`) | Resultado |
|---|---|
| 3 corridas seguidas de 10 usuarios, 5 minutos cada una | 460 de 460 toques abrieron su chat |
| Tocar un chat justo al volver, en computador y en tamaño de teléfono | 24 de 24 abiertos a los 5 s |

**Lo que sigue lento.** Con 10 usuarios a la vez en este equipo, abrir un chat tardó de 0,5 a 0,7 s
de mediana y de 3,1 a 5,2 s de p95. Al volver con «atrás» a un chat, la lista se ve cerca de 0,1 s
antes del chat.

## Qué pausa el servidor

`[MEDIDO 2026-12-25 · m-25408094 (RL-26)]`

Python libera memoria con un recolector. De vez en cuando hace una revisión completa, y mientras
la hace la app entera se detiene para todos los usuarios. En las pruebas cada revisión completa
duró entre 300 y 430 ms de media, según la corrida, y la más larga 651 ms.

**Cómo se midió.** Código de Qualify en el commit `5c4833b`, 60 piezas por negocio y corridas de 2
minutos con 5 y 8 usuarios simulados. Un registro de pausas, que solo se enciende en el entorno de
pruebas (`qa up --trace-pauses` y `qa pauses`), guarda qué código corría cuando la app dejaba de
responder. No está en la imagen de Qualify ni en producción.

### Causas

Once corridas sin cambios: 158 pausas de 100 ms o más, que suman 55,9 s. Una pausa puede repartirse
entre varias causas.

| Causa | Función | Pausas | Suma | Parte |
|---|---|---|---|---|
| Revisión completa del recolector de memoria | `gc`, generación 2 | 136 | 50,1 s | 89,7 % |
| Sin explicar | — | 46 | 3,8 s | 6,7 % |
| Crear pieza | `CreativeState` y `generator_steps` | 6 | 0,5 s | 0,9 % |
| Servidor web, sin una función de la app | `run_granian_backend_prod` | 16 | 0,4 s | 0,7 % |
| Consultas a la base en otro hilo | `tenant_session`, `MeasuredPool.connect` | 3 | 0,3 s | 0,6 % |
| Preparar el envío al navegador | `json_dumps`, `build_delta` | 1 | 0,3 s | 0,5 % |
| Galería | `GalleryState.load` | 1 | 0,2 s | 0,4 % |
| Limpieza de sesiones, sin contar el recolector | `_purge_expired_states` | 3 | 0,2 s | 0,3 % |
| Otras | — | 8 | 0,1 s | 0,2 % |

El tiempo del recolector sale de la hora de inicio y fin de cada revisión. El reparto entre las demás
filas es aproximado: se corrigió el 2026-12-25 por un error de la herramienta, que contaba parte de
esas revisiones también como tiempo de otra función. Una pausa de 1,0 s que figuraba como «computador
ocupado» pasó a «sin explicar», porque no hay una medida que lo pruebe.

Con 5 usuarios el recolector suma el 93,9 % (6 corridas) y con 8 usuarios el 86,9 % (5 corridas).

**Corridas de comprobación.** El mismo día se hicieron seis más, con la herramienta corregida. En
conjunto el recolector suma el 45,9 %, porque depende de lo ocupado que esté el equipo:

| Usuarios | Recolector | Parte | Equipo |
|---|---|---|---|
| 5 | 3,0 s | 99,8 % | sin otra prueba a la vez |
| 8 | 2,9 s | 85,1 % | sin otra prueba a la vez |
| 8 | 3,9 s | 90,7 % | sin otra prueba a la vez |
| 5 | 1,7 s | 45,2 % | una revisión de código con pruebas a la vez |
| 8 | 3,0 s | 25,7 % | carga de 20 al terminar, sin saber de qué programa |
| 8 | 3,0 s | 25,0 % | otras pruebas de carga a la vez |

En las tres últimas aparecen muchas pausas repartidas entre funciones sin relación. Lo más probable es
que falte CPU, pero no está demostrado. Para comparar un arreglo, conviene mirar los segundos del
recolector y descartar las corridas con el equipo ocupado.

### Qué dispara las revisiones completas

Cada 2 segundos, Reflex limpia las sesiones vencidas. Cuando se hizo esta prueba, listaba todos los
archivos de sesión y creaba un objeto de Python por archivo; `Qualify/state_keepalive.py` guarda hasta
7 días los de una sesión iniciada. Esos objetos hacían que Python llegara antes a la siguiente revisión
completa. RL-28 lo corrigió: ver «Después de RL-28».

Para comprobarlo se agregaron 5.000 archivos de sesión y se repitió la prueba:

| Usuarios | Archivos de sesión | Revisiones completas | Disparadas por la limpieza | Pausas de 100 ms o más |
|---|---|---|---|---|
| 8 | 1.424 | 8 | 6 | 5,6 s |
| 8 | 6.424 | 41 | 38 | 13,1 s |
| 5 | 1.879 | 8 | 8 | 3,0 s |
| 5 | 6.879 | 31 | 31 | 7,3 s |

En la primera fila, 2 de los 5,6 s son una sola pausa que el recolector no explica.

### Después de RL-28

Desde RL-28 (m-25414576) la limpieza recorre los archivos uno por uno, sin tenerlos todos en memoria.
Corre igual de seguido y borra los mismos archivos. Medido el 2026-12-26 con corridas de 2 minutos: una
ronda del código anterior (`8ac83479d`) y dos del nuevo (`1c3c9be62`).

| Usuarios | Archivos de sesión | Revisiones completas, antes | Después | Recolector, antes | Después |
|---|---|---|---|---|---|
| 8 | 1.408 | 8 | 1 y 1 | 3,9 s | 0,6 y 0,5 s |
| 5 | 1.858 | 7 | 1 y 0 | 2,8 s | 0,4 y 0 s |
| 8 | 6.408 | 40 | 1 y 1 | 16,0 s | 0,5 y 0,5 s |
| 5 | 6.858 | 31 | 0 y 0 | 7,6 s | 0 y 0 s |

- Las columnas del recolector suman solo su parte en pausas de 100 ms o más.
- Antes, la limpieza disparó 83 de las 86 revisiones completas. Después hubo 5 en ocho corridas, y una
  la disparó el repaso de cada minuto que protege las pestañas abiertas.
- Cada revisión completa siguió durando de 0,4 a 0,6 s. RL-29 la acortó: ver «Después de RL-29».
- La primera corrida del código nuevo, con 8 usuarios, tuvo 33 pausas que suman 8,1 s: 0,6 s son del
  recolector y el resto se reparte entre funciones sin relación, como cuando el equipo está ocupado. La
  repetición tuvo una pausa de 0,5 s.

### Acortar cada revisión

Al arrancar, la app carga unos 630.000 objetos que casi nunca se liberan y que cada revisión vuelve
a recorrer. `gc.freeze` los saca de la revisión. Se probó con una corrida por caso:

| Usuarios | Archivos de sesión | Media por revisión, hoy | Con `gc.freeze` | Pausas de 100 ms o más, hoy | Con `gc.freeze` |
|---|---|---|---|---|---|
| 8 | 1.424 | 375 ms | 52 ms | 5,6 s | 1,3 s |
| 5 | 1.879 | 358 ms | 74 ms | 3,0 s | 4,3 s |
| 8 | 6.424 | 310 ms | 61 ms | 13,1 s | 4,5 s |
| 5 | 6.879 | 241 ms | 46 ms | 7,3 s | 0,2 s |

Cada revisión se acorta siempre. **El tiempo total no bajó en todos los casos**: en la segunda fila
subió, casi todo por pausas que no son del recolector. RL-29 lo repitió con más corridas.
Cambiar además los umbrales del recolector no mostró una mejora clara.

### Después de RL-29

Desde RL-29 (m-25414577), `Qualify/startup_gc.py` llama a `gc.collect` y `gc.freeze` una sola vez, cuando
la app terminó de cargar y antes de atender usuarios. Saca de la revisión unos 631.000 objetos y tarda
unos 0,15 s. Los umbrales del recolector no cambiaron. Medido el 2026-12-27: `e3d3ef47f` contra
`2d28bab90`, corridas de 2 minutos con 60 piezas por negocio.

**Corridas normales**, en dos rondas de 3 corridas por caso. En la primera, las corridas de «antes»
coincidieron con más trabajo en el equipo y eso exagera la mejora; la segunda fue más pareja:

| Ronda | Usuarios | Revisiones completas, antes | Después | Media, antes | Después | Suma del recolector, antes | Después | Pausas de 100 ms o más, antes | Después |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 8 | 5 | 15 | 1.080 ms | 82 ms | 5,4 s | 1,2 s | 22,9 s | 2,8 s |
| 1 | 5 | 3 | 9 | 798 ms | 74 ms | 2,4 s | 0,7 s | 9,7 s | 1,5 s |
| 2 | 8 | 3 | 14 | 660 ms | 112 ms | 2,0 s | 1,6 s | 4,5 s | 8,2 s |
| 2 | 5 | 2 | 9 | 455 ms | 93 ms | 0,9 s | 0,8 s | 1,3 s | 0,9 s |
| Las dos | 8 | 8 | 29 | 923 ms | 96 ms | 7,4 s | 2,8 s | 27,4 s | 11,0 s |
| Las dos | 5 | 5 | 18 | 661 ms | 84 ms | 3,3 s | 1,5 s | 11,0 s | 2,4 s |

**Corridas con una revisión forzada cada 5 segundos**, para tener más de 40 por caso (2 corridas cada uno):

| Usuarios | Revisiones, antes | Después | Media, antes | Después | La más larga, antes | Después |
|---|---|---|---|---|---|---|
| 8 | 43 | 47 | 594 ms | 102 ms | 1.345 ms | 226 ms |
| 5 | 46 | 47 | 220 ms | 77 ms | 367 ms | 159 ms |

- **Cada revisión es mucho más corta.** En las corridas normales la media queda en 96 ms con 8 usuarios
  y 84 ms con 5. Con 8 usuarios es justo: en la segunda ronda y en las forzadas pasó de 100 ms.
- **Hay entre 3 y 4 veces más revisiones completas.** Python hace una cuando los objetos nuevos pasan
  del 25 % de los que ya vigila; al vigilar menos, llega antes. Aun así, la suma del recolector no subió
  en ningún caso; en la ronda pareja bajó poco.
- **No está demostrado que baje el tiempo total en pausas de 100 ms o más.** En la ronda pareja bajó con 5
  usuarios y subió con 8. Casi todo ese aumento está en dos corridas, una de ellas con un pico de carga
  del equipo al terminar.
- La memoria del proceso no subió: de 433 a 433 MiB al final de la segunda ronda, y de 432 a 431 en la
  primera.
- Una primera tanda se descartó: otras pruebas corrían en el equipo a la vez.

### Qué se arregla

| Historia | Arreglo | Dato que lo justifica |
|---|---|---|
| RL-28 ([m-25414576](https://project.larksuite.com/5h2wsx/issue/detail/25414576)) | Que la limpieza de sesiones no provoque revisiones | Disparó 83 de 88 revisiones; con 5.000 archivos más, hay de 4 a 5 veces más revisiones |
| RL-29 ([m-25414577](https://project.larksuite.com/5h2wsx/issue/detail/25414577)) | Acortar cada revisión con `gc.freeze` al arrancar | La media por revisión baja de 241-375 ms a 46-74 ms |

Las demás causas conocidas no tienen ticket: ninguna llega al 2 % del tiempo.

**El p99 esconde estas pausas.** Un servidor encendido hacía pocos minutos mostró un p99 de 50 ms con 3 s de
pausas largas en 2 minutos, porque eran menos del 1 % de las muestras. Para comparar un arreglo hay
que mirar cuántas pausas de 100 ms o más hubo y cuánto suman, no solo el p99.

No se miró cuántos archivos de sesión hay hoy en producción.

## Límites

- Es un Mac, no el servidor de producción. Sirve para comparar una versión con otra, no para
  prometer tiempos a un cliente.
- El computador también movía los navegadores simulados y otros trabajos.
- Son dos minutos por corrida, y una o dos corridas por caso (seis en RL-29).
- No cubre proveedores, imágenes, «Crear pieza», los workers, escribir datos ni más de 10 usuarios
  a la vez.
- Cuando haya clientes usando la app, conviene leer los mismos registros en producción.
