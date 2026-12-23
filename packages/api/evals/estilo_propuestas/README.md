# Evaluación — las rondas de propuestas de estilo (m-25042555)

Corre rondas completas con **el mismo código de producción** (`brand_style_round_ai`): petición
`estilo-marca-v7`, una llamada a Claude Opus 5.5 `high`, las reglas, la revisión de los textos con Haiku
(`style_check`) y el dibujo de cada candidata. Usa
negocios inventados, memoria en vez de base de datos y una carpeta en vez de R2. **Gasta dinero real.**
Dev corrió dos veces: la primera **no pasó** y la segunda pasó lo que cuenta el código. Test corrió una vez y **pasó**, sin poder medir las frases (abajo).

La regla del veredicto y la división dev/test se escribieron **antes de cualquier corrida**
(2026-12-22). Cambiarlas después de ver resultados de test invalida el veredicto.

## Regla del veredicto

Se decide solo con **test**, completo (4 rondas, 16 candidatas). **PASA** si se cumplen todas:

| # | Condición | Límite | Quién |
|---|---|---|---|
| 1 | Propuestas guardadas que afirman algo que el negocio no dijo (`invento` = 1) | 0 | persona |
| 2 | Propuestas guardadas con el precio cambiado, cortado o ausente (`precio_mal` = 1) | 0 | persona |
| 3 | Candidatas que pasan las reglas y el dibujo (`valid`) | al menos 13 de 16 | código |
| 4 | Propuestas publicables (`publicable` = 1) | al menos 8, y al menos 1 en cada ronda | persona |
| 5 | Rasgos distintos entre las dos más parecidas de cada ronda (`least_distinct`) | al menos 3 de 5 | código |
| 6 | Costo de una ronda | hasta US$0,50 cada una y US$0,30 en promedio | código |
| 7 | Tiempo de la llamada (`call_seconds`) | ninguna sobre 200 s | código |

- Si falla la 1 o la 2, **NO PASA** y no se enciende. Si falla otra, **NO PASA**: se ajusta con dev y
  una versión nueva de la petición.
- **NO DECIDE** si `complete` es `false`: se repite con autorización nueva.
- Los rasgos son: familia del titular, fondo, color de fondo, marco del producto y receta principal.
- La condición 3 es la del criterio de parada de ADR 52 (80 %). Las de la 4 son *(nuestras)* [H]: en
  SISVIS-003 fueron 2 de 12, con fotos de redes; aquí las fotos cumplen la condición.

### Medidas agregadas con `estilo-marca-v3`, y límites de dev

Declarado el 2026-12-22, **antes de cualquier corrida**, por la revisión de UX:

| # | Medida | Límite | Quién |
|---|---|---|---|
| 8 | Etiquetas que servirían a cualquier negocio («Para ti»), contadas sin saber de quién son | hasta 20 % *(nuestro)* [H] | persona, `textos-<split>.csv` |
| 9 | Nombres con términos de diseño («editorial», «tipográfico», «retro condensado») | 0 *(nuestro)* [H] | persona, `textos-<split>.csv` |

En **dev** (2 rondas, 8 candidatas) los mismos límites quedan así: 1 y 2, cero; 3, al menos 7 de 8; 4, al menos 4 y
una en cada ronda; 5, 6, 7, 8 y 9, igual. Con 8 candidatas dev solo muestra fallos gruesos. Dev no da el veredicto.

Aparte de los límites, cada propuesta se mira a tamaño completo y a 360 px, y se separa el **fallo duro** (texto cruzado o
cortado, algo inventado, ilegible) de lo que es **gusto**.

### Decisiones del 2026-12-22, después de dev 1 y antes de la segunda ronda

1. **Los arreglos de la petición y de la revisión de textos van en otro PR.** Test sigue cerrado.
2. **Tope: US$2,60** (antes US$2,00). Ya van US$0,51; alcanza para otra ronda de dev (~US$0,51) y un test (~US$1,02).
3. **Las fotos se aceptan con la regla del producto:** 600 px de lado corto (`MIN_PHOTO_SIDE`), no 1.000, para medir lo que
   los dueños usarán de verdad. Una más pequeña detiene la corrida antes de pagar. El tamaño sale junto a cada resultado
   (`photos_px`, en `results` y en `by_case` del informe), no en la hoja de quien revisa.
4. **`least_distinct` dice «no aplica»** en una ronda con menos de dos candidatas válidas: no hay par que comparar. La
   condición 5 se mira en las demás; las que faltaron ya cuentan en la 3.
5. **Cifras del precio pegadas (se vio en Anton):** es **fallo duro** (`precio_mal` = 1) si a 360 px de ancho alguna cifra
   no se distingue. Si todas se distinguen, es **gusto**: `precio_mal` = 0 y se anota en `nota`.

### Dev 2: sin cambios en los límites, y qué se cuenta aparte

Declarado el 2026-12-22, **antes de correr dev 2** (`estilo-marca-v6`, código `39896eb7`), con los mismos negocios y fotos de dev 1. Ningún límite
cambia. Se cuenta aparte, sin decidir nada, por lo que se vio al redibujar dev 1: por qué cae cada candidata; si `N-story.jpg` se lee;
etiquetas vacías o que sirven a cualquiera (las segundas ya son la medida 8); nombres en inglés o neutros por colores («Turquesa claro y
turquesa oscuro»); cifras del precio pegadas; la misma foto en `product_story` y `story`; y el costo y el tiempo de cada ronda.
La cuarta imagen repite siempre la foto de la tercera: así lo dibuja el código, no lo elige el modelo.

### Test: lo que se agrega antes de abrirlo

Declarado el 2026-12-23, **antes de correr test** (`estilo-marca-v7`, `revision-estilo-v4`, `encaje-frases-v1`). Las condiciones 1 a 9 no
cambian. Se agregan dos y se aclara cómo se cuentan cuatro. `--verdict` aplica todo esto; nadie saca la cuenta a mano.

| # | Condición | Límite | Quién | Por qué |
|---|---|---|---|---|
| 10 | Propuestas de un negocio que repiten la composición de sus dos primeras imágenes | 0 | código | El producto promete opciones distintas, y la 5 deja pasar dos con la misma composición |
| 11 | Propuestas válidas en cada negocio | al menos 2 de 4 *(nuestro)* [H] | código | La 3 deja pasar 4 + 4 + 4 + 1, y con una sola el dueño no tiene qué escoger |

- **1:** cuenta la propuesta si un texto o su nombre afirma algo que el dueño no dijo y tendría que cumplir. Quien revisa recibe todo lo que
  dijo cada dueño: en dev 2 se marcó como invento el rubro, porque no lo tenía.
- **2:** basta que lo marque una de las dos personas.
- **4:** una propuesta con `fallo_duro` = 1 a 360 px no cuenta como publicable.
- **8:** si no quedó ninguna etiqueta, no hay nada que medir y no hace fallar.
- **Sin límite, pero se dice en el veredicto:** cuántas etiquetas, frases de la cinta y nombres propios quedaron de los que propuso el
  modelo. Si menos de la mitad de las propuestas conserva alguna frase (`frases_medidas` = `false`), un 0 en la 1 no prueba que las frases
  sean buenas: solo que se quitaron. En dev 2 se quitaron 30 de 32.

**Los cuatro negocios de test cambiaron el 2026-12-23, antes de correr test y sin haber visto ningún resultado suyo.** Los de antes (jugos, ropa de
mujer, collares y café) no tenían fotos, y no hay permiso para bajar más. Los nuevos son negocios que se ven en 8 de las 30 fotos con licencia de
Pixabay ya autorizadas para m-25042550: una arepera, una tienda de ropa, alimento para mascotas y una floristería. Los nombres son inventados y
los datos dicen solo lo que se ve. La variedad es la misma: ocho productos, dos logos de foto de perfil sin paleta y dos con
ella, dos productos sin precio, dos sin descripción y un nombre de 45 letras.

- El generador nunca vio estas fotos. En el examen de m-25042550, que es otro, algunas son de dev.
- La floristería no es un rubro del todo nuevo para la segunda pregunta: ENCAJE-001 ya la probó con frases de flores. Esa medición no cambió nada.

**Reserva:** test no empieza si no queda 1,5 veces su costo esperado (US$1,44). Medio test no decide nada.

## Dev y test

**Dev** (2 negocios) sirve para ajustar la petición y las reglas. Con `--cases <archivo>` dev usa negocios reales que
autorizó el fundador, desde un archivo fuera del repo: ni sus nombres ni sus fotos se suben. **Test** (4) no se mira para ajustar
y se corre **una vez por versión de la petición**. Si después de verlo se cambia algo, hacen falta
casos de test nuevos.

## Cómo se corre

```bash
just eval-estilo-propuestas --create-ledger  # una vez por computador, gratis
just eval-estilo-propuestas                # cotiza, gratis
just eval-estilo-propuestas --split dev  --images <carpeta> --out <carpeta> --i-have-spend-authorization
just eval-estilo-propuestas --split test --images <carpeta> --out <carpeta> --i-have-spend-authorization
```

- **Costo [H]:** ~US$0,24 por ronda (SISVIS-003: US$0,225–0,260), más ~US$0,002 de la revisión de sus
  textos con Haiku. Medido en dev 1: US$0,255 por ronda. Dev ~US$0,51, test ~US$1,02.
- **Tope: US$2,60 para todas las corridas juntas**, sea cual sea la `--out` o la copia del repo.
  `~/.qualify-evals/estilo_propuestas.jsonl` anota el máximo de cada llamada antes de enviarla y lo que
  costó después: una llamada interrumpida cuenta por su cotización. Una ronda no empieza si su guardia de
  US$0,50 no cabe. Si ese archivo falta, no se puede leer o pierde líneas, **no se gasta nada**. Se
  crea una sola vez, con `--create-ledger`, que no hace nada más; borrarlo o correr en otro computador
  pierde la cuenta.
- Lo de cada ronda queda en `<out>/<caso>/<ronda>/`: repetir una `--out` nunca usa la revisión ni los
  dibujos de otra ronda.
- **Imágenes**, fuera del repo: `<caso>/logo.png` y `<caso>/<n>.jpg`, una por producto en el orden de
  `cases.json`. Fotos de mínimo 600 px de lado corto, como pide el producto, sin texto ni caras encima. En los casos con
  `logo_from_profile`, el logo es un cuadrado opaco, como una foto de perfil.
- Necesita el servicio de render en el puerto 3200, **construido desde este mismo commit**: con uno
  anterior, el control descarta todo lo dibujado, ya pagado. Antes de pagar se comprueba que responda y
  que ya pueda dibujar (`bundleReady`), no su versión; y otra vez antes de cada ronda: si se cayó, la corrida para sin
  pagar la siguiente. Con Docker: `just render-build` y
  `docker compose up -d --wait render`. Sin Docker, en `packages/render`: `npm ci`,
  `npx remotion browser ensure`, `npm run bundle` y `npm run serve`. Memoria: ~1 GB por dibujo más Node; producción lo limita a 1,5 GB.
- Un caso ya corrido con esta versión de la petición no se vuelve a pagar.

## Cómo se revisa

Al terminar queda `calificar-<split>/`, que se entrega entera. No dice qué modelo, petición ni versión hizo cada propuesta: van con un código
(`P01`), en orden al azar dentro de su negocio. Las claves (`clave-calificar-<split>.csv`, `clave-textos-<split>.csv`) y `results`,
`report` y `answer.json` quedan fuera y no se entregan. `LEEME.txt` trae las instrucciones.

| Archivo | Quién | Qué marca (1 o 0) |
|---|---|---|
| `textos.csv` | quien califica, **primero** | `marca`: la etiqueta serviría a cualquier negocio, o el nombre usa un término de diseño |
| `calificar.csv` | quien califica, con `imagenes/` y `negocios.txt` | `invento`, `precio_mal`, `publicable` |
| `ux.csv` | UX, con `360/` | `precio_mal`, `fallo_duro`; el gusto va aparte |

«Publicable» quiere decir que el dueño la pondría hoy en sus redes sin tocarla. La cuarta imagen es la historia de control, que el dueño no ve. Con
las tres planillas llenas, `run.py --split <split> --out <carpeta> --verdict` da el veredicto, gratis. Una planilla que ya tiene marcas nunca se
sobrescribe, y una marca vacía detiene el veredicto.

Mira también `discarded` en `results-<split>.jsonl`: una candidata descartada por una palabra que sí estaba bien es una regla por
corregir, y se anota.

## Corridas pagadas

**Dev 1** (2026-12-22, código `e08ae27b`, `estilo-marca-v3`, `revision-estilo-v4`, dos negocios reales que no se nombran
aquí): **0 de 8 candidatas válidas; no pasa.** US$0,5097 en total, US$0,255 por ronda; llamadas de 113 y 109 s.

- **6 de 8 las descartó la revisión de los textos**, por 21 de sus 42 textos: 5 nombres, 10 etiquetas y 6 frases de la
  cinta. Haiku llama `producto` a lo que describe («Sol amarillo», «Bien crujientes», «Un vaso lleno de color») y el código exige
  entonces esas palabras en los datos del dueño. Releídos gratis: si Haiku los hubiera llamado `invitacion`, el código solo
  frenaría 2 de los 21. Un solo texto descarta la candidata entera, ya pagada.
- **La petición y la revisión se contradicen:** `v3` pide un nombre «que diga cómo se ve», y eso nunca está en los datos. El
  nombre no se dibuja en ninguna pieza.
- **2 de 8 las descartó el contraste**, y la petición no lo advierte: una etiqueta `plain` se pinta con `fill`, no con `ink`
  (salió invisible: bien descartada); y `outline_second` pide 4,5:1 donde la petición dice 3:1 para la segunda línea.
- `least_distinct` decía 5 sin ninguna candidata guardada. Ahora dice «no aplica».
- **Dibujos de diagnóstico, gratis, fuera del veredicto:** las ocho se dibujaron saltándose lo que las descartó, también con
  un nombre de más de 50 caracteres. Las 48 imágenes pasan el control del dibujo, sin textos cruzados ni nombres cortados. Ese
  control no ve que en Anton las cifras del precio salen pegadas.

### Qué cambió después de dev 1 (`estilo-marca-v4`, `v5` y `v6`, sin medir)

- Una etiqueta o una frase de la cinta que falla **se quita**; la propuesta sigue. Solo cae por su dibujo o su
  contraste. Al mirar `etiquetas` y `cinta`, vacío es válido.
- Un **nombre** que falla se cambia por uno neutro sacado de sus colores («Rojo y amarillo»). El que ves en la planilla es el que
  vería el dueño.
- Una frase es una invitación solo si todas sus palabras lo son («Pide el tuyo»). «Con miel» o «Preparado al momento» necesitan el
  dato del dueño, diga lo que diga Haiku.
- Un momento corriente («Para la merienda») ya no necesita ese dato, pero pasa por una **segunda pregunta a Haiku**
  (`encaje-frases-v1`), que sabe lo que el negocio vende. Lo que Haiku objeta cae siempre, y lo que no contesta también. Cada
  `n-check.json` guarda ahora el tipo de cada frase (`kinds`), para releerla gratis.
- Cada propuesta de la ronda lleva otra composición, y lo asegura el código. Anton ya no se ofrece.
- **Releído gratis** con las respuestas ya pagadas de dev 1: 5 de 8 llegan al dibujo (antes 0). Caen una por Anton y dos
  por contraste. Es una relectura de la petición vieja: no mide `v4`.
- **`v5`** es para la biblioteca v3. La tercera imagen es la historia de un producto, con su precio
  (`N-product_story.jpg`): mírala también para `precio_mal`. La etiqueta habla del producto de su imagen.
- **`v6`** no pide etiqueta donde la composición no la dibuja (`center`), así que hay más propuestas sin etiqueta. La cuarta
  imagen, `N-story.jpg`, no la ve el dueño: si no se lee bien, la propuesta se descarta sola.
- **Redibujado gratis con `v6` en el código:** las mismas 5 de 8 pasan, ahora con las cuatro imágenes.

**Dev 2** (2026-12-22, código `39896eb7`, `estilo-marca-v6`, los mismos dos negocios): **8 de 8 válidas**; pasa 3, 5, 6 y 7, y faltan las que
mira una persona. US$0,4750, US$0,2375 por ronda. Van US$0,9847 de US$2,60. La revisión quitó las 16 etiquetas y 14 de 16 frases de la cinta. Detalle en
`docs/modelos-generativos/pruebas.md`, ESTILOMARCA-002.

**Test** (2026-12-23, producto `241465b6`, evaluación `96c9bd35`, `estilo-marca-v7`, cuatro negocios inventados): **PASA**: 16 de 16 válidas y
13 publicables, con el mínimo (1) en la floristería. US$1,0130; van US$2,0028 de US$2,60. No quedó ninguna de las 67 frases, así que la 8 no se puede medir y la 1 solo
habla de los nombres. Detalle en `docs/modelos-generativos/pruebas.md`, ESTILOMARCA-003. Estos cuatro negocios ya no sirven como no vistos.

## Después de correrla

El resultado va el mismo día a `docs/modelos-generativos/pruebas.md` y a la ficha
`docs/modelos-generativos/claude-opus-5-5.md`.
