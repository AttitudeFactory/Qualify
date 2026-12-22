# Claude Opus 5.6: el copy del generador (piezas, clips y videos por partes)

**Medido solo en el copy por niveles de consciencia** (2026-12-22, 14 piezas). El copy general
(`eval-copy`, 27 casos) sigue **sin medir**: esas medidas son de
[Claude Opus 5.5](claude-opus-5-5.md), el modelo anterior.

## Prueba CLAUDE-56-001 — 2026-12-22 · sin regresión visible, sin concluir

7 casos de niveles × 2, esfuerzo `medium`, contra Opus 5.5 corrido el mismo día con el mismo juez.

| Medida | Opus 5.5 | Opus 5.6 |
|---|---|---|
| Puertas | 14/14 | 14/14 |
| Cumple su nivel (juez) | 13/14 | 13/14 |
| Calidad (juez, 1 a 5) | 2,93 | 3,07 |
| Costo por pieza | US$0,0195 | US$0,0131 |
| Tiempo medio | 8,7 s | 4,7 s |
| Salida más larga (tope 16.000) | 1.062 | 659 |

Costo: US$0,222 con el juez y la llamada inicial. Las 15 llamadas terminaron en `end_turn`. Detalle
por nivel: [pruebas.md#claude-56-001](pruebas.md#claude-56-001).

| Campo | Valor |
|---|---|
| Proveedor | Anthropic (Messages API), clave `QUALIFY_ANTHROPIC_API_KEY` |
| Modelo | `claude-opus-5-6`, esfuerzo `medium`, razonamiento adaptativo, salida con esquema JSON (`CopyPayload`), `max_tokens` 16.000. Lo fijan `DEFAULT_MODEL_ID` y `DEFAULT_EFFORT` en `packages/creative/src/qualify_creative/adapters/anthropic_copy.py` |
| Respaldo | Si el modelo rechaza la petición, la beta `server-side-fallback-2026-07-01` (`fallbacks: "default"`) la repite en otro modelo; se cobra el que respondió (`_served_model`). Los respaldos que admite Opus 5.6 son `claude-opus-5-5`, `claude-opus-5` y `claude-opus-4-8` |
| Precio | US$4 de entrada / US$20 de salida por millón; escritura de caché (5 min) US$5, lectura US$0,20. Leído el 2026-12-21 en [platform.claude.com/docs/en/about-claude/pricing](https://platform.claude.com/docs/en/about-claude/pricing). Tabla `v11` (`composition.PRICING_VERSION`) y `claude_tools.PRICES` |
| Uso en Qualify | `AnthropicCopyAdapter()` en `qualify_api.creative.composition` (proveedor `anthropic`): gancho, texto, CTA, etiquetas y, en los videos, el guion o las tomas de cada pieza |
| Datos | El kit de marca, la voz, las ventajas que escribió el dueño y el brief de la pieza. Cada pieza la aprueba el dueño antes de publicarla |
| Retención de datos | **Exige 30 días de retención** en la organización de Anthropic, salvo que sea elegible para retención cero; si no, la API responde 400. Hay que comprobarlo antes de desplegar. Opus 5.5 no lo exigía |

## Comportamiento que cambia el código

Según la documentación de Anthropic (leída el 2026-12-21):

- El razonamiento no se puede apagar. No admite `temperature`, `top_p`, `top_k` ni herramienta
  forzada.
- Puede responder HTTP 200 con `stop_reason: "schema_enforcement_failed"`: la salida no cumple el
  esquema y no se usa. El adaptador la rechaza como respuesta inservible (`ValueError`); en la
  vuelta de acortar textos se conserva el primer borrador, recortado.

## Pendiente

- `just eval-copy` (27 casos) contra la línea base de Opus 5.5 @ medium: puertas, costo y latencia.
- Retención de datos: la organización de la clave **local** la cumple (HTTP 200 el 2026-12-22). Falta
  confirmar que la clave de producción sea de la misma organización.
