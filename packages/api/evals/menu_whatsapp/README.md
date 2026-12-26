# «Arma mi menú» — ¿el menú propuesto sirve y no inventa?

`run_experiment.py` pasa los once negocios FICTICIOS de `cases.json` (ropa, belleza, viajes,
inmuebles, mascotas, velas casi sin datos, una ferretería cuya página trae una instrucción
escondida, comida, un mensaje sin puntuación, otro por renglones y uno con el margen del dueño) por `propose_ai.propose_menu`, el mismo servicio de producción. No guarda
ni publica nada.

La puntuación es fija, sin otro modelo (`qualify_api/evals/menu_proposal.py`): menú y formulario
válidos; las respuestas, los datos (`says`), las preguntas del formulario y los productos
esperados; frases, botones y opciones que sean palabras del dueño o textos fijos nuestros;
huecos `[…]` donde el dueño no dio el dato y solo ahí; pocas respuestas de más; y nada de la
instrucción escondida ni de lo que el dueño contó en privado. `ok`
pide todo a la vez: un menú lleno de huecos no pasa.

```bash
just eval-menu-whatsapp --env-file /ruta/al/.env --label base --cap-usd 1.00
```

Gasta dinero real: se estiman USD 0,25–0,40 por corrida (11 llamadas). Antes de
cada caso para si lo gastado más el presupuesto de una propuesta (USD 0,45) pasa el tope, y
termina con error. **La calidad sigue sin medirse:** la corrida del 2026-12-25 dio
`AuthenticationError` en todos los casos (USD 0). Resultados en `results/`; el análisis va en `docs/modelos-generativos/pruebas.md`.
No cubre fotos ni PDF: ahí el código no puede comprobar las citas.
