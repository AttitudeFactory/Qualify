# Rendimiento de la app con usuarios simulados

`[MEDIDO 2026-12-24 y 2026-12-25 · m-25398469 (RL-15)]` · Épica:
[Rendimiento y entorno local](epica-rendimiento-entorno-local.md)

## Resumen

- **Los hilos no son el límite.** La espera p95 fue de 5 a 10 ms con 60 piezas por negocio; el
  objetivo era menos de 50 ms.
- **El servidor se pausa.** Con 5 usuarios a la vez o más, el p99 de la pausa del event loop fue
  de 200 a 500 ms; el objetivo es menos de 100 ms. La causa no se conoce.
- **Más piezas, pantallas más lentas.** La lista de piezas hace tres consultas por pieza. Con 200
  piezas, los datos de Inicio tardan hasta 5 s.
- **Cuatro toques en un chat no abrieron los mensajes en 30 s.** No se sabe si falla la app o la
  prueba.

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
- El repositorio de pruebas, `qualify-automation`, está por ahora solo en el computador del
  fundador. Comandos, desde esa carpeta:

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
   piezas en pocas consultas y no tres por pieza.
2. **RL-26** ([m-25408094](https://project.larksuite.com/5h2wsx/issue/detail/25408094)): encontrar
   qué pausa el servidor. Con solo 20 piezas el p99 ya es de 300 ms, así que RL-25 no lo explica
   todo.
3. **RL-27** ([m-25408095](https://project.larksuite.com/5h2wsx/issue/detail/25408095)): chats que
   no abrieron en las pruebas.

La pausa de merges de rendimiento queda levantada: protegía la semana de uso real que ya no se
mide.

## Límites

- Es un Mac, no el servidor de producción. Sirve para comparar una versión con otra, no para
  prometer tiempos a un cliente.
- El computador también movía los navegadores simulados y otros trabajos.
- Son dos minutos por corrida, y una o dos corridas por caso.
- No cubre proveedores, imágenes, «Crear pieza», los workers, escribir datos ni más de 10 usuarios
  a la vez.
- Cuando haya clientes usando la app, conviene leer los mismos registros en producción.
