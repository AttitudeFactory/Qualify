# Organización de agentes y skills de Qualify

Mapa de los once roles de Qualify y sus skills compartidas en `.agents/skills/`.
Los adaptadores de Codex viven en `.codex/agents/`; Claude conserva sus agentes y skills en
`.claude/`, y `.claude/skills/` es la fuente única de las skills que están en las dos carpetas.
Documento vivo de organización interna, no de producto. Las reglas comunes a personas y agentes están en
[`reglas-desarrollo.md`](reglas-desarrollo.md).

**Actualizado 2026-12-20**: `programador` y `lector` pasan a ser roles transversales (también en Codex), comprobación de arranque y regla «¿hay decisión de diseño?» para elegir agente y modelo. Antes, 2026-10-28: incorporación de instrucciones transversales entre proveedores.

## Usarlos desde Codex, Claude u otro cliente

`AGENTS.md` contiene las reglas para los clientes que lo cargan. Cada rol transversal tiene su definición completa en
`.agents/skills/<rol>/SKILL.md`: responsabilidades, límites, entregables y enlaces a las skills
que debe leer. Se mantienen los once nombres de la tabla siguiente.

| Cliente | Cómo usarlo |
|---|---|
| Codex | Abrir el repositorio y pedir «Delega en `platform-engineer` la revisión del despliegue» o «Usa `principal-architect` para revisar esta propuesta». Los adaptadores TOML de `.codex/agents/` apuntan a las instrucciones compartidas. |
| Codex como skill | Invocar `$platform-engineer` o `$principal-architect` en el prompt. Esto aplica el rol; para un contexto separado, pedir explícitamente un subagente. |
| Claude Code | Seguir usando sus agentes por nombre, su `CLAUDE.md` y sus skills. La configuración de Claude se conserva completa. |
| Otro cliente con Agent Skills | Configurar su descubrimiento para `.agents/skills/` y cargar `AGENTS.md`. Invocar el rol con la sintaxis de ese cliente. |
| Cliente sin descubrimiento de skills | Pedir «Lee `AGENTS.md` y `.agents/skills/principal-architect/SKILL.md`, carga sus dependencias y revisa…». Si admite subagentes genéricos, incluir esas rutas en el encargo. |

Codex hereda el modelo, proveedor y permisos de la sesión; no recibe alias `opus`/`sonnet`.
Los metadatos `claude-*` documentan la configuración de origen; el generador no modifica Claude. Las
herramientas de navegador, comunicación entre agentes y plugins externos dependen del cliente:
usar los equivalentes disponibles y declarar cualquier capacidad que falte. Si no hay
subagentes, aplicar el rol en el hilo actual y señalar que no hubo revisión independiente.
Las skills externas `design:*`, `engineering:*`, `meegle`, etc. no se distribuyen aquí; los roles
incluyen las instrucciones locales y distinguen las dependencias externas opcionales.

**Dónde editar:** edita en `.claude/skills` y corre `just agents-sync`. Los nueve roles de área,
`programador`, `lector` y las skills de ClickHouse solo existen en `.agents/skills/` y se editan
ahí; después de cambiar un rol, la misma receta regenera los adaptadores de Codex.

```bash
just agents-sync          # regenera .agents/skills y .codex/agents
just agents-sync --check  # no escribe; falla y nombra cada archivo distinto, ausente o sobrante
```

La receta (`infra/agents/sync.py`, biblioteca estándar y git) copia cada skill de `.claude/skills/`
byte por byte, con sus permisos de ejecución, y borra de la copia los archivos que salieron de la
fuente. Solo copia lo que git ya sigue: un archivo nuevo necesita `git add`. No toca
`<skill>/agents/` (configuración de Codex, propia de `.agents/`). Una skill que solo exista en
`.agents/skills/` tiene que ser un rol o estar en la lista `AGENTS_ONLY` del script con su motivo;
si no, falla, para que una skill borrada de la fuente no quede viva en la copia. El CI corre
`--check` en el job `scope`, también en los PR de solo documentos.

El frontmatter de los roles usa valores JSON en una línea por campo (subconjunto válido de YAML).
`metadata.required-skills` enumera dependencias locales y `metadata.optional-skills` las externas.
Las skills de ClickHouse siguen fuera de Claude conforme a ADR 31. Las tres skills de squads
conservan invocación explícita. Si el cliente no refleja los cambios, iniciar una sesión nueva.

Referencias: [skills de Codex](https://learn.chatgpt.com/docs/build-skills),
[subagentes personalizados](https://learn.chatgpt.com/docs/agent-configuration/subagents) y
[AGENTS.md](https://learn.chatgpt.com/docs/agent-configuration/agents-md).

## El modelo: skills primero, pocos subagentes

Siguiendo la guía actual de Anthropic (revisada el 2026-10-22):

- **Las skills son la unidad principal.** Empaquetan procedimientos y conocimiento y cargan solo cuando aplican; los antiguos comandos de `.claude/commands/` ya son skills. Todo lo propio de Qualify vive en skills `qualify-*`.
- **Los subagentes existen para aislar contexto**, no como personajes. Sirven cuando el trabajo llenaría la conversación principal de código, logs o archivos: el subagente lo hace en su propia ventana y devuelve un resumen. Cada rol **lee explícitamente** sus dependencias; Claude también las precarga con `skills:`.
- **`CLAUDE.md` se queda corto** (se carga entero en cada sesión; Anthropic recomienda menos de 200 líneas). Lo largo se mudó a `qualify-pr`, `qualify-dev-env` y `qualify-history`.
- **Los equipos de agentes experimentales están apagados** (`CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` fuera de `.claude/settings.json`): cuestan bastante más tokens que una sesión normal, no aplican las skills de los agentes y los squads no se usaban desde agosto. Los squads ahora son skills que coordinan subagentes normales.

**Regla del fundador (2026-10-22): el código y las tareas con muchos logs van a un subagente** cuando el cliente lo admite. La selección de modelo corresponde al cliente y a las preferencias de la sesión. El hilo principal coordina, decide y resume (`qualify-lead`).

## Subagentes (13)

| Agente | Modelo en Claude | Dueño de (rutas) | Skills requeridas (abreviadas) |
|---|---|---|---|
| `backend-engineer` | opus | `packages/api/` (salvo creative/catalog/stock/canva), `packages/shared/`, `packages/scraper/`, `migrations/postgres/` (todas) | context, pr, dev-env, migration |
| `creative-engineer` | opus | `packages/creative/`, `packages/render/`, `qualify_api.{creative,catalog,stock,canva}` | context, pr, dev-env, copy-es, measure |
| `reflex-ui-engineer` | opus | `Qualify/`, `assets/`, `rxconfig.py`, E2E | context, pr, dev-env, copy-es, reflex, ui |
| `platform-engineer` | opus | `deploy/`, `.github/`, `infra/`, `docker-compose*.yml`, `justfile` | context, pr, dev-env, prod-ops |
| `data-scientist-fde` | opus | `packages/models/`, `packages/api/evals/`, `docs/modelos-generativos/` | context, pr, dev-env, measure, business-decisions |
| `principal-architect` | opus | `docs/arquitectura.md`, `docs/adr-*.md`, `AGENTS.md` | context, pr, migration, history, business-decisions |
| `market-analyst` | sonnet | Oferta: `docs/*research*`, `*alternativas*`, `ingenieria-inversa-*`, `dolores-*`, `apis-*`, `costos-*`, `comparativa-*` · Vector: `docs/oportunidades-mercado-*.md` · Demanda: `docs/demanda-ventas-*.md` | context |
| `product-owner` | opus | `docs/backlog-*.md`, `docs/epica-*.md`, tickets de Meegle (Features, Issues, Altas) | context, backlog, business-decisions, copy-es, meegle-ticket, meegle, meegle-altas, lark-admin |
| `ux-designer` | opus | `docs/perfil-cliente-pyme.md`, `docs/ux-*.md`, skill `qualify-ux`; revisión de experiencia local antes de abrir un PR con cambios de UI/UX (en los demás no hace falta); sus sugerencias van a la sección «Sugerencias de UX» del PR (solo sugiere, no escribe código de la app) | context, ux, ui, copy-es, design:user-research, design:design-critique, design:ux-copy, design:accessibility-review |
| `programador` | sonnet | Ninguna fija: escribe cualquier cambio de código ya decidido (código, pruebas y la documentación que toca); el hilo principal planea, revisa y abre el PR | context, dev-env, migration, copy-es, ui (si toca `Qualify/` o `assets/`) |
| `lector` | haiku | Ninguna: solo lee. Búsquedas, «dónde está / cómo funciona / quién llama», varios archivos, docs o logs largos; responde con `ruta:línea` | — |
| `revisor` | opus | Ninguna: solo lee. Revisión de código independiente del diff final, obligatoria antes de cada PR (skill `review-agent`); reemplaza a `general-purpose` para esa tarea | review-agent |
| `tickets` | haiku | Ninguna: no toca código. Lee y escribe tickets de Meegle por la CLI (estado, criterios, comentarios, crear y cerrar); el hilo principal decide qué dice el ticket | — |
| `analista-bdd` | opus | Ninguna: no edita. En las funcionalidades del piloto de `qualify-atdd`, traduce lo pedido a escenarios Gherkin y lista lo que falta definir | atdd, context, copy-es |
| `arquitecto-atdd` | sonnet | `acceptance/` en el repo `qualify-automation`: contrato de selectores y pruebas de aceptación en RED | atdd, copy-es |
| `datos-mocks` | sonnet | Ninguna: no edita. Especifica datos, payloads y fakes para correr las pruebas sin proveedores reales | atdd |

**Pareja para ahorrar tokens (fundador, 2026-12-03).** El hilo principal no escribe código ni hace lecturas amplias: el código ya decidido va a `programador` (Sonnet) y toda lectura que no sea corta va a `lector` (Haiku). Los agentes de área en Opus reciben código solo cuando el cambio todavía necesita decisiones de diseño. **Única excepción:** una lectura corta y puntual (una ruta conocida, solo las partes necesarias, menos de unas 200 líneas) de un archivo que el hilo principal va a editar o revisar la sigue haciendo él, porque delegarla cuesta más de lo que ahorra. Regla completa en `CLAUDE.md` y `qualify-lead`.

**Herramientas limitadas por agente (2026-12-23).** Cada agente declara en `tools:` solo lo que usa. Sin esa lista heredaba los conectores de toda la sesión y arrancaba con 95.000–120.000 tokens; `programador` y `lector`, que ya la tenían, arrancan con unos 30.000 y 19.000. Las listas salen del uso real de los 30 días anteriores. Si a un agente le falta una herramienta, se agrega a su `tools:`; no se quita la lista. La compactación automática está en 250.000 tokens (`autoCompactWindow` en `.claude/settings.json`), el valor con menor costo al simular 374 sesiones reales de 14 días.

**Comprobación al arrancar (2026-12-20).** Claude Code carga `.claude/agents/` y `.claude/skills/` desde el checkout en el que arranca la sesión. El 2026-12-20 el checkout principal (`~/dev/Qualify`) estaba en una rama del 2026-10-28, 2.692 commits por detrás de `origin/main`: `programador` y `lector` no existían en la sesión (se probó con una llamada real y respondió «Agent type not found») y `qualify-lead` era la copia de octubre. Así que, desde el 2026-12-03, la pareja probablemente no estuvo funcionando en ninguna sesión arrancada ahí. Mientras falten, `qualify-lead` §1 indica el respaldo: `general-purpose` con `model: sonnet` para código y `model: haiku` para lecturas, con el `.md` del agente como encargo. Se comprobó que funciona el mismo día. La solución de fondo es que el checkout principal siga a `main`. Eso lo decide el fundador: hay cambios sin commitear en esa rama.

**Elegir agente y modelo por la decisión, no por la ruta.** La pregunta es: ¿queda alguna decisión de diseño abierta? Si no queda, el trabajo va a `programador` o `lector` aunque los archivos sean de un área. Si queda, va al agente de área en Opus. Criterio completo en `qualify-lead` §1. Cada fila nueva del ledger lleva `model=…; design=…; escalated=…;` para poder medirlo.

Los nueve agentes de área precargan además `durable-findings`. `product-owner` es dueño de los tickets de Meegle y de `docs/backlog-*.md` / `docs/epica-*.md` (vía `qualify-backlog`); el hilo principal le delega y corre el desafío del arquitecto y datasci.

## Skills propias de Qualify

| Skill | Para qué | Quién la usa |
|---|---|---|
| `qualify-context` | El negocio, los clientes, la app módulo por módulo, decisiones firmadas, reglas de la casa | Todos (precargada) |
| `qualify-lead` | Enrutar a subagentes y modelos, briefs, coordinar sin implementar, entregar, estado | Hilo principal |
| `qualify-pr` | Ticket → rama → checks → PR → merge solo con `just merge` y CI en verde; tabla de CI y presupuesto de Actions en `references/ci.md` | Todos |
| `qualify-dev-env` | Recetas `just`, tests, trampas del venv, workers que actúan de verdad | Ingenieros |
| `qualify-migration` | Revisiones Alembic con RLS, numeración, reversibilidad | backend, architect |
| `qualify-copy-es` | Textos para clientes en español sin anglicismos | creative, UI, ux |
| `qualify-reflex` | Guía de Reflex: documentación oficial, correr y compilar la app, prácticas de estado y eventos, cómo corre en producción | UI; quien edite `Qualify/`, `assets/` o `rxconfig.py` |
| `qualify-ux` | Lista de chequeo de experiencia: beneficios en vez de funcionalidades, palabras prohibidas, pasos cortos por dominio, accesibilidad y celular, cómo reportar en un PR | ux, UI |
| `qualify-ui` | Catálogo de componentes: necesidad → componente → listo, pendiente o descartado | UI, ux, programador |
| `impeccable` | Skill de terceros ([pbakaus/impeccable](https://github.com/pbakaus/impeccable), Apache 2.0, versión 4.13.21): 24 comandos para criticar, auditar y pulir el diseño de una pantalla (`/impeccable critique`, `audit`, `polish`…; en Codex, `$impeccable`). Mandan `docs/design-system.md`, `qualify-ux` y `qualify-copy-es`. Se usa sobre la dirección de la app corriendo (`http://localhost:…`), nunca sobre un `.py`: su detector casi no los revisa y dice «limpio» aunque haya problemas. La primera vez descarga su motor a `~/.impeccable/bin/` y comprueba la huella sha256 de la descarga. Sin telemetría (`.impeccable/config.json`), aunque al diseñar algo nuevo sí consulta su catálogo en impeccable.style, y con `OPENAI_API_KEY` puede ofrecer imágenes pagadas: no aceptarlas, se saltan nuestros topes de gasto. No se instalaron el hook (no lee `.py`) ni sus subagentes; los modos `live` y `generate` no soportan Reflex. No se crean `PRODUCT.md` ni `DESIGN.md`. No se edita: para actualizar, se reemplaza la carpeta completa con la de una versión nueva | Diseño, UI, ux; cualquiera que revise una pantalla |
| `qualify-measure` | Golden sets, evals, costo, documentar cada prueba de modelo | datasci, creative |
| `qualify-prod-ops` | Producción, despliegues, secretos, incidentes | platform |
| `qualify-atdd` | En piloto con 5 funcionalidades de pantalla o flujo nuevo (fundador, 2027-01-01): escenarios, contrato de selectores y pruebas en RED antes del código | Hilo principal, analista-bdd, arquitecto-atdd, datos-mocks |
| `qualify-backlog` | De evidencia a historias y tickets | Hilo principal |
| `qualify-business-decisions` | Decisiones entre negocio y técnica para que firme el fundador: precios y planes (qué incluye cada uno, límites como cuántos negocios por suscripción, cupos, paquetes, descuentos), costo por unidad y margen (con la calculadora `unit_economics.py`), comprar o construir según su impacto en el negocio. Procedimiento: encuadrar → evidencia `[V]`/`[S]`/`[H]` → costo por unidad → tabla de opciones → puerta de una o dos vías → pre-mortem → recomendación → decide el fundador → registro en `docs/` y Meegle. Pedida por el fundador el 2026-10-25 en lugar de un agente nuevo (m-24854766) | architect, datasci, product-owner (precargada); market-analyst cuando el fundador pide una recomendación de precio; hilo principal |
| `qualify-lark-admin` | Ítems y configuración de Meegle, administración de Lark: MCP, CLIs oficiales (`meegle`, `lark-cli` y sus skills) o Chrome para las consolas | Hilo principal, platform |
| `qualify-history` | Visión original, pipeline de earned media, mapa de fases, decisiones pasadas | architect |
| `qualify-team-dev` / `qualify-team-po` / `qualify-team-research` | Squads que dispara el fundador (`/qualify-team-…`) | Hilo principal |

También del proyecto: `meegle-ticket`, `meegle-altas`, `durable-findings`, `compass-skill-synthesis`, `sage-skill-evolution`, y skills genéricas (`develop-adr`, `eval-driven-dev`, `competitor-profiling`, …). Su copia en `.agents/skills/` se genera con `just agents-sync`. Las skills de ClickHouse siguen fuera de `.claude/skills/` para cuando se cruce el umbral de ADR 31.

## Qué cambió el 2026-10-22

| Antes | Ahora |
|---|---|
| 13 agentes congelados en agosto (ClickHouse, Linear, repo sin implementar) | Contexto real en `qualify-context` |
| `qualify-second-brain`, `dev-lead`, `po-lead`, `research-lead`, `product-owner` | Skills `qualify-lead` y `qualify-backlog` en el hilo principal |
| `gtm-specialist`, `market-opportunity-analyst`, `sales-consultant` | `market-analyst` con tres modos (oferta, vector, demanda) |
| `pipeline-engineer` | `backend-engineer`; nuevos `creative-engineer` y `platform-engineer` |
| `/team-dev`, `/team-po`, `/team-research` en `.claude/commands/` sobre equipos experimentales | Skills `qualify-team-*` con subagentes normales |
| `CLAUDE.md` de 355 líneas | ~160 líneas + `qualify-pr`, `qualify-dev-env`, `qualify-history` |
| `linkedin-bitacora` | Eliminado (rutina en la nube apagada) |

### Los tres modos del mercado

Siguen siendo **consultores externos**: miran el mercado y devuelven oportunidades y requisitos de producto, no el marketing ni las ventas de Qualify. **Oferta** documenta el campo con fuente y fecha; **vector** escribe tesis de oportunidad con adyacencia razonada contra el disco, falsador y validación más barata; **demanda** ensaya ventas como diagnóstico y produce **hipótesis, nunca hallazgos** (no puede inventar un dolor; todo `[H]`, o `[V]` si el fundador confirma que un prospecto real lo dijo). `qualify-team-research` sintetiza la demanda en una sección aparte.

## COMPASS y SAGE: ciclo de vida de la librería de skills

La organización de agentes no es estática — evoluciona con evidencia, mediante dos meta-protocolos instalados como skills de proyecto y operados desde el hilo principal con la skill `qualify-lead`:

- **COMPASS** (`.claude/skills/compass-skill-synthesis/`) — *síntesis cooperativa de skills*, adaptado del paper de Li, Zhao & Pajarinen (arXiv:2502.10148): cuando un agente o squad detecta un hueco de capacidad (ningún skill/specialist lo cubre, o el mismo procedimiento se improvisa ≥2 veces según el ledger), se sintetiza un skill nuevo (`SKILL.md` + Python ejecutable cuando el procedimiento es determinista) y se asigna al agente mejor calificado por dominio — no al que descubrió el hueco. Ciclo closed-loop del paper: el asignado lo prueba en la tarea que originó el hueco y escribe una **auto-reflexión** (qué acertó, qué estaba ambiguo) que el sintetizador incorpora al skill antes de cerrarlo. También soporta **bootstrapping**: destilar skills desde procedimientos ya improvisados con éxito en sesiones pasadas (nuestras "demostraciones expertas"), sin esperar la repetición. Skills que codifican decisiones de arquitectura requieren visto bueno de `principal-architect`.
- **SAGE** (`.claude/skills/sage-skill-evolution/`) — *auto-mejora dirigida por resultados*, adaptado del paper de Peng et al. (arXiv:2603.15255): cada lead registra los outcomes de las tareas de su squad (`success`/`partial`/`failure`/`improvised`) en `.claude/compass-sage/ledger.md`. Ante fallos repetidos (≥2 del mismo agente en el mismo tipo de subtarea → **rebalancear** la carga a otro agente; ≥2 entre agentes distintos con el mismo skill → **reescribir** ese `SKILL.md`), el sistema ajusta routing, skills o charters de agentes — una variable a la vez, siempre citando las entradas del ledger que lo motivan. No es RL literal (no hay GRPO a nivel harness); es el mismo objetivo — maximizar el ratio de éxito por subtarea — optimizado sobre los artefactos editables: instrucciones de skills, charters y enrutamiento.

**Invariantes protegidos** (nunca se "evolucionan"): las reglas duras de `AGENTS.md` y de la skill `qualify-context` §3 (aislamiento por tenant con RLS, provenance, buy-vs-build, idempotencia, respuestas asistidas y nunca autónomas), los límites de file ownership de cada squad, y la regla de entrega (todo cambio por PR; merge solo con `just merge` y CI en verde, `--admin` solo como contingencia de producción). Si un patrón de fallos parece exigir cambiar uno de estos, es una decisión del usuario, no un rewrite de SAGE.

### Procedencia de los conceptos (papers de origen)

Ambos meta-protocolos son **adaptaciones, no implementaciones literales**: los papers optimizan políticas de RL o pesos de modelos, mientras que aquí el sustrato optimizable son artefactos editables (instrucciones de `SKILL.md`, charters de agentes, enrutamiento). Se documenta aquí para que la trazabilidad no dependa de la memoria de una sesión.

| Protocolo | Paper de origen | Qué se tomó | Qué **no** se tomó |
|---|---|---|---|
| **COMPASS** (síntesis de skills) | Zhiyuan Li, Wenshuai Zhao, Joni Pajarinen — *Closed-Loop Vision-Language Planning for Multi-Agent Coordination*, [arXiv:2502.10148](https://arxiv.org/abs/2502.10148) (v1 2025-02-14, rev. v3 2026-05-05) | La **librería de skills** como estrategias reutilizables generadas y refinadas dinámicamente; el **bootstrapping desde demostraciones expertas**; el **ciclo closed-loop** (probar el skill en la tarea que originó el hueco y refinarlo con la auto-reflexión del asignado). | El componente vision-language (VLM sobre observaciones parciales) y el protocolo de comunicación multi-hop: aquí no hay percepción visual ni agentes parcialmente observables. |
| **SAGE** (evolución de skills) | Yulin Peng, Xinxin Zhu, Chenxing Wei, Nianbo Zeng, Leilei Wang, Ying Tiffany He, F. Richard Yu — *SAGE: Multi-Agent Self-Evolution for LLM Reasoning*, [arXiv:2603.15255](https://arxiv.org/abs/2603.15255) (2026-03-16, rev. 2026-03-17) | La **co-evolución multi-agente en bucle cerrado** desde un backbone compartido y, sobre todo, el **control de calidad anti-degradación** (el rol de Critic evitando *curriculum drift*) → aquí se materializa como el ledger de outcomes, la regla de "una variable a la vez" y los invariantes protegidos de arriba. | El entrenamiento con RLVR/GRPO y los roles Challenger/Planner/Solver/Critic como agentes de razonamiento: nuestro SAGE no entrena pesos, reescribe instrucciones y enrutamiento. |

> **Nota de colisión de acrónimo (verificada 2026-07-20).** Existe un paper distinto que también se llama COMPASS — Meaden, Jarosz, Jodłowski & Melnik, *COMPASS: A Multi-Dimensional Benchmark for Evaluating Code Generation in Large Language Models*, [arXiv:2508.13757](https://arxiv.org/abs/2508.13757) (2025-08-19) — que es un **benchmark de generación de código** en tres ejes (corrección, eficiencia algorítmica, calidad/mantenibilidad) sobre 50 problemas de Codility con ~400K envíos humanos como referencia. **No es la fuente del protocolo COMPASS de este repo**: comparte el acrónimo, no el contenido. Se deja registrado explícitamente para que no se cite por error como origen del skill de síntesis. (Su tesis —que un modelo con alta corrección no necesariamente produce código eficiente ni mantenible— es de todos modos relevante como criterio de revisión de código, pero eso es una decisión de calidad, no la procedencia de COMPASS.)
