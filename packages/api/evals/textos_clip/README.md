# «Mejorar con IA» los textos del video — medición

m-25367364. `run_once.py` mide UNA sugerencia (tres enfoques) del guion del avatar, del texto
en pantalla o de la descripción de un Clip, sobre los 24 casos de `cases.json`: 8 por tipo,
4 de desarrollo y 4 de prueba. Los negocios, productos y textos son INVENTADOS: aquí no hay
datos de clientes. Prompts: `clip-guion-v1`, `clip-texto-pantalla-v1`, `clip-caption-v1`;
modelo `claude-haiku-5-5` con esfuerzo bajo.

```bash
just eval-textos-clip --check-cases                   # gratis, sin red: valida los casos
just eval-textos-clip --count-tokens                  # gratis: contador de Anthropic
just eval-textos-clip --live-once --case guion-01     # PAGA (<= US$0,02): solo con OK escrito
```

Umbrales (plan): el guion cabe en el 95 % o más; el texto en pantalla nunca pasa de 120; ninguna
cifra inventada; ninguna palabra prohibida; nada en inglés (`score` los lee sin red); y que 7 de
10 sean usables según el dueño, a ciegas (se lee a mano). Línea de base del caption: el actual,
hecho con Opus. El resultado de la corrida en vivo se documenta como `TEXTOS-CLIP-001` en
`docs/modelos-generativos/`; el interruptor `QUALIFY_CLIP_TEXT_AI` no se enciende sin esa medición.

Textos reales anonimizados: van en un archivo local con el mismo formato bajo `private/`
(ignorado por git) y se pasan con `--private-cases`; nunca se suben al repositorio.
