# «Pídele un cambio a la IA» — ¿hace lo que pidió el dueño, y nada más?

`run_experiment.py` pasa los 34 pedidos FICTICIOS de `cases.json`, sobre tres menús ficticios
(ropa en Colombia, comida en Venezuela, belleza en Uruguay), por `edit_ai.edit_menu`, la misma
función de producción. No guarda ni publica nada. Sin interruptor ni tope diario: no hay negocio.

La puntuación es fija, sin otro modelo (`qualify_api/evals/menu_edit.py`): los cambios esperados,
los que nadie pidió, los datos inventados, los huecos `[…]` y el motivo cuando no se puede. Cada
caso con cambios trae en `reference` una respuesta correcta escrita a mano;
`tests/test_eval_menu_edit.py` la pasa por el código, sin conexión.

```bash
just eval-menu-whatsapp-cambios --env-file /ruta/al/.env --label base --cap-usd 1.50
```

Gasta dinero real: se estiman USD 0,35–0,85 por corrida (34 llamadas). Antes de cada caso para si
lo gastado más el presupuesto de un pedido (USD 0,28) pasa el tope, y termina con error.
**No medido todavía.** Resultados en `results/`; método, mínimos propuestos y análisis en
`docs/modelos-generativos/cambios-menu-whatsapp-con-ia.md`.
