# SISVIS-003: propuestas de estilo con fotos de las redes, sin catálogo (m-25195545)

**Pregunta.** ¿Un negocio con logo y fotos de sus redes, pero sin catálogo, recibe propuestas de
estilo lo bastante buenas para publicar? (ADR 52, F3.)

**Diseño.** Tres negocios reales, una ronda por negocio, cuatro propuestas por ronda.
`claude-opus-5-5`, esfuerzo `high`, esquema `v1`, sin modelo de respaldo ni reintentos. El modelo
ve el logo y las fotos elegidas, y ningún producto del catálogo. Las propuestas pasan por
`validate_v1` y las dibuja `brand_still`, las dos piezas que ya están en `main`.

Las reglas de abajo se escribieron **después de mirar las fotos** de los tres negocios y **antes de
la primera llamada pagada**. No se cambian después de ver las propuestas.

## 1. Qué foto se elige

Conjunto: las 24 publicaciones más recientes de Instagram, con cada foto de los carruseles y la
portada de cada video.

Se descarta una foto si cumple cualquiera de estas:

| Código | Se descarta porque |
|---|---|
| D1 | La publicó otra cuenta (colaboración): la foto no es del negocio |
| D2 | Trae texto, marco, montaje o diseño encima. **Excepción:** si queda una zona sin texto de 400 px o más por lado con el sujeto entero, se recorta esa zona |
| D3 | Se reconoce la cara de un cliente o aparece un menor |
| D4 | El sujeto es de otro negocio o un personaje con derechos de autor |
| D5 | Está borrosa, oscura o sin un sujeto claro |

La marca impresa en el envase o en la ropa no cuenta como texto (D2).

De las que quedan, en este orden: **producto** (sujeto entero y centrado; gana la de más
resolución), **preparación o manos**, **local** sin caras y **persona** (solo el dueño o su equipo
con la ropa de la marca, y el dueño tiene que aceptarlo). La primera va a la pieza de producto, la
segunda a la segunda pieza y la tercera a la historia. Si hay una sola de producto, se repite en la
segunda pieza y la historia lleva la siguiente categoría.

## 2. De dónde sale el texto de la muestra

Sin catálogo no hay nombre de producto. El título (hasta 28 caracteres) y la descripción (hasta 60)
son palabras del propio negocio: la frase de la publicación de esa foto si nombra lo que se ve; si
no, la primera oferta de la biografía. Solo cambian mayúsculas, signos y emojis. Sin precio. El
horario sale de la biografía, y la pieza de horario solo existe si el negocio lo publica ahí.

El logo es la foto de perfil tal cual, y los colores los saca `extract_palette` de ese logo.

## 3. Qué cuenta como «publicable»

Una **pieza** es publicable si el dueño podría subirla sin retocarla. Tiene que cumplir las seis:

1. El sujeto se reconoce y no queda cortado.
2. La foto no se ve pixelada ni sucia al tamaño de un teléfono.
3. Todo el texto se lee y nada tapa a otra cosa.
4. El logo se lee y no parece un parche pegado.
5. No dice nada que el negocio no haya dicho.
6. Los colores son los de la marca o van con ella.

Una **propuesta** es publicable si lo son su pieza de producto y su historia.
Un **negocio** pasa si al menos 2 de sus 4 propuestas son publicables.

**Distinguibles:** dos propuestas lo son si difieren en 3 o más de estos 5: familia del titular,
variante de fondo, color de fondo (distancia RGB de 60 o más), marco del producto y receta de la
pieza de producto.

Descarte en el render: el de `check_render` (un texto achicado por debajo de 0,85 o un precio que no
se dibujó).

## 4. Tope de gasto

US$1,50 en total, contando los créditos de ScrapeCreators a US$0,0019, y US$0,50 por ronda. Antes
de cada llamada se cotiza el peor caso (entrada contada + `max_tokens` completos) y se rechaza si
pasa cualquiera de los dos. Cada intento se anota antes de salir, a su peor caso, y se corrige con
el uso real al volver.

## Correrlo

Los datos de los negocios viven fuera del repo (`QUALIFY_EVAL_OUT`), nunca en esta carpeta.

```bash
export QUALIFY_EVAL_OUT=<carpeta privada>
python packages/api/evals/estilo_fotos_redes/run.py photos    # recorta y prepara; sin costo
python packages/api/evals/estilo_fotos_redes/run.py quote     # cotiza las rondas; sin costo
python packages/api/evals/estilo_fotos_redes/run.py run --i-have-spend-authorization
python packages/api/evals/estilo_fotos_redes/run.py render    # valida, dibuja y arma las hojas
python packages/api/evals/estilo_fotos_redes/run.py control   # sin costo; ver abajo
```

`run` y `quote` leen la llave de `QUALIFY_ENV_FILE`. `render` y `control` necesitan el servicio de
`packages/render` en `--render-url`. `credits --credits N` anota los créditos de ScrapeCreators.

## Agregado después de la corrida (2026-12-22)

Las secciones 1 a 4 no cambiaron. `control` se escribió **después** de ver los resultados: dibuja las
mismas propuestas con la foto de perfil en círculo y otra foto en la historia. Se informa aparte y no
cuenta para el veredicto. Resultados: `docs/modelos-generativos/pruebas.md#sisvis-003`.
