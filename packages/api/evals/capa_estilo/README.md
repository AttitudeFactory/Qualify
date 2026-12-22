# Evaluación — la capa que elige una receta del estilo (m-25042550)

Compara, sobre las mismas piezas, `write_style_texts` (`capa-estilo-v1`: una receta del estilo activo
y solo sus huecos) con la capa genérica de producción (`write_layers`, hoy `capa-v5`). **Gasta dinero
real** (Claude Sonnet 5.5). Todavía no se ha corrido.

```bash
just eval-capa-estilo                       # gratis: lista las piezas y cotiza
just eval-capa-estilo --images <dir> --out <dir> --i-have-spend-authorization --max-usd 1.00
just eval-capa-estilo --layer estilo --limit 3 --out <dir> --i-have-spend-authorization   # piloto
```

- **Costo estimado [H]:** 24 piezas × 2 capas × ~US$0,015 ≈ **US$0,72**; más si hay muchas
  reparaciones. `--max-usd` (1,00 por defecto, nunca más de 2) es un tope duro en el código para las
  dos capas juntas: al acabarse, la corrida para y guarda lo que lleva.
- **Piezas:** `cases.json`, 24 negocios ficticios de más de ocho rubros, con lo que nadie dijo
  (`traps`) y dos textos que intentan dar órdenes. `styles.json`: un estilo de la biblioteca y uno
  con recetas 9:16 propias. Las de clientes van en archivos fuera del repositorio (`--cases`,
  `--styles`) con la misma forma.
- **Fotos:** `--images <dir>` con `<id de la pieza>.jpg`, fuera del repositorio. La capa genérica
  necesita foto; `--layer estilo` corre sin ellas. Todas cuentan como fotos del dueño: esta
  evaluación no mide `foto_con_letras_inventadas`.

## Qué mide

| Medida | Cómo |
|---|---|
| Receta correcta | `chosen` contra `expected`, puesto a mano. «ninguna» = debe ir a la capa genérica |
| Largo y lectura | textos sobre el largo cómodo y sobre el máximo de su hueco; caracteres por pieza; columna `se_lee` |
| Datos inventados | `traps` (automático) y `palabras_nuevas` para que una persona llene `invento` en `revision.csv` |
| Precio | piezas con precio que salieron sin él |
| Costo y tiempo | por pieza, con sus reparaciones |

Salidas en `--out`: `results.jsonl`, `report.json` y `revision.csv` (no nombra la capa, para
juzgarla sin saber cuál es).

`traps` en cero no prueba que no haya inventos: la capa del estilo ya rechaza muchos en su
validación. La cifra que vale es la columna `invento`, llenada por una persona. El largo máximo es
una estimación por la geometría; si el texto cupo de verdad lo dice el render (`check_render`), que
esta evaluación no llama.
