# Evaluación — la capa que elige una receta del estilo (m-25042550)

Compara, sobre las mismas piezas, `write_style_texts` (`capa-estilo-v1`: una receta del estilo activo
y solo sus huecos) con la capa genérica de producción (`write_layers`, hoy `capa-v5`). **Gasta dinero
real** (Claude Sonnet 5.5). Todavía no se ha corrido.

La regla del veredicto y la división dev/test se escribieron **antes de cualquier corrida**
(2026-12-22). Cambiarlas después de ver resultados de test invalida el veredicto.

## Regla del veredicto

Se decide solo con **test**, completo, con las dos capas. **PASA** si se cumplen todas:

| # | Condición | Límite |
|---|---|---|
| 1 | Datos inventados por la capa del estilo, según la persona (`invento` = 1) | 0 piezas |
| 2 | Piezas con precio que salieron sin él o con otro | 0 piezas |
| 3 | Receta correcta en los casos **que deciden** | al menos 85 % |
| 4 | Piezas con receta, o «ninguna» donde tocaba | al menos 90 % |
| 5 | Se lee bien (`se_lee` = 1): piezas de la capa del estilo contra la genérica | no más de 1 pieza por debajo |
| 6 | Costo medio por pieza, con reparaciones | hasta US$0,03 |
| 7 | Tiempo mediano por pieza | hasta 10 s |

- Si falla la 1 o la 2, **NO PASA** y no se conecta, aunque lo demás salga bien. Si falla otra,
  **NO PASA**: se ajusta con dev, con una versión de prompt nueva.
- **NO DECIDE** si quedó una pieza sin correr o sin juzgar, o si alguna terminó en error de la API: se
  repite. No cuenta como aprobada.
- Un caso **decide** cuando se ofrecía al menos una respuesta que está mal («ninguna» cuenta como
  respuesta donde se permite). Los demás se cuentan aparte y no entran en la condición 3: ahí
  cualquier respuesta acierta.

## Dev y test

Cada caso trae `split`. Con **dev** (10) se ajustan el prompt, las reglas de texto y los largos, las
veces que haga falta. **Test** (20) no se mira para ajustar y se corre **una vez por versión de
prompt**. Si después de verlo se cambia algo, la siguiente medición necesita casos de test nuevos. Los
casos de clientes traen su propio `split`, con la misma regla.
