# Épica — Rendimiento y entorno local

**Meegle:** épica [m-25398447](https://project.larksuite.com/5h2wsx/story/detail/25398447) ·
**Pedida por el fundador:** 2026-12-23 · **Historias:** 29

El estado de cada historia y sus criterios de aceptación viven en Meegle. Este documento fija
el orden, los tickets y las dependencias.

## Por qué

- **Entorno local.** Levantar la app en un computador gasta de más y, si nadie lo apaga,
  arranca el worker que publica de verdad.
- **Producción.** La app corre en un solo proceso de Reflex sobre 2 vCPU y sus esperas
  comparten un grupo de 6 hilos. Se sospechaba que faltaban hilos. La
  [medición con usuarios simulados](medicion-rendimiento-usuarios-simulados.md) lo descartó y
  encontró otros dos problemas: las consultas por pieza y las pausas del servidor. La latencia
  con uso real sigue sin medir.

## Orden, tickets y dependencias

### Etapa 1 — Entorno local y arreglos acotados

| Historia | Ticket | Qué entrega | Prioridad | Bloqueada por |
|---|---|---|---|---|
| RL-01 | [m-25398449](https://project.larksuite.com/5h2wsx/issue/detail/25398449) | El worker que publica no arranca solo | P1 | — |
| RL-02 | [m-25398450](https://project.larksuite.com/5h2wsx/issue/detail/25398450) | Render solo cuando se pide y topes de memoria en Docker | P1 | — |
| RL-03 | [m-25398463](https://project.larksuite.com/5h2wsx/issue/detail/25398463) | `just down` conserva los datos y `just reset` los borra | P2 | RL-02 |
| RL-04 | [m-25398451](https://project.larksuite.com/5h2wsx/issue/detail/25398451) | Archivo de entorno seguro que el `.env` no pueda pisar | P1 | — |
| RL-05 | [m-25398464](https://project.larksuite.com/5h2wsx/issue/detail/25398464) | Recetas `just app` y `just app-render` en modo seguro | P1 | RL-01, RL-02, RL-04 |
| RL-06 | [m-25398473](https://project.larksuite.com/5h2wsx/issue/detail/25398473) | Una base de datos por worktree | P2 | RL-05 |
| RL-07 | [m-25398483](https://project.larksuite.com/5h2wsx/issue/detail/25398483) | Redis por worktree y limpieza de bases viejas | P3 | RL-06 |
| RL-08 | [m-25398452](https://project.larksuite.com/5h2wsx/issue/detail/25398452) | Archivos de la app: leer Redis fuera del event loop | P2 | — |
| RL-09 | [m-25398453](https://project.larksuite.com/5h2wsx/issue/detail/25398453) | Planificador: no reenviar la semana cuando nada cambió | P2 | — |
| RL-10 | [m-25398454](https://project.larksuite.com/5h2wsx/issue/detail/25398454) | Respuestas sugeridas: buscar el borrador vigente solo de los comentarios que pasan el filtro | P3 | — |

### Etapa 2 — Medir

| Historia | Ticket | Qué entrega | Prioridad | Bloqueada por |
|---|---|---|---|---|
| RL-11 | [m-25398455](https://project.larksuite.com/5h2wsx/issue/detail/25398455) | Espera de hilos y pausas del event loop | P1 | — |
| RL-12 | [m-25398458](https://project.larksuite.com/5h2wsx/issue/detail/25398458) | Conexiones a la base por proceso | P2 | — |
| RL-13 | [m-25398459](https://project.larksuite.com/5h2wsx/issue/detail/25398459) | Cuánto envía cada pantalla al navegador | P2 | — |
| RL-14 | [m-25398457](https://project.larksuite.com/5h2wsx/issue/detail/25398457) | Ver las consultas lentas de producción | P1 | — |
| RL-15 | [m-25398469](https://project.larksuite.com/5h2wsx/issue/detail/25398469) | [Medir con usuarios simulados y fijar objetivos](medicion-rendimiento-usuarios-simulados.md) | P1 | RL-11, RL-12, RL-13, RL-14 |

### Etapa 3 — Con la línea base en la mano

| Historia | Ticket | Qué entrega | Prioridad | Bloqueada por |
|---|---|---|---|---|
| RL-16 | [m-25398474](https://project.larksuite.com/5h2wsx/issue/detail/25398474) | Tamaño del grupo de hilos según la medición. **Cerrada sin hacer:** los hilos no son el límite | P2 | — |
| RL-17 | [m-25398485](https://project.larksuite.com/5h2wsx/issue/detail/25398485) | Hilos aparte para las llamadas a proveedores | P2 | — |
| RL-18 | [m-25398475](https://project.larksuite.com/5h2wsx/issue/detail/25398475) | Tiempo máximo por consulta en la app web | P2 | — |
| RL-19 | [m-25398461](https://project.larksuite.com/5h2wsx/issue/detail/25398461) | [Inventario de transacciones abiertas durante llamadas externas](inventario-transacciones-abiertas.md) | P2 | — |
| RL-20 | [m-25398476](https://project.larksuite.com/5h2wsx/issue/detail/25398476) | Índice de mensajes recibidos, solo si EXPLAIN lo confirma | P2 | — |
| RL-21 | [m-25398477](https://project.larksuite.com/5h2wsx/issue/detail/25398477) | Servir `/r2media` desde `api` y no desde Reflex | P2 | RL-08 |
| RL-22 | [m-25398481](https://project.larksuite.com/5h2wsx/issue/detail/25398481) | Crear pieza: revisar las variables que se recalculan siempre (30 al crear el ticket, 34 el 2026-12-31) | P2 | — |
| RL-23 | [m-25398486](https://project.larksuite.com/5h2wsx/issue/detail/25398486) | Crear pieza: propuesta para partir `CreativeState` | P2 | RL-22 |

Salidas de la medición. Van antes que el resto de la etapa y en este orden:

| Historia | Ticket | Qué entrega | Prioridad | Bloqueada por |
|---|---|---|---|---|
| RL-25 | [m-25408088](https://project.larksuite.com/5h2wsx/issue/detail/25408088) | Galería, Inicio y pendientes: leer las piezas en pocas consultas y no tres por pieza | P2 | — |
| RL-26 | [m-25408094](https://project.larksuite.com/5h2wsx/issue/detail/25408094) | [Encontrar qué pausa el servidor](medicion-rendimiento-usuarios-simulados.md) con cinco o más usuarios a la vez | P2 | — |
| RL-27 | [m-25408095](https://project.larksuite.com/5h2wsx/issue/detail/25408095) | Por responder: chats que no abrieron en las pruebas simuladas | P2 | — |
| RL-28 | [m-25414576](https://project.larksuite.com/5h2wsx/issue/detail/25414576) | Que la limpieza de archivos de sesión no provoque pausas del servidor | P2 | — |
| RL-29 | [m-25414577](https://project.larksuite.com/5h2wsx/issue/detail/25414577) | Acortar cada pausa del recolector de memoria al arrancar | P2 | — |

### Etapa 4 — Al final

| Historia | Ticket | Qué entrega | Prioridad | Bloqueada por |
|---|---|---|---|---|
| RL-24 | [m-25398472](https://project.larksuite.com/5h2wsx/issue/detail/25398472) | Medir si cargar solo algunas pantallas ahorra memoria | P3 | RL-02 |

## Reglas para todas las historias

- Una historia, un PR: primero la prueba que falla, después el cambio.
- Se mide antes y después con los mismos datos y al menos 30 repeticiones. Se revierte si el
  p95 empeora más de 10 %.
- Los hilos se prueban en un contenedor con `--cpus 2`, no directo en el computador.
- En local, los workers corren siempre con `--tenant <uuid>`: publican de verdad.
- Las pruebas locales no escriben ni borran archivos en R2.
- RL-17, 18, 20, 21 y 22 se hacen solo con un dato que los justifique. La medición de RL-15 no
  cubrió proveedores, imágenes ni «Crear pieza»: ni los aprueba ni los descarta.

## Qué necesita al fundador

| Historia | Qué |
|---|---|
| RL-20 | Permiso para ejecutar el EXPLAIN en producción |
| RL-21 | Aprobación, si exige un paso manual en el servidor |
| RL-23 | Firma del ADR antes de escribir código |

## Fuera de alcance

- `LISTEN/NOTIFY`, una cola nueva, un segundo worker de Reflex o reescribir las políticas RLS:
  no hay evidencia de que sean el cuello de botella.
- `idle_in_transaction_session_timeout` en los workers que publican: soltaría el candado que
  evita publicar dos veces ([inventario de RL-19](inventario-transacciones-abiertas.md)).
- Un runtime, proveedor o base de datos nuevos.

## Relacionado, no se duplica

- m-24828504: capacidad del servidor y memoria por servicio.
- m-25377742: vigilante de Postgres, Redis y disco.
- m-25019826: receta de lectura de memoria del servidor.
- m-25398258: `just actualizar`, que también cambia el `justfile`.
