# Guía para etiquetar el sentimiento de comentarios

Ticket m-24854495 · versión 1 de las reglas, 2026-10-25 · quién etiqueta, actualizado 2026-12-29

> **Etiquetado hecho el 2026-12-29 por Claude, no por personas** (decisión del fundador de ese día). No hay hojas pendientes ni nada que enviarle a nadie. Las reglas S1–S8 no cambiaron. Resultado: [SENT-HAIKU-001 en la bitácora](modelos-generativos/pruebas.md#sent-haiku-001).

> Esta medición usa solo los 408 comentarios públicos (decisión del fundador, 2026-10-25). Los comentarios reales de los negocios no se usaron.

Son comentarios que la gente deja en publicaciones de Instagram y Facebook de pequeños negocios (comida, servicios, inmobiliaria, turismo). Para cada uno se decide **qué tono tiene quien comenta hacia el negocio**. Con esas etiquetas se mide si Qualify acierta antes de mostrarle ese dato a los dueños.

## Cómo se etiqueta

1. **Dos pasadas a ciegas** de dos modelos de Claude distintos y más fuertes que el que se mide, cada una en su sesión. Ven solo el `id`, el texto y las reglas S1–S8. No ven la otra pasada, la división `dev`/`test` ni ninguna salida del modelo medido.
2. **Acuerdo:** κ de Cohen de 0,70 o más. El 2026-12-29 fue 0,967 sobre los 408, con 7 desacuerdos.
3. **Desacuerdos:** los decide una tercera pasada, también a ciegas.
4. **Se congela** el conjunto, con su sha256, antes de correr el modelo medido. Después no se cambia ninguna etiqueta.

`just sentiment-kit build` entrega a cada pasada su hoja y un archivo con **solo las reglas S1–S8**: ni los resultados ni los huecos de esta página. Que cada pasada fue a ciegas lo declara quien la hizo; las hojas no lo prueban.

Cada etiqueta lleva el nombre del modelo que la puso. Una etiqueta de Claude nunca se guarda con el nombre de una persona ni se presenta como humana.

**Límite:** Claude mide a Claude. Los dos pueden compartir errores, así que el resultado es acuerdo con un Claude más fuerte, no verdad.

| Columna de la hoja | Qué lleva |
|---|---|
| `sentimiento` | **POS**, **NEG** o **NEU**. Obligatoria. |
| `sarcasmo` | **si** cuando el comentario dice lo contrario de lo que quiere decir. Vacía si no. |
| `dudoso` | **si** cuando se dudó entre dos etiquetas. Vacía si no. |
| `nota` | Opcional, corta: por qué se dudó. |

## Las reglas

- **S1. El tono hacia el negocio.** POS: elogio, agradecimiento, entusiasmo, ganas de ir o de comprar («qué rico», «los amo», «gracias», «tengo que ir»). NEG: queja, reclamo, molestia, desconfianza, burla o mala reseña, **aunque sea educada**. NEU: todo lo que no tiene tono claro.
- **S2. Sarcasmo.** «Excelente servicio, tres horas esperando» es **NEG** y se marca `sarcasmo = si`. Si no sabes si es sarcasmo, marca `dudoso`.
- **S3. Solo emojis.** ❤️ 😍 🔥 👏 🤤 🙌 son **POS**. 😡 👎 🤮 😒 son **NEG**. 😂 sola, 👀, 🤔 o emojis que no dicen nada del negocio son **NEU**.
- **S4. Preguntas.** Una pregunta sin tono es **NEU** («¿precio?», «¿dónde quedan?», «info»). Con elogio es **POS** («¡qué belleza! ¿cuánto cuesta?»). Con molestia es **NEG** («¿hasta cuándo esperando el pedido?», «¿nadie responde?»).
- **S5. Quejas.** Todo reclamo al negocio es **NEG**: pedido, demora, trato, calidad, precio («carísimo»), no responder, desconfianza («¿esto es estafa?»).
- **S6. Mezclas.** Si hay elogio y una queja concreta, gana la queja: «muy rico pero llegó frío» es **NEG**. Un «pero» sin queja real («caro pero vale la pena») es **POS**.
- **S7. Etiquetar a otra persona.** Se juzga el tono del texto. «@usuario mira» es **NEU**. «@usuario vamos, se ve buenísimo» es **POS**. «@usuario ya no es lo que era» es **NEG**.
- **S8. Solo el texto.** No supongas lo que muestra la publicación ni quién comenta. Spam, publicidad de otros o texto sin sentido son **NEU**. En otro idioma, etiqueta por el significado.

## Dónde las reglas se quedan cortas

Las tres pasadas del 2026-12-29 señalaron los mismos huecos. Las reglas no se cambiaron a mitad de la medición; conviene cerrarlos antes de la próxima.

- **S1 y S4:** decir que se quiere comprar, sin entusiasmo, quedó entre POS y NEU.
- **S3 y S4:** una pregunta de precio con un emoji de amor y sin palabras de elogio.
- **S6:** elogio con una queja que la propia persona perdona. Se etiquetó NEG.
- **S1:** tono hacia algo que no es el negocio (un equipo, una ciudad, otra persona).
- **S7:** animar a alguien con una sola palabra, sin decir nada del negocio.

Esta sección describe los casos sin copiar comentarios del conjunto. Algunos ejemplos de S1 y S4 son frases tan comunes (un agradecimiento, pedir el precio) que también aparecen en él; se dejaron porque son las reglas con las que se etiquetó.
