# «Pídele un cambio a la IA» — ¿hace lo que pidió el dueño, y nada más?

`run_experiment.py` pasa tres veces 42 pedidos FICTICIOS por `edit_ai.edit_menu`, la misma función de
producción: 34 de `cases.json` (tres menús ficticios) y 8 de `cases_test.json` (otros dos), el conjunto
de prueba, que **no se usa para ajustar las instrucciones**. No guarda ni publica nada. Sin interruptor ni tope diario: no hay negocio.

La puntuación es fija, sin otro modelo (`qualify_api/evals/menu_edit.py`): los cambios esperados,
los que nadie pidió, los precios u opciones cruzados, los datos inventados, los huecos `[…]`, el
resumen y el motivo cuando no se puede. Cada
caso con cambios trae en `reference` una respuesta correcta escrita a mano;
`tests/test_eval_menu_edit.py` la pasa por el código, sin conexión.

```bash
just eval-menu-whatsapp-cambios --env-file /ruta/al/.env --label base --cap-usd 3.50
```

Lo que ninguna regla puede juzgar lo lee una persona: un caso con palabras que no están en el pedido,
el menú ni la referencia (`to_read`) no cuenta como bueno hasta que alguien lee sus textos (`written`,
en `results/base.json`). Después, sin llamar al modelo ni gastar, con corrida/caso:

```bash
just eval-menu-whatsapp-cambios --label base --verdict --cleared 1/co-tallas --rejected 3/uy-donde
```

`--cleared` es «leído y correcto»; `--rejected`, «dice algo que nadie dijo», de cualquier caso, y cuenta
como dato inventado. Se escriben todos cada vez. Con un caso sin leer, el veredicto no pasa. Además hay
que leer completa una de las corridas: una negación perdida sale como correcta.

El veredicto compara las tres corridas con los mínimos propuestos y termina con error si no los cumplen.

Gasta dinero real: se estiman USD 0,42–1,05 por corrida (42 llamadas) y USD 1,3–3,2 las tres. Antes de cada caso para si
lo gastado más el presupuesto de un pedido (USD 0,29) pasa el tope, y termina con error.
**No medido todavía.** Resultados en `results/`; método, mínimos propuestos y análisis en
`docs/modelos-generativos/cambios-menu-whatsapp-con-ia.md`.
