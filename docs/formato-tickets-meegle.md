# Formato de los tickets de Meegle

`[VIGENTE 2026-10-21 · m-24823777]` · Un solo formato para todo el equipo, personas y agentes.
Meegle no deja crear plantillas de descripción desde su API, así que el formato vive aquí: lo copias
en la UI de Meegle o lo aplica la skill `/meegle-ticket` de Claude Code (`.claude/skills/meegle-ticket/`).
Si cambias este documento, la skill cambia con él: es su única fuente.

## 1. Qué tipo de ítem

| Lo que vas a hacer | Tipo en Meegle | Plantilla | Etiqueta principal |
|---|---|---|---|
| Algo funciona mal | **Issue** | Default Issue | `Bug` |
| Algo nuevo que ve el usuario | **Issue** | Default Issue | `Feature` |
| Mejorar algo que ya existe | **Issue** | Default Issue | `Improvement` |
| Trabajo interno (refactor, infra, tests, docs) | **Issue** | Default Issue | `Deuda técnica`, `Infraestructura`, `Testing` o `Documentación` |
| Una iniciativa de varios PRs | **Feature** (la épica) | Product Feature Request o Technical Request | — |

**El Issue es la unidad de trabajo:** un Issue → un PR (o pocos). Una Feature agrupa Issues y se
nombra `Épica — <tema>`; el Issue apunta a ella con el campo **Feature**. No abras un PR contra una
Feature.

## 2. Título

`<Área>: <qué pasa o qué se quiere>`, en español, sin punto final, que se entienda sin abrir el ticket.

- ✅ `Altas en Meegle: «Estado Qualify» no se escribe (select como objeto)`
- ✅ `Generador: elegir el producto desde imagen de stock`
- ❌ `Arreglar bug`, `Mejoras varias`, `WIP`

El área es el módulo tal como lo llama el equipo: Altas en Meegle, Generador, Planificador,
Conversaciones, WhatsApp, Conexiones, Brand Kit, Deploy, CI…

## 3. Campos

| Campo | Regla |
|---|---|
| **Priority** | `P0` producción rota o un cliente bloqueado — se atiende hoy · `P1` bloquea otro trabajo o es de esta semana · `P2` lo normal · `P3` cuando haya hueco. Ante la duda, `P2`. |
| **Label** | La etiqueta principal de la tabla §1, más las de área que apliquen (`UI`, `SEO`, `i18n`, `Accesibilidad`…). |
| **Feature** | La épica a la que pertenece, si hay una. |
| **Reporter / Assignee** | Quién lo pide / quién lo hace. Sin Assignee, el ticket no tiene dueño: queda en Backlog. |
| **Bloquea / Bloqueado por / Relacionado con** | Para enlazar Issues entre sí en lugar de escribir «ver ticket X» en el texto. |

## 4. Descripción

Markdown con secciones en negrita, siempre en este orden. Sección que no aplica, se borra; no se
deja vacía. **Criterios de aceptación** no se borra nunca: es lo que dice cuándo el ticket está
terminado, y cada criterio se puede comprobar (un test, una pantalla, un comando, un dato en la base).

### Bug

```markdown
**Qué pasa**
Lo observado, dónde (PROD / dev / CI), desde cuándo y a quién afecta (tenant, ítem, usuario).

**Cómo reproducirlo**
1. …
2. …

**Qué debería pasar**
…

**Causa**
Si ya se conoce, con la evidencia (log, respuesta de la API, línea de código). Si no, se borra.

**Arreglo**
- …

**Criterios de aceptación**
- [ ] … (si cobra, envía o publica: los casos de «Qué pasa si falla»)

**Fuera de alcance**
- …
```

### Feature / mejora

```markdown
**Contexto**
Por qué ahora y quién lo pide. Enlace al doc, ADR o conversación de origen.

**Qué se quiere**
Como <rol> quiero <capacidad> para <resultado>.

**Propuesta**
- …

**Dibujo de pantalla**
(Solo si crea una pantalla o un flujo; ver «Dibujo de pantalla» abajo. Si no, se borra.)

**Criterios de aceptación**
- [ ] … (si cobra, envía o publica: los casos de «Qué pasa si falla»)

**Fuera de alcance**
- …

**Referencias**
- `docs/…`
```

### Tarea técnica

```markdown
**Contexto**
Qué problema causa hoy no hacerlo (lentitud, riesgo, costo, deuda que frena otra tarea).

**Qué hay que hacer**
- …

**Cómo verificarlo**
El comando, test o medición que demuestra que quedó hecho y que no rompió nada.

**Criterios de aceptación**
- [ ] … (si cobra, envía o publica: los casos de «Qué pasa si falla»)

**Fuera de alcance**
- …
```

### Qué pasa si falla

Obligatorio en todo Bug, Feature o tarea que **cobra, envía o publica** (creaciones, segundos,
vistas previas, mensajes, publicaciones). Cada caso que aplique se escribe como criterio de
aceptación, con lo que debe pasar; los demás se nombran en una sola línea: `No aplica: …`.

1. **Falla** el proveedor, Meta o la red: el dueño lo ve en la pantalla donde está (o, si ya no
   está en la app, se dice dónde se entera) y tiene una salida que sí funciona.
2. **Tarda o no llega:** hay un plazo; nada se queda en «Estamos preparando…» para siempre.
3. **Se cancela, se edita o cambia a la mitad:** qué pasa con lo que ya estaba aprobado, en cola o
   en marcha.
4. **Doble toque, reintento automático o dos pestañas:** la misma acción no se cobra, envía ni
   publica dos veces. Si «Intentar de nuevo» vuelve a cobrar, el ticket lo dice.
5. **Falta algo** (cuenta desconectada, sesión vencida, permiso quitado, dato vacío o llave sin
   configurar): se avisa antes de cobrar o encolar.
6. **Dinero:** si algo no se entrega, qué pasa con lo cobrado, y el mensaje coincide con el registro
   de cobros.
7. **Salir y volver** (recargar, atrás, cambiar de chat): no se pierde lo escrito ni queda en
   pantalla algo viejo.

### Dibujo de pantalla

Obligatorio **antes de programar** en toda épica, historia o Issue que crea una **pantalla o un
flujo nuevo** (una pantalla, un paso o un recorrido que hoy no existe). Textos, colores, tamaños,
mejoras de una pantalla que ya existe y arreglos no lo necesitan. Va en la descripción del ticket
(en una épica, el diagrama general va en la Feature), como texto dentro de un bloque de código:

```text
CASO DE USO
Dueño ── (Aprobar publicación)
Salidas: atrás · falta un dato · error

WIREFRAME (teléfono)
┌────────────────────────────┐
│ ‹ Por aprobar              │
│ [ foto del producto ]      │
│ «Hoy 2x1 en shawarma»      │
│ [======= Aprobar =======]  │
│ Cambiar texto · Descartar  │
└────────────────────────────┘
Casos difíciles: vacío · error · teclado o panel abierto · texto largo
```

- **Aprueba quien pide el trabajo**, y se escribe debajo: `Dibujo aprobado por: <nombre>, <fecha>`.
  Un agente no aprueba.
- Cada caso difícil dibujado pasa a ser un criterio de aceptación.
- El ticket puede crearse sin dibujo, con la línea `Dibujo: pendiente`; no se programa así.
- Los tickets ya abiertos se dibujan al tomarlos; lo que ya tiene código queda igual.

### Escenarios y contrato de pantalla

En piloto (fundador, 2027-01-01): solo en las 5 funcionalidades de pantalla o flujo nuevo que el
fundador confirme. Los demás tickets llevan sus criterios de siempre. Cómo se eligen y se cuentan:
skill `qualify-atdd`. Lo que esa skill produce va después de **Criterios de aceptación**, antes de
programar:

- **Escenarios:** en Gherkin y en español (`Dado / Cuando / Entonces`), numerados `E1`, `E2`… Cada
  uno es un criterio de aceptación: `- [ ] E1 · <resultado>`. Los criterios que no son un
  comportamiento (una medición, un dato en la base) se escriben como siempre.
- **Contrato de pantalla:** la tabla de elementos que usan las pruebas (rol y nombre, `data-testid`
  solo si hace falta, y estados de carga, error y vacío). Sin pantalla: `No aplica: sin pantalla`.
- **Pruebas:** la rama o el PR de `qualify-automation`. El ticket se cierra cuando pasan contra el
  commit del PR de Qualify. Sin pantalla, las pruebas van en el mismo PR de Qualify.

Dentro del piloto, un refactor o un cambio de documentación o de CI escribe solo `Sin escenarios: <motivo>`.

## 5. Del ticket al PR

El número del ticket es el de su URL (`…/issue/detail/24789646` → `m-24789646`) y va en tres sitios
(regla completa en `CLAUDE.md`, «Every PR carries its Meegle ticket number»):

- rama: `<tipo>/m-<id>-<slug>` — `feat/m-24789646-dm-propuesto`
- título del PR, al final: `feat(conversations): DM drafts from comment intents (m-24789646)`
- descripción del PR: `Resolves m-24789646`

Las reglas de Meegle que deberían mover el ticket al abrir y al mergear el PR **no mueven nada**
(medido 2026-10-20): muévelo a mano — **In Progress** al empezar, **RESOLVED** al abrir el PR,
**Done** al mergear.
