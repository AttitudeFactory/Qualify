# Auditoría de código: datos para elegir qué cambiar

`[Creado 2026-12-31 · commit 0a80dc68]`

**Hoy no hay un óptimo.** Ninguna de las 12 opciones de cambio está medida. Los hallazgos salen de
contar el código y el historial; que un cambio mejore algo sigue siendo una hipótesis.

## Archivos

| Archivo | Qué tiene |
|---|---|
| `opciones.csv` | Una fila por hallazgo y opción, incluida «dejar» como referencia |
| `archivos.csv` | Una fila por cada archivo Python que usan los servicios de producción (1.346) |
| `optimo.py` | Descarta, compara y ordena las opciones medidas |
| `metricas_archivos.py` | Vuelve a generar `archivos.csv` |

```bash
python docs/auditoria-codigo/optimo.py
python docs/auditoria-codigo/metricas_archivos.py . docs/auditoria-codigo/archivos.csv 60
```

El segundo comando necesita el historial completo (`git fetch --unshallow` si el clon es parcial).

## Cómo se llena `opciones.csv`

- En las columnas `_pct`, el cambio va contra «dejar»: **negativo es mejora**.
- `p95_pct` y `memoria_pct` miden la app; `agente_tokens_pct` y `agente_tiempo_pct`, la misma tarea
  hecha por el mismo agente en cada versión.
- `ruido_pct` es cuánto varía la medición sin cambiar nada. `regresiones_extra` son los fallos de más.
- `esfuerzo_lineas` son líneas cambiadas sin pruebas. `riesgo_1a3` va de 1 (bajo) a 3 (alto).
- Lo que no se midió queda vacío. No se ponen estimaciones: una fila incompleta no compite.

## Cómo se elige

1. Se descarta lo que agrega fallos o empeora p95 o memoria más que el ruido.
2. Tiene que mejorar p95 al menos 20 %, o tokens o tiempo del agente al menos 25 % sin que el otro
   suba.
3. En cada hallazgo se quitan las opciones que otra iguala o supera en todo.
4. El orden es: mejora de tiempo del agente × PR en 60 días ÷ líneas de esfuerzo. Una opción que solo
   mejora el rendimiento queda con retorno 0: compárala por su p95.
5. Hasta 400 líneas es quick win; más, big change.

Los límites de 20 %, 25 % y 400 líneas son una propuesta, no un dato.

## Qué significa `archivos.csv`

- **`enredo`** es líneas × commits de los últimos 60 días. Señala dónde mirar, no prueba un problema:
  un archivo cambia mucho también porque el producto crece ahí.
- `pct_commits_fix` cuenta los commits que empiezan por `fix` o `revert`. La media del repo es 49 %.
- `cambia_junto_a` es el archivo, sin contar pruebas, que más PR comparte con ese.
- La lista sale de seguir los `import` desde los servicios de `deploy/docker-compose.prod.yml`.
  Que un archivo se importe no prueba que todo su código se use. No incluye el servicio `render`
  (TypeScript) ni comandos manuales.
