# Parte anterior recortada: prueba de `extend` (m-25399878)

Comprueba si Seedance 2.5 acepta como entrada de `extend` una parte anterior **cortada** (0–3 s de
5, sin sonido), con y sin persona, y si la continuación empalma donde acaba lo que se ve.
**Corrido el 2026-12-27** (US$2,14): resultados en
[EXT-002](../../../../docs/modelos-generativos/pruebas.md#ext-002). Después,
`QUALIFY_PARTS_EXTEND_VISIBLE_CUT` quedó en `on` en los archivos de ejemplo.

Cuatro borradores 480p, 9:16, 5 s, uno a la vez:

| Paso | Qué es |
|---|---|
| A1 | «Nueva» solo con texto: una peonza de madera que gira y avanza (sin persona) |
| A2 | `extend` de A1 cortado a 0–3 s |
| B1 | «Nueva» solo con texto: una persona adulta inventada, cara visible |
| B2 | `extend` de B1 cortado a 0–3 s |

El corte lo hace `media._visible_previous_cut` y la petición sale de `SeedanceVideoAdapter`, con
los campos que manda la app. El prompt es el que compila `media._part_prompt`.

## Órdenes

Desde la raíz del worktree, con el Python del entorno del repositorio. `<raíz>` es la carpeta del
repositorio que tiene `.venv` y `.env`:

```bash
PY=<raíz>/.venv/Scripts/python.exe
OUT=<carpeta-fuera-de-git>

# no manda nada: peticiones, corte y costo (es el modo por defecto)
PYTHONUTF8=1 $PY packages/api/evals/corte_extend/run_experiment.py --dry-run

# gasta: de 23:00 a 05:00, hora de Bogotá
PYTHONUTF8=1 $PY packages/api/evals/corte_extend/run_experiment.py --spend \
  --out $OUT --env-file <raíz>/.env

# de día, solo con el visto bueno del fundador (queda anotado en libro.json)
PYTHONUTF8=1 $PY packages/api/evals/corte_extend/run_experiment.py --spend --allow-daytime \
  --out $OUT --env-file <raíz>/.env

# rehacer solo el análisis (gratis)
PYTHONUTF8=1 $PY packages/api/evals/corte_extend/run_experiment.py --analyze --out $OUT
```

Necesita `cloudflared` en el PATH (o `--cloudflared <ruta>`).

## Reglas que cumple

- Solo manda de 23:00 a 05:00 (Bogotá), salvo con `--allow-daytime` (apagada por defecto).
- **Tope US$2,30**, sin bandera para subirlo: gastado + reserva (cotización + 10 %) antes de cada
  tarea. En la corrida la cotización era US$2,01 (peor caso con reservas US$2,21) y los
  `extend` costaron un 12 % más, por encima de la reserva: BytePlus cobra un mínimo de tokens
  cuando la entrada incluye video y la cotización aún no lo contaba. Desde m-25419973 sí lo
  cuenta: cotización US$2,13 y peor caso con las cuatro reservas US$2,35, más que el tope (no
  se subió). Como cada tarea terminada cuenta por su costo real, con los costos medidos las
  cuatro caben; si no, la corrida se detiene antes de la que no quepa. El tope se comprueba
  antes de cada envío con esa reserva, así que no garantiza el costo final de la última tarea.
- **El libro (`libro.json`) es de la carpeta `--out`: usa siempre la misma.** Otra carpeta es un
  libro nuevo, con el tope entero otra vez.
- Ningún paso se envía dos veces. Si no se sabe si se aceptó, queda `en_duda`, su reserva cuenta y
  esa pareja se detiene. Una tarea guardada se consulta al volver a correr.
- Un rechazo (cara incluida) queda como `rechazada`, con código y mensaje, y la otra pareja sigue.
  Con 401 o 403 se para todo.
- Si el túnel no abre, A2 o B2 no se manda ni se anota: se puede volver a correr.
- La llave se lee en memoria de `--env-file` y no se escribe en ningún sitio.
- Solo se sirve el archivo cortado, en una ruta aleatoria, mientras dura la tarea. Sin R2, base
  de datos ni carpeta de subidas. Si el proceso se mata a la fuerza, comprueba que no quede un
  `cloudflared` abierto.

## Salida

`videos/` (A1, A1-cortado, A2 y los de B), `tareas/<paso>.json` (sin enlaces ni llave),
`libro.json` (estado, tokens y costo), `A-union.mp4`, `A-tira.png` (6 cuadros antes y 6 después de
la unión, separados por una franja roja) y `analisis.json`: diferencia media por píxel en la unión,
entre dos cuadros seguidos y contra el último cuadro del archivo entero (donde habría empezado sin
el corte). Las uniones van sin sonido.
