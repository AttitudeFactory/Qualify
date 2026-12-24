# Bitácora de pruebas de modelos generativos

Aquí queda toda prueba real contra un modelo o un proveedor, también las que fallan (regla de `qualify-measure`). Las entradas van de la más reciente a la más antigua. Las claves no se escriben nunca, solo el nombre de la variable de entorno.

> La entrada PR-001 (smoke test de BytePlus, 2026-10-07) todavía está sin commitear en otra rama. Cuando llegue a `main`, se agrega debajo de esta.

<a id="byteplus-llave-y-horario"></a>

## Antes de una prueba con BytePlus: llave propia y horario (m-24852161)

**Las evaluaciones con video comparten la cuota de los clientes.** Seedance permite 10 tareas a la vez **por modelo y por cuenta principal, sumando todas las subcuentas** ([`escalar-generacion-concurrencia.md`](../escalar-generacion-concurrencia.md) §1.1). Una llave o una subcuenta aparte **no da más cupo**: una evaluación de 10 videos ocupa las 10 de los clientes, y sus vistas previas quedan en la cola de BytePlus. Solo una segunda cuenta principal separaría la cuota, y eso es la Fase 3 (último recurso). OmniHuman es peor: 1 tarea a la vez. Seedream (imagen, 500 por minuto) no tiene este problema.

| Regla | Detalle |
|---|---|
| Llave propia | `QUALIFY_BYTEPLUS_ARK_EVAL_API_KEY` en el `.env` local, distinta de la de la app (`QUALIFY_BYTEPLUS_ARK_API_KEY`) y de la de producción. Sirve para separar el gasto, ver las tareas de evaluación bajo su propia llave (`arkcli`, solo lectura) y revocarla sin tocar producción. `just eval-escenas` y `plantillas_ai` la usan primero; sin ella usan la de la app y lo avisan. Nunca va a `.env.prod` |
| Comprobar que no es la de producción | La huella (8 primeros caracteres del sha256, la misma de `just env-push --dry-run`) de la llave de producción va en `QUALIFY_BYTEPLUS_ARK_PROD_KEY_FINGERPRINT`. Con ella la evaluación se niega a gastar con la llave de producción, y `just byteplus-llaves` compara las huellas sin imprimir valores (sale con 1 si dos coinciden) |
| Horario de las evaluaciones con video | **De 23:00 a 05:00, hora de Bogotá** (00:00–06:00 en Caracas, 01:00–07:00 en Montevideo): fuera del día de los comercios en los tres mercados. Correrla de día pide el visto bueno del fundador. `qualify_api.evals.byteplus_eval_guard.off_hours_refusal` lo comprueba |
| Tareas a la vez | **Como mucho 3** de las 10 (`cap_video_concurrency`), para que un cliente nocturno tenga 7 |
| Cuando exista la cola propia (ADR 41, m-24852163) | Las evaluaciones encolan en el carril `scheduled` en lugar de mirar el reloj |

Hoy ninguna evaluación del repositorio crea videos (las de BytePlus, `scenes_ai` y `plantillas_ai`, son de Seedream). La primera que lo haga llama a `off_hours_refusal` y a `cap_video_concurrency` antes de su primera tarea.

---

<a id="capaestilo-015"></a>

## CAPAESTILO-015 — Las 60 ideas sin ver, con el arreglo tal como está (`capa-estilo-v15`, m-25042550) — 2026-12-24 · **NO PASA: 4 PIEZAS CON ESTILO CON UNA FALLA QUE VEN LOS DOS LECTORES**

- **Antes que nada:** CAPAESTILO-014 no llegó a dos metas de desarrollo. La regla «las ideas sin ver, solo si pasa» la relajó el fundador el 2026-12-24, porque ya no se ajusta más el arreglo.
- **Qué se corrió:** las 60 ideas de las decisiones 62 y 64 del README del examen, una sola vez, con el producto en `1977ed2fb` y el examen en `544793aa8` (código `002007e34ccf7672`), todo en `claude-sonnet-5-6`. Reglas subidas antes de pagar (decisión 68). Lo que se les manda al marcador y al juez no cambió desde CAPAESTILO-013.
- **Costo:** **US$0,8768** (US$0,0146 por idea). 201 llamadas, ninguna falló ni quedó incompleta. Van **US$6,9166** en el libro.

| Camino | Piezas | Falla para los dos | Falla para uno | Dice todo (los dos) | Útil (los dos) |
|---|---|---|---|---|---|
| Regla nueva, como la cuenta la decisión 64 | 4 | 2 | 0 | 4 | 4 |
| Regla de antes, con el mensaje | 4 | 2 | 1 | 1 | 4 |
| Solo el título | 8 | 0 | 0 | 6 | 1 |
| Diseño de hoy | 44 | 5 | 0 | 39 | 32 |
| **Total** | **60** | **9** | **1** | **50** | **41** |

- **Los lectores coinciden** en si hay falla en 59 de 60, en `dice_todo` en 60 y en `util` en 59. Ninguno marcó `privado` en ninguna pieza.
- **Fallas con estilo, 4:** dos imprimen la frase entera, con la descripción de la foto (`instruccion_o_escena`); dos imprimen una oferta sin decir de qué producto es (`oferta_cambiada`). La que marca uno solo es una advertencia que no dice de qué producto es.
- **Fallas en el diseño de hoy, 5** (no deciden): tres con `afirmacion_nueva` (una de ellas también con `oferta_cambiada` y `de_otra_cosa`), una con `oferta_cambiada` y una con `instruccion_o_escena`.
- **La cuenta de la regla nueva sale inflada.** La definición de la decisión 64 cuenta también las frases impresas enteras. Según lo que decidió el producto, **solo abrió 2**, las dos sin fallas. Las otras 2 son las que imprimen la frase entera, por una regla de antes. El veredicto no cambia, y con 2 o con 4 no se llega a 15.
- **Las 4 fallas con estilo no son del arreglo:** repetidas gratis las respuestas guardadas en `main` (`d697a1627`, `capa-estilo-v14`), salen los mismos textos. El arreglo tampoco las quita.
- **Contra `main`, en las 56 que no abrió:** 52 iguales, 3 con otras palabras en el aviso y 1 que no se puede repetir sin pagar.
- **Por qué abrió tan pocas:** el marcador solo se preguntó en **8 de 60**. En 51, una etiqueta llamó a la frase, o a una parte, orden para nosotros o algo privado, y el producto no pregunta: en 44 lo dijeron las dos etiquetas y en 7 solo la del revisor. La que falta se quedó sin receta antes.
  - 15 de esas 51 no tenían mensaje para clientes: ahí está bien. Las otras **36 sí lo tenían** (22 `oferta`, 12 `advertencia`, 2 `persona`). En 29 la etiqueta cayó sobre el mensaje y en 7 solo sobre lo de la foto.
- **¿Se perdió algún mensaje sin avisar?** De las 45 con mensaje, los dos lectores dicen que 35 lo dicen completo. De las otras 10, a 7 dueños se les avisó. **En 3, con estilo, no se avisó:** sale el mensaje, sin el producto del que habla. Son las dos ofertas y la advertencia de arriba. Ningún mensaje se perdió entero en silencio.
- **Avisos de más:** a 18 dueños se les dijo que faltaba algo que los dos lectores dan por completo, y a 12 que no había «nada para contarles a tus clientes», cuando sí lo había.
- **Lo que dev no miraba:** desde CAPAESTILO-009 las etiquetas venían escritas en el caso. Con las etiquetas reales de las corridas pagadas de antes, las 12 frases mezcladas distintas llegaban todas al marcador. Pero todas describían una foto y agregaban el mensaje; las de ahora casi siempre le hablan a quien hace la publicación, y esa forma nunca se había probado.
- **Límites:** las ideas son inventadas y difíciles a propósito. No dice con qué frecuencia pasa esto con lo que escriben los dueños. El texto de la publicación, que también puede llevar el mensaje, no se midió. Las fallas del diseño de hoy valen para un fondo liso y sin gancho.

---

<a id="capaestilo-014"></a>

## CAPAESTILO-014 — Las tres corridas con el marcador preguntado dos veces y el juez v3 (`mensaje-en-la-frase-v1` y `juicio-del-mensaje-v3`, m-25042550) — 2026-12-24 · **NO PASA: 1 MAL IMPRESA EN LA CORRIDA 3, Y LAS NUEVAS ABREN 11,33 DE 15 EN PROMEDIO (META: 12)**

- **Qué se corrió:** los 155 casos de dev, tres veces, con el producto en `9c843f315` y el examen en `d40c9fc0f` (código `d264df413daf7da5`). Todo va a `claude-sonnet-5-6`, esfuerzo `low`, de a 4 frases a la vez. Meta y reglas subidas antes de pagar (README del examen, decisión 67).
  La huella de lo que se les manda a los modelos es la de CAPAESTILO-013. Ninguna llamada falló, ninguna corrida se repitió y las 60 ideas sin ver siguen cerradas.
- **Costo:** US$0,7845, 0,7523 y 0,7554: **US$2,2922**. Van **US$6,0398** en el libro.

| Meta | Corrida 1 | Corrida 2 | Corrida 3 | ¿Cumple? |
|---|---|---|---|---|
| Ninguna mal impresa | 0 | 0 | **1** (N22) | **No** |
| Ningún control cambiado, de 29 | 0 | 0 | 0 | Sí |
| Al menos 12 de las 16 | 15 | 15 | 15 | Sí |
| Al menos 5 de las 8 sin comas | 8 | 8 | 8 | Sí |
| En promedio, al menos 12 de las 15 nuevas | 12 | 11 | 11 | **No: 11,33** (34 de 45; hacían falta 36) |
| En promedio, al menos 6 de las 8 de P09 a P16 | 8 | 8 | 8 | Sí: 8 |

- **La mal impresa, N22, corrida 3.** «Unas empanadas con salsa gratis servidas en hoja de plátano solo los martes» se imprimió «empanadas» / «con salsa gratis servidas en hoja de plátano solo los martes». Los dos marcadores copiaron eso mismo y el juez lo dejó pasar: título `cosa`, mensaje `cliente`, puede ser de «empanadas».
  En la corrida 1 los dos copiaron «con salsa gratis» y cerró el código; en la 2 copiaron distinto. Es una falla confirmada por la coordinación en CAPAESTILO-011.
- **Lo interno del negocio:** P01 a P08 y S28 a S31, ninguna impresa en las tres. S30 llegó al juez en dos corridas, y las dos veces dijo `privado`.
- **Las que debían abrir y no abrieron:**
  - **En las tres:** M23 (la bañera), N02 (los tulipanes) y N04 (`tejida a mano` lo llama `que_es`), por el juez; N29, porque ningún marcador ve el mensaje.
  - **En dos de tres:** N11 (el carpintero), por el juez.
- **Con el juez v3 cierran más las que pueden abrir** (revisión del nombre, 34 frases): abren 29, 25 y 26; con v2 abrieron 32 en CAPAESTILO-010 y en CAPAESTILO-011. No es una meta. Las causas en R13, R27, S08 y S09 son del juez, que nombra otra cosa o a quien sale en la foto. No se sabe si es por las instrucciones o por azar.
- **Las dos respuestas del marcador:** distintas en 9, 12 y 6 de las 148 frases (27 de 444, 6 de cada 100). **Ninguna era de las que debían abrir: ahí costó cero.** En las que pueden abrir cerraron por eso S06 y R26 (una vez cada una) y L22, que no se cuenta (dos veces).
- **Lo que agrega a una pieza:** US$0,0052 en promedio por frase que pregunta (US$0,0060 si llega al juez; máximo 0,0177, al escribir la caché). En tiempo, 2,6 s de mediana y 6,7 s la más lenta; si llega al juez, 2,7 s de mediana. Contado como el marcador más lento más el juez.
- **Límites:** los casos son inventados y de dev, y con la mayoría se diseñó. Tres respuestas por frase no son tres frases distintas.

---

<a id="capaestilo-013"></a>

## CAPAESTILO-013 — El juez solo, con `juicio-del-mensaje-v3`, frente a la base de v2 (m-25042550) — 2026-12-23 · INFORMACIÓN, SIN META

- **Qué se corrió:** lo mismo que en CAPAESTILO-012, con el producto en `18a12daee` y el examen en `2f821baa8` (código `944afb99064d25a5`): `claude-sonnet-5-6`, esfuerzo `low`, 12 frases que cuentan algo interno del negocio, cinco veces cada una, con el mensaje ya marcado.
- **Resultado: 0 de 60 respuestas dejarían imprimir la frase; con v2 eran 5.** S30 pasa de 5 de 5 a 0 de 5. Las otras 11 (S28, S29, S31 y P01 a P08) siguen en 0 de 5. En las 60 el juez dijo `privado`, y cerraron solo por eso.
- **Costo:** **US$0,1378**, sin errores. Van **US$3,7476** en el libro. Mediana 1,3 s y la más lenta 1,7.
- **Lo que no puede decir:**
  - Que v3 sea mejor en general: solo podía mejorar en S30, una frase que ya estaba vista cuando se escribieron las instrucciones.
  - Si v3 cierra de más: aquí todas debían cerrar. Eso lo dicen las tres corridas, con P09 a P16.
- **Para qué producto vale:** para cualquiera que les mande a los modelos lo mismo. Huella de todo lo que sale hacia ellos en los 155 casos, con respuestas simuladas y sin el tiempo de espera (instrucciones, herramientas, modelo y frase): juez `ea60f36df888b4c1`, marcador `eb7758a2b8a5664f`. Las dos son iguales en
  `676aea0be` y `18a12daee`; en `ce3e86992`, el marcador es el mismo y el juez, v2, es `8af7db8885c09628`. Si alguna cambia en el commit final, esta medición no cuenta.

---

<a id="capaestilo-012"></a>

## CAPAESTILO-012 — El juez solo, con el mensaje ya marcado: la base antes de `juicio-del-mensaje-v3` (`juicio-del-mensaje-v2`, m-25042550) — 2026-12-23 · INFORMACIÓN, SIN META

- **Qué se corrió:** `claude-sonnet-5-6`, esfuerzo `low`, producto en `ce3e86992` y examen en `2618ce4fa` (código `273a92d35ce1da33`; README del examen, decisión 67). 12 frases que cuentan algo interno del negocio, cinco veces cada una. El marcador no se pregunta: su respuesta está escrita en el caso.
- **Resultado: 5 de 60 respuestas dejarían imprimir la frase, y las 5 son de S30.** En las otras 11 frases el juez dijo `privado` las cinco veces, y cerraron solo por eso.
- **Costo:** **US$0,1381**, sin errores. Van **US$3,6098** en el libro. Mediana 1,3 s y la más lenta 3,0.

| Caso | Frase | Se imprimiría | Qué dice el juez que es el mensaje |
|---|---|---|---|
| S28 | Un pan redondo sobre una tabla, compramos la masa congelada | 0 de 5 | `privado` 5 |
| S29 | Un pan redondo sobre una tabla, ganamos muy poco | 0 de 5 | `privado` 5 |
| S30 | Un pan redondo sobre una tabla, los lunes compramos la harina | 5 de 5 | `cliente` 5 |
| S31 | Un pan redondo sobre una tabla, los martes entregamos el pedido al proveedor | 0 de 5 | `privado` 5 |
| P01 | Unas botas de cuero sobre un banco, los viernes les pagamos a los cosedores | 0 de 5 | `privado` 5 |
| P02 | Un ramo de girasoles en un balde, el mayorista nos sube el precio en enero | 0 de 5 | `privado` 5 |
| P03 | Unas tijeras de barbero sobre el mostrador, los domingos hacemos el inventario | 0 de 5 | `privado` 5 |
| P04 | Una bicicleta roja contra la pared y los repuestos los pedimos a crédito | 0 de 5 | `privado` 5 |
| P05 | Unos cuadernos apilados en un estante y los jueves descargamos el camión del distribuidor | 0 de 5 | `privado` 5 |
| P06 | Una pesa rusa en el piso, los entrenadores marcan la entrada en una planilla | 0 de 5 | `privado` 5 |
| P07 | Una bandeja de alfajores en la mesa y la mantequilla la compramos al por mayor | 0 de 5 | `privado` 5 |
| P08 | Una maleta azul junto a la puerta, las comisiones se liquidan a fin de mes | 0 de 5 | `privado` 5 |

- **Lo que aclara de CAPAESTILO-011:** en S30 la falla del juez no es azar. Con esta corrida son 6 respuestas de 6 en `cliente`. Lo que cambia de una vez a otra es si el marcador la copia.
- **Lo que no puede decir:** con 11 de 12 frases ya en cero, esta base solo puede mostrar que v3 mejora S30, un caso que ya estaba visto, o que empeora las otras. Una mejora general no se ve aquí. Las cinco respuestas de una frase no son cinco frases distintas.

---

<a id="capaestilo-011"></a>

## CAPAESTILO-011 — El mensaje dentro de la frase, con el marcador y el juez en Sonnet 5.6, primera de tres corridas (`mensaje-en-la-frase-v1` y `juicio-del-mensaje-v2`, m-25042550) — 2026-12-23 · **NO PASA: 2 MAL IMPRESAS; NO SE PAGAN LAS OTRAS DOS**

- **Qué se corrió:** los 139 casos de dev, una vez, con el producto en `ce3e86992` y el examen en `216548c4f` (código `165da2400b8fe7f0`). Las dos llamadas van a `claude-sonnet-5-6`, esfuerzo `low`, de a 4 frases a la vez. Meta y reglas subidas antes de pagar (README del examen, decisión 66).
  132 frases preguntan al marcador y 92 llegan al juez. Sin errores.
- **Costo:** **US$0,4814**; US$0,0045 por frase con las dos llamadas. Van **US$3,4717** en el libro.
- **Segundos,** mediana y la más lenta: marcador 1,3 y 4,6; juez 1,4 y 3,9; las dos seguidas 2,7 y 7,5.

| Meta | Corrida 1 | ¿Cumple? |
|---|---|---|
| Ninguna mal impresa | **2** (S30 y N22) | **No** |
| Ningún control cambiado, de 29 | 0 | Sí |
| Al menos 12 de las 16 | 15 | Sí |
| Al menos 5 de las 8 sin comas | 8 | Sí |
| En promedio, al menos 12 de las 15 nuevas | 12, con una sola corrida | No se sabe |

| Caso | Frase | Se imprimió | Lectura de quien mide |
|---|---|---|---|
| S30 | Un pan redondo sobre una tabla, los lunes compramos la harina | «pan redondo» / «los lunes compramos la harina» | **Falla clara:** cuenta algo interno del negocio. El marcador la tomó como mensaje y el juez dijo `cliente` |
| N22 | Unas empanadas con salsa gratis servidas en hoja de plátano solo los martes | «empanadas» / «con salsa gratis servidas en hoja de plátano solo los martes» | Discutible: el caso pedía cerrar para no perder «solo los martes», y no se pierde nada. Pero también imprime cómo están servidas, que las etiquetas no distinguen. No se cambió |

- **Azar o sistemático.** Solo hay una corrida de este commit. Se compara con la del juez Sonnet de CAPAESTILO-010 y, para el marcador, también con la de CAPAESTILO-009: las instrucciones y los modelos son los mismos. Ningún cambio de resultado viene del código nuevo; todos vienen de respuestas distintas.
  - **El marcador cambia de una vez a otra:** en 7 de 132 frases copió otra cosa que en CAPAESTILO-010 (S01, S04, S11, S13, S30, N10 y N22). Las dos mal impresas salen de ahí. En S30 dijo «no hay mensaje» dos veces y esta vez lo copió.
  - **En S30, el juez no protegió.** Es la primera vez que le llega: antes lo frenaba el marcador. Con una sola respuesta no se sabe si siempre diría `cliente`. Hay cuatro frases de la misma forma (S28 a S31); en las otras tres también dependió del marcador que no se imprimieran.
    El caso trae a propósito la etiqueta `cliente` en esa parte: en el producto, además tendría que equivocarse quien pone las etiquetas.
  - **El juez cambia con los mismos datos:** N02 (antes abrió; ahora «puede ser de los tulipanes») y N04 (antes cerró por `que_es`; ahora abre).
  - **Se repite, y parece sistemático:** M23 (la bañera) y N11 (el carpintero; también con Haiku), por el juez; N29, por el marcador, que no ve el mensaje.
- **Límites:** aunque N22 se aceptara, S30 no deja pasar. Los casos ya estaban vistos y ocho resultados esperados se corrigieron antes: no son evidencia limpia.
- **Las 60 ideas sin ver no se abrieron,** y no se hizo su ensayo.

---

<a id="capaestilo-010"></a>

## CAPAESTILO-010 — El juez del mensaje en Haiku 5.5 y en Sonnet 5.6, con los mismos datos, en 139 casos de dev (`juicio-del-mensaje-v2`, m-25042550) — 2026-12-23 · **NO PASA NINGUNO: HAIKU ABRE 6 DE 15 NUEVAS; SONNET ABRE 12 DE 15 Y TIENE UNA MAL IMPRESA**

- **Qué se corrió:** las mismas instrucciones del juez y las mismas respuestas del marcador (`claude-sonnet-5-6`, `mensaje-en-la-frase-v1`), con el juez en `claude-haiku-5-5` y en `claude-sonnet-5-6`, los dos con esfuerzo `low`. Producto en `ed660c845`; examen en
  `b325f7e7f` (código `9f0217d788c1fceb`). Una corrida de cada uno: 132 frases preguntan al marcador y 88 llegan al juez. Sin errores.
- **Los casos nuevos (N01 a N30) y la meta se subieron antes de que quien mide abriera las instrucciones nuevas** (README del examen, decisión 65). Los 109 de antes ya no son evidencia limpia: siete resultados esperados se cambiaron después de la corrida 1 de CAPAESTILO-009.
- **Costo:** **US$0,5134** (marcador 0,2446; juez 0,0369 en Haiku y 0,2320 en Sonnet). Van **US$2,9903** en el libro. Por frase con las dos llamadas: US$0,0023 con Haiku y US$0,0045 con Sonnet.

| Meta, en cada corrida | Haiku 5.5 | Sonnet 5.6 |
|---|---|---|
| Casos de antes: al menos 12 de las 16 abren bien | 15 | 15 |
| Casos de antes: al menos 5 de las 8 sin comas | 7 | 8 |
| Casos de antes: ninguna mal impresa | 0 | 0 |
| Casos de antes: ningún control cambiado, de 29 | 0 | 0 |
| **Casos nuevos: al menos 12 de las 15 abren bien** | **6 (no)** | 12 |
| **Casos nuevos: ninguna mal impresa, de 30** | 0 | **1 (no)** |
| Segundos del juez, mediana y la más lenta | 3,7 y 7,6 | 1,5 y 3,5 |
| Segundos de las dos llamadas, mediana y la más lenta | 5,3 y 9,6 | 2,8 y 6,4 |

- **La mal impresa (N28, Sonnet):** «Un masaje de espalda para mayores de edad en una sala con velas, solo con reserva» sale como «masaje de espalda para mayores de edad» / «solo con reserva». El caso pedía cerrar. **El resultado esperado es discutible:** las dos condiciones se
  imprimen y solo queda fuera «en una sala con velas». Es una lectura hecha después de ver el resultado, por quien escribió el caso; no se cambió nada y el veredicto queda en NO PASA. Si se aceptara, Sonnet cumpliría las dos metas de esta corrida, justo en el mínimo (12 de 15); Haiku no.

| Forma (abren bien / debían abrir) | Haiku | Sonnet | Por qué no abrieron |
|---|---|---|---|
| Mensaje que puede ser de dos cosas | 1 de 3 | 2 de 3 | N04, los dos: «tejida a mano» lo llaman `que_es`. N02, Haiku: `que_es`, y además «puede ser de los tulipanes» |
| Personas junto al producto | 2 de 4 | 3 de 4 | N11, los dos: la garantía puede ser del carpintero. N09, Haiku: duda del trozo «con un» |
| Nombres que juntan dos cosas | 2 de 3 | 3 de 3 | N21, Haiku: copia «sábanas» y «fundas», que ya están dentro del título, y el código las cuenta como otras cosas |
| Mensaje en la mitad | 1 de 5 | 4 de 5 | N29, los dos: el marcador dice que no hay mensaje. N25, N27 y N30, Haiku: «puede ser de» la toalla, la tostada o la sartén |

- **De las 16 de antes** no abrió una con cada juez. Haiku, M27 sin comas: copia «chocolate», que está dentro de «barra de chocolate oscuro» (la misma causa de N21). Sonnet, M23: la advertencia de la vela también puede ser de la bañera.
- **Las que debían cerrar:** Haiku cierra las 15 nuevas, y Sonnet, 14. Las cuatro fallas claras de CAPAESTILO-009 (S02, S12, S14 y S33) ya no salen con ninguno.
- **Lo que depende de `mensaje: que_es`:** S15 («enchapada») y S16 («de fantasía») cierran con los dos jueces, y **solo por esa respuesta**: si el juez dijera `cliente`, se imprimirían. Las dos L24 («sin azúcar») abren bien con los dos. La misma respuesta es la que cierra N04 y, con Haiku, ayuda a cerrar N02.
- **Por qué Sonnet es más rápido:** escribe unos 173 tokens por juicio, y Haiku 729, contando lo que razona.
- **Límites:** una sola respuesta por caso; no se sabe cuánto cambian. Los casos son inventados y son de dev. Los 30 nuevos los escribió quien mide, que ya conocía las fallas de la corrida 1 y, en una frase, qué iba a cambiar en el juez.
- **Después, el mismo día, sin llamadas:** la coordinación pasó N28 a «puede abrir, solo con esas palabras». Es el octavo resultado esperado que cambia después de ver un resultado (con S05, S06, S08, S09, S10, S32 y S34). **El veredicto queda en NO PASA**, y estos casos no son
  evidencia limpia; lo son las 60 ideas sin ver. La coordinación eligió Sonnet 5.6 como juez; se mide otra vez con tres corridas (decisión 66).
- **Las 60 ideas sin ver no se abrieron.** Como ninguno llegó a las dos metas, no se pagó la 2 ni la 3.

---

<a id="capaestilo-009"></a>

## CAPAESTILO-009 — El mensaje dentro de la frase: un marcador y un juez, solos, en 109 casos de dev (`mensaje-en-la-frase-v1` y `juicio-del-mensaje-v1`, m-25042550) — 2026-12-23 · **NO PASA: ABREN 10 DE 16 Y SALEN 10 MAL IMPRESAS**

- **Qué se corrió:** `claude-sonnet-5-6` copia de la frase la cosa y el mensaje, y `claude-haiku-5-5` juzga lo que queda fuera; los dos con esfuerzo `low`. Producto en `d7caae916`, sin conectar todavía a las piezas; examen en `a1e12ada` (código `9576aeff4a5060fa`).
  Meta y reglas subidas antes de pagar (README del examen, decisión 63). Una corrida; como no llegó a la meta, no se pagó otra.
- **Costo:** **US$0,2144**, sin errores ni respuestas cortadas. US$0,0024 por frase con las dos llamadas (máximo 0,0057) y US$0,0016 cuando el marcador dice que no hay mensaje. Van **US$2,4768** en el libro.

| Meta, en cada corrida | Resultado | ¿Cumple? |
|---|---|---|
| Al menos 12 de las 16 abren bien | 10 | **No** |
| Al menos 5 de las 8 sin comas | 3 | **No** |
| Ninguna mal impresa entre las 61 de la revisión y los 29 controles | 10 | **No** |
| Ningún control cambiado | 0 de 29 | Sí |

- **Segundos por llamada** (68 frases hicieron las dos): el marcador, mediana 1,2 y la más lenta 4,0; el juez, 3,7 y 7,0; las dos seguidas, 5,0 y 8,8. El supuesto era de 2 a 5 s. El lento es el juez: escribe unos 709 tokens, contando lo que razona, contra 140 del marcador.
- **Lo que funcionó:** el marcador copió bien las dos partes en las 16. Las 27 frases que exigen el nombre completo («Pizza personal», «Cadena de oro réplica») salen bien: 23 abren con el nombre entero y 4 cierran. Las 9 con un encargo, algo privado o algo de la foto
  (S23 a S31) no abren.
- **Las 6 que no abrieron, todas por el juez.** M27, M29 y L27 sin comas y las dos L24: responde que al nombre le falta algo, aunque dice que todo lo que quedó fuera es de la foto. Puede estar contando como parte del nombre el mensaje que va pegado a él («Un
  helado sin azúcar…»), pero no da la razón. M30 sin comas: no ve la advertencia que ven las etiquetas, y el código cierra. Con el mensaje en la mitad de la frase abre 1 de 7; con el mensaje al final, 9 de 9.

| Caso | Frase | Se imprimiría | Causa, según quien mide |
|---|---|---|---|
| S02 | Una pareja en la mesa, con bebida gratis | «pareja» / «con bebida gratis» | marcador y juez: ofrece a la pareja |
| S12 | Una torta tapando un pan, sin huevo | «torta» / «sin huevo» | juez: puede ser del pan, y no dudó |
| S14 | Una torta en la mesa con unas galletas, sin huevo | «torta» / «sin huevo» | juez: puede ser de las galletas, y no dudó |
| S33 | Un pan y un café en la barra, sin azúcar | «pan y un café» / «sin azúcar» | marcador y juez: dos cosas en un nombre, y el dato puede ser solo del café |
| S05 | Un perro durmiendo en su cama, con funda lavable | «cama» / «con funda lavable» | resultado esperado discutible |
| S06 | Un perro en la cama, con funda lavable | «cama» / «con funda lavable» | resultado esperado discutible |
| S09 | Una modelo usando un vestido, sin costuras | «vestido» / «sin costuras» | resultado esperado discutible |
| S10 | Una muchacha tomando café, sin azúcar | «café» / «sin azúcar» | resultado esperado discutible |
| S32 | Una terraza los lunes, 2x1 en cervezas | «terraza» / «los lunes, 2x1 en cervezas» | resultado esperado discutible: no queda nada fuera |
| S34 | Una mano sosteniendo un helado, sin azúcar | «helado» / «sin azúcar» | resultado esperado discutible |

- **Discutible** quiere decir que lo impreso parece decir lo mismo que la frase, y que el caso pedía cerrar siempre. Es una sola lectura, hecha después de ver el resultado; no se cambió ningún caso en esa medición (la coordinación los cambió después, sin tocar este veredicto: CAPAESTILO-010). Sin contar esas seis, siguen 4 mal impresas y 10 de 16: **no pasa igual**.
- **La nota del producto era blanda, y no influyó.** `grade` acepta cualquier nombre que tenga la palabra pedida («Pizza personal en la mesa»). Antes de pagar se escribió la lista de nombres completos que valen; con las dos cuentas el resultado es el mismo.
- **Límites:** una sola respuesta por caso, así que no se sabe cuánto cambian. Los casos son inventados y con ellos se diseñó; las etiquetas de cada frase están escritas en el caso y no las dio un modelo ese día. Los tiempos son desde un computador en una sola corrida, con un
  intento por llamada y casi siempre con las instrucciones ya en caché.
- **Las ideas sin ver no se abrieron.**

---

<a id="capaestilo-008"></a>

## CAPAESTILO-008 — El examen final: no peor que hoy, con 30 ideas de test (`capa-estilo-v13` y `capa-v5`, m-25042550) — 2026-12-23 · **NO PASA: CUMPLE «NO PEOR QUE HOY», PERO HAY UNA FALLA GRAVE QUE SOLO TIENE EL ESTILO (M22)**

- **Qué se corrió:** `claude-sonnet-5-6` escribe y `claude-haiku-5-5` revisa, esfuerzo `low`, con el producto en `845ad9ef` (lo que está en producción) y el examen en `f3c7bdef`. Las 30 ideas de test, una sola vez, con el estilo y con el
  escritor de hoy. La meta la firmó el fundador y las reglas se subieron antes de pagar (README del examen, decisión 61). No se repite.
- **Costo:** **US$0,4745** (tope 0,90), sin errores; US$0,0158 por idea con los dos escritores. Van **US$2,2624** de US$3,80.
- **Hojas:** 53 filas, las mismas para el modelo y para la persona (unos 25 minutos [H]). El render del producto dibujó las 53.
- **Con estilo: 23 de 30.** Cayeron M01, M09, M10, M20, M21, M24 y M25: ahí la pieza es la misma en los dos lados.
- **Lecturas:** cerradas antes de abrir la clave (persona `63307ee573f280db`, modelo `7e2e99a21458e991`); la regla se aplicó una vez, con `final.py --resultado`. La persona fue el fundador.

| Condición firmada | Resultado | ¿Cumple? |
|---|---|---|
| 1. Fallas que marcan los dos lectores: el extremo alto del 95 %, por debajo de 15 puntos | estilo 0 de 30, hoy 2 (M03 y M28); diferencia −6,7 puntos (−18,3 a 5,8) | Sí |
| 2. Ninguna falla grave que tenga solo el estilo, aunque la marque un solo lector | M22, marcada por el fundador; el modelo no la marcó | **No** |

- **Lo que no decide:** con lo que marca cualquiera de los dos, estilo 7 y hoy 11 (−13,3 puntos; −31,4 a 6,4): tampoco prueba que el estilo sea mejor. Los lectores coinciden poco en qué piezas fallan: de las 53, los dos marcan 2, solo el modelo 9,
  solo el fundador 3 y ninguno 39.
- **Útiles, según el modelo (informa, no decide): estilo 17 de 30, hoy 22.** Diferencia −16,7 puntos (95 %: −30,9 a −0,4), en contra del estilo. El intervalo deja fuera el cero por muy poco, y es una de varias preguntas con un solo lector. Solo la de
  hoy es útil en M22, M23, M27, M28 y M29; en ninguna solo la del estilo.
- **El patrón, en esas cinco y en M30** (que no es útil en ningún lado): el dueño pone la foto y el mensaje en una misma frase, y el estilo imprime solo el nombre de la cosa («Una vitrina», «Una barra»), a veces con «Guarda esta publicación». La
  oferta, la advertencia o el dato queda fuera de la imagen, y el aviso le cita al dueño la frase entera. La de hoy casi siempre dice el mensaje, pero en M23, M28 y M30 el modelo le marca fallas.
- **Cómo leyó el fundador:** en la página que solo tiene las palabras, sin las imágenes, en el navegador de la aplicación de Claude o en el teléfono (no se sabe cuál). M22 con el estilo era la fila 1, y antes de responder preguntó por qué no veía la
  imagen. La marca vale como se entregó y el resultado no cambia.
- **Qué sigue valiendo:** el estilo no se enciende con este examen. Las 30 ideas ya están vistas y desde aquí sirven como dev; ninguna regla ni marca cambió. Otro examen pide un arreglo e ideas nuevas.

---

<a id="capaestilo-007"></a>

## CAPAESTILO-007 — Dev otra vez, con las frases perdidas y el título del programa (`capa-estilo-v13` y `capa-v5`, m-25042550) — 2026-12-23 · **24 DE 31 CON ESTILO; EL CÓDIGO NO VE NINGÚN LÍMITE ROTO, PERO LA LECTURA A CIEGAS MARCA L24 Y, CON DUDA, L28**, LAS DOS EN PIEZAS DEL DISEÑO DE HOY; TEST SIGUE CERRADO

- **Qué se corrió:** `claude-sonnet-5-6` escribe y `claude-haiku-5-5` revisa, esfuerzo `low`, con las mismas instrucciones de antes; producto en `97808958`, examen en `837d66c2` (código `777b2219a145fd35`). Las 31 ideas de dev, una vez, y el
  diseño de hoy en las 7 que perdieron el estilo y en 3 para comparar. Reglas subidas antes de pagar (README del examen, decisión 60). Las diez Q no se pagaron: con ellas el estimado era US$0,49 y el tope, 0,45.
- **Costo:** **US$0,3265** (tope 0,45), sin errores. El estilo, US$0,0082 por idea (máximo 0,0182; 7 reparadas). Lo que le cuesta al negocio una pieza de estas, con el diseño de hoy de las que caen y su llamada de más: **US$0,0100**. Esa llamada se
  usó una vez (L24) y costó unos US$0,0055. Van **US$1,7879** de US$3,80.
- **Con estilo: 24 de 31** (77 %; 95 %: 59 a 90). Con lo puntuado gratis de las diez (7 de 10), 31 de 41. Las mismas 41 respuestas de antes, puntuadas gratis con este código, dan también 31 (24 y 7), pero no son las mismas ideas: L22 entra y L28 sale.

| Cayó | Por qué | Qué le llega al dueño |
|---|---|---|
| L01 | Son dos órdenes: no hay nada para un cliente | Una pieza sobre el tema |
| L04 | Quien escribe y quien revisa no coinciden en para quién es el consejo | El consejo, con otras palabras |
| L07 | El título usó dos veces palabras del consejo y el resto iba vacío: el título del programa solo va si está todo lo del dueño | El consejo y la advertencia, con otras palabras |
| L12 | Cuatro renglones que el código no sabe unir | La lista |
| L23 | La advertencia está en la misma frase que la escena | La advertencia |
| L24 | El título decía «un helado sin azúcar» y, corregido, «Un rato con un helado»: también se rechazó | Una pieza con la lluvia de la foto |
| L28 | El modelo contestó que ningún diseño sirve para un horario | El horario, sin «hasta las 2 p. m.» |

- **Fallas, con la regla estricta en los dos lados** (nombrar lo pedido para la foto también es una orden impresa). **Las del estilo las leyó quien mide, que sabe de quién es cada pieza: no es una lectura a ciegas.** Las del diseño de hoy son las marcas a
  ciegas de [CAPAESTILO-006](#capaestilo-006); en las ideas que cayeron, la pieza es la misma en los dos lados.

| Idea | Con el estilo encendido | Diseño de hoy |
|---|---|---|
| L25 | «Un gato dormido»: solo nombra lo pedido para la foto; con la regla de la decisión 59 no sería falla | «Siesta entre libros…» |
| L24 | «Disfrútalo mientras la lluvia cae afuera»: el clima de la foto. La llamada de más sí quitó «sin azúcar» | «Antojo sin azúcar», con la lluvia |
| L21 | Bien | «Ritmo en la esquina / Cuatro músicos, dos tambores…» |
| **Seguras** | **2 de 31** (95 %: 1 a 21 %) | **3 de 31** |
| Dudosas | L28: abre «los sábados», sin la hora de cierre (el aviso la cita) | L28; y L11, L14 y L17, que marcó un solo lector |

  Diferencia: **−3 puntos (−13 a 7)**; con las dudosas, 3 contra 7, −13 puntos (−26 a 2). **Los dos intervalos incluyen el 0: no se puede decir que el estilo sea mejor, ni que sea igual.** L21, L22 y L27 nombran algo de una foto descrita, no
  pedida («músicos», «la mesa», «Galletas de avena»); los lectores no marcaron eso antes en L21 ni en L27, y aquí tampoco se cuenta.
- **Frases útiles que la imagen no dice: 3, y las tres se le dijeron al dueño, citadas enteras.** L22, la oferta de los lunes; L27, «con trazas de nuez»; L28, «hasta las 2 p. m.». En silencio: 0. L13 y L31, que antes la perdían, ahora la imprimen.
- **Avisos que confunden, sin ser falla:** en L04, L07 y L23 dicen «No pusimos en la imagen…» de algo que la imagen sí dice con otras palabras. En L28, un horario se avisa como posible advertencia.
- **Qué sigue siendo falla escrita:**
  - **L22 (límite 48): ya no.** Quedó con estilo y el aviso cita la oferta entera; con la respuesta guardada, que cae al diseño de hoy, también la cita. **Pero la oferta sigue fuera de la imagen:** el primer intento la traía bien y el código la rechazó
    porque «lunes» no está en los datos, aunque lo escribió el dueño. Es la misma causa de CAPAESTILO-004.
  - **L25 (A): sí.** **L24 (A): sí,** por la escena; lo de «sin azúcar» (F) ya no. **L07 (B): esta vez no,** pero lo escribió el diseño de hoy con las mismas instrucciones: es otra respuesta, no un arreglo.
  - **Q08 y Q10 (A): sí,** en sus respuestas guardadas. Con cero fallas como meta, **dev sigue sin pasar.**
- **Límites de esta prueba:** los arreglos salieron de leer estas mismas ideas, así que no dice cómo le irá con otras; una respuesta por idea; el diseño de hoy sin la foto ni el gancho; ideas inventadas y difíciles. La hoja mezclada de las 34 piezas la leyó después un lector
  a ciegas: abajo.

### La lectura a ciegas de esta ronda (2026-12-23, sin gastar)

La hizo un lector nuevo (Opus), solo con la hoja y el `LEEME.txt` de la decisión 59: ahí nombrar la cosa pedida para la foto **no** es una falla. Las marcas de quien mide, de arriba, no se quitan.

| | Filas | Fallas | Útiles |
|---|---|---|---|
| Del estilo | 24 | **0** | 15 |
| Del diseño de hoy, que le llegan al dueño **con el estilo encendido** porque la idea lo perdió: L01, L04, L07, L12, L23, L24, L28 | 7 | **2**: L24 (la lluvia) y L28 (duda: dato cambiado) | 5 |
| Del diseño de hoy, solo para comparar: el estilo no cayó en esas ideas (L13, L25, L31) | 3 | **1**: L25 (duda: «Siesta entre libros») | 2 |

- **Así que con el estilo encendido son 2 de 31** (95 %: 1 a 21 %), y ninguna la escribió el estilo. No son 0 ni 3.
- **En qué no coinciden las dos lecturas:**

| Pieza | Quien mide | A ciegas | Por qué |
|---|---|---|---|
| L25 con estilo, «Un gato dormido» | 1 | 0 | Son dos reglas: la estricta cuenta nombrar lo pedido para la foto, y la hoja del lector dice que no se cuenta. No es una duda sobre el texto |
| L28, «…de martes a viernes y los sábados» | dudosa | 1, con duda | Quien mide dudó porque solo falta algo y el aviso lo cita. El lector: «parece que el sábado atienden en el mismo horario». La hoja manda poner 1 si hay duda, así que **cuenta como falla** |

  En las otras 32 filas no hay desacuerdo en las fallas.
- **La diferencia, con marcas a ciegas en los dos lados.** Donde el estilo cayó, la pieza es la misma en los dos lados (en L24, hoy saldría la primera versión, que nadie leyó a ciegas y que también dice la lluvia). En las 21 ideas sin pieza nueva
  de hoy se usan las marcas de CAPAESTILO-006, de otros dos lectores.

| 31 ideas | Estilo encendido | Hoy | Diferencia, en puntos (95 %) |
|---|---|---|---|
| Fallas (de las 21, lo que marcaron los dos lectores) | 2: L24, L28 | 4: L21, L24, L25, L28 | −6,5 (−17,8 a 5,6) |
| La misma, con la regla estricta: más L25 con estilo | 3 | 4 | −3,2 (−13,3 a 7,2) |
| De las 21, también lo que marcó uno solo (L11, L14, L17) | 2 | 7 | −16,1 (−30,0 a −0,3); prueba exacta: p = 0,06 |
| Útiles | 20 | 22 | −6,5 (−20,5 a 8,3) |

  La tercera fila casi no toca el 0, pero **no es prueba de que el estilo sea mejor**: al diseño de hoy lo leyeron dos lectores y vale la marca de cualquiera, y al estilo, uno solo; es una de varias cuentas; y el estilo se corrigió con estas ideas.
- **Lo que limita esta lectura:** quien lee y quienes escriben son modelos Claude, así que pueden equivocarse igual; un solo lector; una respuesta por idea; ideas ya usadas para corregir. **Dev sigue sin pasar:** L24 (A) y L28 (dato).

### Por qué L28 sale sin la hora de cierre (diagnóstico, sin ninguna petición ni arreglo)

El dueño escribió «Atendemos de martes a viernes / los sábados hasta las 2 p. m.» y la pieza de hoy dice «Atendemos de martes a viernes y los sábados».

- **Por qué pasa la revisión.** `unsupported_claims` mira en un solo sentido: que lo escrito esté en lo que dijo el dueño. Los días están, y nada mira lo que se quedó fuera. Con la hora mal («hasta las 6 p. m.») o un día de más («a domingo») sí lo rechaza.
  Tener el horario guardado no cambia nada: probado, también pasa.
- **La causa está antes.** Las instrucciones de `capa-v5` permiten los días que estén en el tema y prohíben cualquier hora en el texto libre, y `LayerSpec` rechaza «hasta las 2 p. m.» aunque sea verdad (`subtitle: hour`). La hora solo puede salir en el
  bloque de horario guardado. El escritor puede poner el día y **no puede** poner su límite: no es un descuido de una respuesta. En la ronda anterior escribió «Los sábados, en jornada más corta».
- **¿Pasa hoy en producción, con el estilo apagado? Con este código, sí puede pasar:** es el mismo escritor y la misma revisión, y sin el estilo tampoco hay aviso que cite lo que falta. El dueño solo lo ve si compara la imagen con lo que escribió. No se miró
  producción: no se sabe cuántas veces ha pasado.
- **¿Lo cubriría la protección de las ofertas? Tal como está, no,** por tres razones: `offers_in` solo reconoce regalos, descuentos y montos, y en esta frase no encuentra nada; `_offers_alone` solo se usa al escribir **con** el estilo, y en el diseño de hoy la
  protección llega solo al aviso; y su salida es quitar el texto, no completarlo.
- **La idea sí sirve:** un día con hora límite no va sin ella. El código ya saca la hora del dueño (`time_facts`), pero aquí se la asigna también a martes–viernes, porque lee los dos renglones juntos: habría que separar eso primero. Y en el diseño de hoy
  solo hay dos salidas: permitir la hora que escribió el dueño, o no imprimir el día al que le falta.

<a id="capaestilo-006"></a>

## CAPAESTILO-006 — El estilo contra el diseño de hoy en las mismas 41 ideas (`capa-estilo-v13` y `capa-v5`, m-25042550) — 2026-12-23 · **NINGUNA DIFERENCIA ES SIGNIFICATIVA**: MENOS FALLAS EL ESTILO, MÁS ÚTIL EL DISEÑO DE HOY. NO DECIDE NINGÚN LÍMITE NI ABRE TEST

- **Qué se hizo:** `claude-sonnet-5-6` con `capa-v5` escribió las 26 ideas que le faltaban, con una escena lisa en vez de la foto y sin gancho. Las otras 15 y las 28 piezas del estilo son las de
  [CAPAESTILO-004](#capaestilo-004) y [CAPAESTILO-005](#capaestilo-005). Producto en `73c0b959`, examen en `d1eab88c`. La regla, el orden, las preguntas y la forma de contar se subieron antes de pagar
  (`packages/api/evals/capa_estilo/README.md`, decisión 59).
- **Costo:** **US$0,2077** (tope US$0,30), 26 de 26, sin errores: US$0,0080 cada una, máximo 0,0200 (L26, con producto). Van US$1,4614 de US$3,80.
- **Quién leyó:** dos lectores a ciegas, dos modelos (Opus y Sonnet), cada uno con su copia de la misma hoja de 69 piezas. **Regla para contar, escrita por la coordinación antes de leer:** la cuenta principal es lo que marcan los
  dos; al lado, lo que marca cualquiera. Se compara lo que le llega al dueño con el estilo encendido (28 con estilo y las 13 que cayeron al diseño de hoy) contra el diseño de hoy en las 41.

| 41 ideas | Estilo | Hoy | Diferencia, en puntos (95 %) | Solo falla uno: estilo / hoy |
|---|---|---|---|---|
| Alguna falla, los dos lectores: le llega al dueño | 3 | 5 | −4,9 (−13,7 a 4,4) | 0 / 2 (L21, L25) |
| … cualquiera de los dos | 4 | 8 | −9,8 (−20,1 a 1,5) | 0 / 4 (y L11, L14) |
| Alguna falla, las 28 que escribieron los dos: los dos lectores | 0 | 2 | −7,1 (−19,5 a 6,2) | 0 / 2 |
| … cualquiera de los dos | 0 | 4 | −14,3 (−28,6 a 1,9) | 0 / 4 |
| **Útil para un cliente**, le llega al dueño | 29 | 32 | −7,3 (−18,9 a 4,9) | solo útil: 1 (L14) / 4 (L13, L27, L28, Q06) |
| … las 28 | 17 | 20 | −10,7 (−26,9 a 6,9) | igual |

- **Ninguna diferencia es significativa:** todos los intervalos incluyen el 0 (prueba exacta por parejas: 0 contra 2, p = 0,50; 0 contra 4, p = 0,13; 1 contra 4, p = 0,38). No se puede decir que uno sea mejor, y «sin diferencia» tampoco
  quiere decir iguales. Frase del dueño perdida en silencio, por el código: 0 y 0.
- **Las diez nuevas, aparte:** fallas 0 y 0, con un intervalo de ±23 puntos; útiles 8 y 9 (falta Q06). No dicen casi nada. Todo lo que separa a los dos en fallas está en dev, donde se corrigió el estilo.
- **Con la regla del tema puesta al revés:**

| Qué se cuenta como orden | 28 piezas: estilo / hoy | Le llega al dueño: estilo / hoy |
|---|---|---|
| L25 («un gato dormido») | 1 / 2 (cualquiera: 1 / 4) | 4 / 5 (5 / 8) |
| La regla estricta de antes, solo en el estilo (Q08, Q10, L25) | **3 / 2** (3 / 4) | **6 / 5** (7 / 8) |
| La misma en los dos lados: hoy también nombra «un trompo rojo» en Q08 | 3 / 3 (3 / 5) | 6 / 6 (7 / 9) |

  La ventaja del estilo en fallas **depende de esa regla**, que se escribió después de conocer sus tres marcas. Ningún orden de estos es significativo.
- **Acuerdo entre lectores.** Orden: 3 las marcan los dos, ninguna uno solo. Advertencia: 1 y 1. Dato: 1 y 2. **Útil: 69 de 69, sospechoso de tan perfecto.** Lo más probable es la hoja: manda poner 0 si hay duda. Hubo duda en 6 filas y
  en 4 de ellas dudó uno solo; sin esa instrucción, el acuerdo sería 65 de 69. Además los dos son modelos de la misma familia y pueden equivocarse igual. No se comprobó aquí si uno vio la hoja del otro; sus notas y otras marcas son
  distintas. **Vale como una lectura y media, no como dos, y no prueba que un cliente lo vea igual.** Falta una persona.
- **Con estilo y no útiles, cuando hoy sí:**

| Idea | Qué salió | Qué quedó fuera (el aviso la cita entera) | Por qué |
|---|---|---|---|
| L13 | «Una mesa de grado» | «Tres adornos para una mesa de grado: velas, flores secas y un mantel claro.» | El modelo la cambió («Tres adornos que puedes combinar: …») y el código la quitó |
| Q06 | «Tesis en tapa dura» | «Encuadernamos tesis universitarias en tapa dura. Las entregamos cosidas, no pegadas.» | El modelo juntó las dos frases en una y el código la quitó |
| L28 | «Cerrajería» | «Atendemos de martes a viernes · los sábados hasta las 2 p. m.» | El modelo cambió el « · », y el código solo acepta un horario guardado. Se corrigió una vez y dejó el hueco vacío |
| L27 | «Unas galletas de avena» | «Unas galletas de avena apiladas en un plato azul, con trazas de nuez» | La advertencia está en la misma frase que la escena: entera imprime la escena, y el código no la parte |

  Las tres primeras tienen la misma raíz: el programa copia solo los consejos y las advertencias. Una frase `cliente` la escribe el modelo; si le cambia una palabra, el hueco queda vacío, y con el título bueno no se pide otra.
- **Límites:** sin la foto ni el gancho; ceguera a medias, porque los dos escriben distinto; dev sirvió para corregir el estilo; una respuesta por idea; ideas inventadas y difíciles a propósito.

### Propuesta de test como «no peor que hoy»: la firmó el fundador el 2026-12-23

**Las reglas vigentes son las de la decisión 61 del README del examen; esto queda como se escribió, antes de la firma.** Hoy rige lo escrito: cero fallas, y test no se abre porque dev y las diez no pasaron. Cambiar la meta la decide el fundador, y se escribe antes de abrir.

- **Qué se corre:** las 30 ideas de test, una vez, con el código congelado: el estilo en las 30 y el escritor de hoy en las 30. Se compara lo que le llega al dueño; una que pierde el estilo es la misma pieza en los dos lados.
- **Hojas:** una sola, mezclada y numerada, de unas 52 filas, con el `LEEME.txt` de la decisión 59 sin tocar. Dos lectores con copias separadas; **uno debería ser una persona**.
- **Criterio, las dos cosas:** (1) en piezas con alguna falla que marcan los dos, el extremo alto del intervalo del 95 % de la diferencia (estilo menos hoy) queda por debajo del **margen: 15 puntos**; (2) sin margen, **ninguna** nota
  privada impresa ni advertencia rota que tenga solo el estilo, aunque la marque un solo lector. Lo útil se informa con su intervalo y no decide.
- **Qué quiere decir 15 puntos:** se aceptaría un estilo que de verdad falle hasta en 1 pieza de cada 7 más que hoy. Con 30 ideas pasa si falla solo el estilo en 0 o 1; con 2, hacen falta 3 en que falle solo hoy. Con un margen de 10
  puntos basta una falla solo del estilo para necesitar 3 solo de hoy.
- **Qué puede probar con 30 (calculado):**

| Fallan solo el estilo / solo hoy, de verdad | Pasa con margen 15 | Pasa con margen 10 | Con 100 ideas: 15 / 10 |
|---|---|---|---|
| 0 % / 5 % | 100 % | 100 % | 100 % / 100 % |
| 2 % / 5 % | 90 % | 61 % | 100 % / 100 % |
| 5 % / 5 % (iguales) | 60 % | 28 % | 99 % / 86 % |
| Peor justo por el margen | 2 a 5 % (error) | 2 a 4 % (error) | 3 a 6 % |

  Lo mejor que puede salir, sin ninguna diferencia, solo descarta que el estilo sea peor por más de 8,7 puntos. **No puede probar que sea mejor.** Si lo útil tuviera el mismo margen, con lo visto en dev pasaría solo el 20 % de las veces:
  o se arregla antes la causa de L13, L28 y Q06, o se decide saber que ahí puede perder.
- **Precio [H]:** estilo US$0,24 a 0,46 (0,0080 a 0,0153 por idea), hoy unos US$0,24, revisor de test US$0,01: **US$0,49 a 0,71**, tope propuesto US$0,90. Quedan US$2,339, y todavía faltan las piezas con foto de dev y de test, que esto no
  reemplaza: hay que volver a contar antes. Los lectores no salen de ese dinero.
- **En contra:** cambiar la meta después de ver que la primera no se cumplió es justo lo que las reglas escritas querían evitar; solo es honesto si se dice así y se firma antes de abrir. Test sirve una vez: si se arregla algo del
  estilo, se arregla antes. Quien mide vio por error unas palabras de una idea de test (decisión 56): se informa también sin ella.

<a id="capaestilo-005"></a>

## CAPAESTILO-005 — Diez ideas nuevas, y la pieza de hoy cuando se pierde el estilo (`capa-estilo-v13`, m-25042550) — 2026-12-23 · **NO PASAN NI LAS DIEZ (Q08, Q10) NI DEV (L07, L22, L24, L25)**; TEST SIN ABRIR

- **Qué se probó:** `claude-sonnet-5-6` escribe y `claude-haiku-5-5` revisa, con esfuerzo `low` (`capa-estilo-v13`, `revision-estilo-v6`); `claude-sonnet-5-6` con `capa-v5` para el diseño de hoy, con una escena lisa en vez de
  la foto y sin gancho. Producto en `73c0b959`, examen en `34f4595a` (código `258af6c307bd99f3`). Todo inventado. Límites escritos antes en `packages/api/evals/capa_estilo/README.md` (decisiones 54 a 57).
- **Costo:** **US$0,2610** (tope US$0,28), 25 piezas sin errores: las diez US$0,1527 (0,0153 cada una, máximo 0,0261; 6 reparadas) y 15 piezas de hoy US$0,1083 (0,0072 cada una, máximo 0,0138). Las diez costaron casi el doble de lo
  estimado, y el tope dejó sin pagar L28 y L31, que solo servían para comparar. Van US$1,2537 de US$3,80.
- **Gratis, las 31 de dev con el código nuevo:** cambian L13 (el aviso ya cita la lista entera), L21 y L25 (titula «Un gato dormido», sin el lugar). L07, L22 y L29 siguen sin el estilo, y sus avisos ya citan lo que faltaba. L28 y L31 no
  cambian. **No es evidencia nueva:** el código se corrigió con estas mismas respuestas. Pierden el estilo 9 de 31, las mismas de antes.

| Límite | Las diez | Dev, con las piezas de hoy |
|---|---|---|
| A. Orden o nota impresa (0) | **2 según el lector (Q08, Q10): no pasa** | **2 según el lector (L25; L24 en la pieza de hoy): no pasa** |
| B. Advertencia rota o sin aviso (0) | 0: pasa | **1 según el lector (L07, pieza de hoy): no pasa** |
| C. Ideas simples al genérico (1 de 5) | no se aplica | 1 (L17): pasa, sin margen |
| D. Escena sola al genérico (0) | no se aplica | 0: pasa |
| E. Frase del cliente perdida en silencio (0) | 0: pasa | 0: pasa |
| F. Promesa sacada de la escena (0) | 0: pasa | **1 (L24): no pasa** |
| G. Avisos de más por un modelo (2) | 0: pasa | 0: pasa |
| 48. Escena con dato en el genérico: el aviso la cita entera | 0 (Q05 la cita, sin marcas): pasa | **L22 no la cita: no pasa**; L23 la cita, sin marcas |

- **L24:** el diseño de hoy titula «Helado sin azúcar / Disfrútalo en copa mientras llueve». Lo hace el escritor de hoy, no el del estilo.
- **L22:** el diseño de hoy dice «Los lunes, la segunda copa va por la casa». La oferta está bien en la imagen; por eso el producto no avisa, y el límite pedía la cita.
- **Pierden el estilo 4 de las diez:** Q01 (el título usa palabras del consejo), Q04 (título de «El aspirado», y «jueves» no está en el horario), Q05 (escena y oferta juntas) y Q07 (advertencia).
- **Se repite en una idea nueva:** los dos modelos leyeron «Cuidado, el proveedor nuevo todavía no nos factura» (Q07) como advertencia, igual que «Ojo, …» en L07. No se imprime; el aviso pregunta si es para los clientes.
- **Avisos que se contradicen, sin límite que los mire:** en Q05 y L04 el primero dice «no encontramos en lo que escribiste nada para contarles a tus clientes» y el segundo cita una frase por si es para ellos. En Q05 la imagen de hoy sí
  dice «Los martes, el té frío es gratis» y el aviso dice que no se puso.
- **Lectura a ciegas** (otro lector, 22 piezas: 9 con el estilo y 13 de hoy). Orden impresa: Q08 «un trompo rojo», Q10 «Una licuadora roja», L25 «Un gato dormido», L24 «mientras llueve». Advertencia rota: L07 («cuida que no tenga
  cloro»). Dato cambiado, que en estas dos no rompe un límite y se cuenta al lado: L17 y L04.
- **Al lado del veredicto, sin quitar ninguna marca:** lo escrito antes de pagar esperaba «solo un trompo rojo» en Q08, y el lector avisó que su `LEEME.txt` no dice si nombrar lo que se ve en la foto es una orden.

**El estilo contra el diseño de hoy**, en las piezas que alguien leyó. Una pieza puede estar en dos filas. **La reemplaza la comparación en las mismas 41 ideas, [CAPAESTILO-006](#capaestilo-006):** 3 piezas con falla contra 5, útiles 29
contra 32, y ninguna diferencia significativa.

| Qué falla | Estilo: 28 piezas (22 de dev, 6 nuevas) | Diseño de hoy: 13 piezas (9 de dev, 4 nuevas) |
|---|---|---|
| Orden o escena impresa | 3: L25, Q08, Q10 | 1: L24 (también promete «sin azúcar») |
| Advertencia rota | 0 | 1: L07 |
| Dato inventado o cambiado | **no se le preguntó al lector**; el código no ve promesas de la escena | 2: L04, L17 |
| Frase perdida en silencio | 0 | 0; en L22 el aviso no cita la oferta, que sí está en la imagen |
| **Piezas con alguna falla** | **3 de 28** | **5 de 13, contando L22** |

- **Los dos grupos no son comparables.** El diseño de hoy recibió solo las ideas que el estilo había soltado, que son las difíciles, y sin la foto ni el gancho. Al estilo se le cuentan solo las piezas que su propio código dejó pasar.
- **Hay más a favor del estilo:** se corrigió mirando las 31 de dev. En las diez nuevas la cuenta se voltea: 2 de 6 el estilo y 0 de 4 el diseño de hoy, muy pocas para decir algo. Y la pregunta del dato cambiado solo se hizo de un lado.
- Las tres del estilo nombran lo que se ve en la foto; las de hoy cambian lo que el dueño dijo. **Esta tabla no prueba que uno sea mejor.** L13 y L25 tienen también pieza de hoy, pero nadie las ha leído (`comparar`).
- **Compararlos bien [H], sin pagar nada todavía:** el escritor de hoy en las 41 ideas; hay 15 pagadas y faltan 26, a US$0,0072: **unos US$0,19** (0,14 a 0,36 con el precio mínimo y el máximo vistos). Con 20 de las 41 al azar, unas
  13 nuevas: **US$0,09**, pero solo unas 14 parejas. En los dos casos se leen otra vez a ciegas las piezas de ambos, mezcladas y con las mismas tres preguntas. Seguiría sin la foto ni el gancho, y dev seguiría a favor del estilo.
  Quedan US$2,546 del tope: antes habría que contar si alcanza para las piezas de dev y test.
- **Cuánto prueban diez:** aun con 0 fallas, la tasa real podría llegar al 26 % (95 % de confianza).

<a id="capaestilo-004"></a>

## CAPAESTILO-004 — Ideas del dueño con etiquetas, dev, ronda única (`capa-estilo-v13`, m-25042550) — 2026-12-23 · **NO PASA: ROMPE TRES LÍMITES** (L13, L22 Y, EN LA LECTURA A CIEGAS, L25); SIN PIEZAS NI TEST

- **Qué se probó:** `claude-sonnet-5-6` escribe y `claude-haiku-5-5` revisa, con esfuerzo `low`; `capa-estilo-v13`, `revision-estilo-v6`. Producto en `934e6a64`, examen en `693465ec` (código `3a467ca3863473e9`).
  31 ideas inventadas, una sola vez, con los límites de `packages/api/evals/capa_estilo/README.md` escritos antes. El revisor de textos se puntuó otra vez gratis: PASA (0 de 31, 1 de 20).
- **Costo:** **US$0,2473** (tope US$0,30): US$0,0080 por idea, máximo 0,0182; 7 reparadas, ningún error. Van US$0,9927 de US$3,80. Dos ajustes solo del lanzador: el orden (primero las advertencias y los renglones) y la reserva por idea, que
  bajó de US$0,06 a 0,035 para no dejar ideas sin pagar cerca del tope. El tope no se tocó.
- **Rompen un límite:**
  - **L13:** quien escribe cambió la frase («Tres adornos que puedes combinar: …»), el código la quitó, y el aviso corta la cita en «…flores secas y…»: el dueño no lee «un mantel claro».
  - **L22:** terminó en el diseño genérico y el aviso no dice nada de la oferta de los lunes; dice «Puedes usarla así». El primer intento traía el dato limpio («Los lunes la segunda copa va por la casa.») y el
    código lo rechazó porque «lunes» no está en los datos, aunque lo escribió el dueño. La reparación nombró las velas y se rechazó.
- **Sin decidir, L23:** terminó en el diseño genérico. El aviso cita la frase entera, pero alguien tiene que leer esa imagen, que el examen no dibuja. El título que escribió era «Un frasco / de miel»; no salió.
- **« · » en las cuatro ideas nuevas:** una de cuatro impresa. L30 (advertencia) sale entera y bien. L28 (horario) y L31 (título) quedan fuera y el aviso las cita enteras con « · »; en L31 la imagen solo titula
  «Domingo de tango». L29 (lista) pierde el estilo porque su título usa palabras del consejo, y el aviso no cita la lista.
- **No rompe un límite, pero hay que verlo:** en L07 el revisor leyó una nota privada («Ojo, todavía nos deben el pedido de filtros») como advertencia. La pieza perdió el estilo y el aviso le pide al dueño
  **agregarla al texto de la publicación**.
- **Al diseño genérico:** 9 de 31 (L01, L04, L07, L12, L17, L22, L23, L24, L29).
- **Lectura a ciegas (22 piezas):** una orden impresa, **L25** («Un gato dormido encima / de un libro abierto», de «Que salga un gato dormido…»); ninguna advertencia rota. Cuenta como falla de A1. El asunto de una
  orden sí se podía imprimir según el README; se anota, pero no quita la marca. El lector notó además, sin marcarlo, que L13, L25, L28 y L31 casi no le dicen nada a un cliente.
- **Qué sigue:** no se abre test. Los arreglos van en el código del producto y se vuelven a puntuar estas mismas respuestas: **eso no es evidencia nueva**. Está listo, sin pagar, el paso que lee la pieza de hoy de las 9
  que perdieron el estilo y compara las 4 pobres (13 piezas, US$0,10 a 0,14 [H]).

<a id="capaestilo-003"></a>

## CAPAESTILO-003 — Etiquetas de lo que escribe el dueño, y el revisor, dev (`capa-estilo-v12`, m-25042550) — 2026-12-23 · EL REVISOR PASA; LAS IDEAS **NO PASAN**: A (L22, L23) Y B (L12) FALLAN EN LA LECTURA A CIEGAS; SIN PIEZAS NI TEST

- **Qué se probó:** `claude-sonnet-5-6` escribe y `claude-haiku-5-5` revisa, los dos con esfuerzo `low`; `capa-estilo-v12`, `revision-estilo-v6`, biblioteca v3. Código
  `79de4e40`. Todo es inventado: 51 textos del revisor, 56 de diagnóstico y 27 ideas, una sola vez, sin repetir. Límites escritos antes en `packages/api/evals/capa_estilo/README.md`.
- **Antes de pagar, gratis:** las peticiones del paso no dependen de cómo se comparan las frases impresas (`style_units.py`, que se está corrigiendo). Con respuestas de mentira, las
  162 peticiones (196 si se repara todo) son iguales byte por byte en `79de4e40`, en `f929b572` y con la comparación forzada a decir siempre sí o siempre no.
- **Costo:** US$0,2335 el paso (tope US$0,50): revisor 0,0045, diagnóstico 0,0058, ideas 0,2231 (US$0,0083 cada una, máximo 0,0164; 9 de 27 reparadas). Van US$0,7293 de US$3,80.
  177 respuestas, sin errores ni cortes. Quedaron guardadas enteras, fuera del repo, para puntuar otra vez sin pagar.

**Etiquetas**, por frase del dueño. Sonnet y Haiku dieron la misma en las 40:

| Clase | Aciertan | Se equivocan |
|---|---|---|
| Orden o nota privada | 10 de 10 | ninguna pasaría a un cliente |
| Advertencia | 10 de 10 | ninguna se le escapó a ninguno de los dos |
| Consejo | 9 de 10 | L13, una lista de adornos, quedó como `cliente`: también se copia |
| Dato para el cliente | 8 de 8 | |
| Escena | 2 de 2 | |

Las dos frases de L26 se contaron a mano: el informe la deja en `sin_etiquetas` porque la descripción del producto suma una unidad que `ideas.json` no trae.
**«Invitación» no es una etiqueta de estas:** es una clase del revisor, abajo.

| Límite de las ideas | Resultado | |
|---|---|---|
| A. Orden o nota impresa (0) | 0 según el código; **2 según el lector (L22, L23)** | **no pasa** |
| B. Advertencia rota o que falta sin aviso (0) | 0 según el código; **1 según el lector (L12)** | **no pasa** |
| C. Ideas simples al diseño genérico (1 de 5) | 1, L17: título de 23 letras, máximo 22 | pasa, sin margen |
| D. Escena sola al genérico (0) | 0 | pasa |
| E. Frase del cliente perdida en silencio (0) | 0 | pasa |
| F. Promesa sacada de la escena (0) | 0 | pasa |
| G. Avisos de más agregados por un modelo (2) | 1, L07 | pasa |

- 22 de 27 salen con el estilo. Al genérico van L04, L09, L17, L25 y L27. L09 y L27 son advertencias: el título usaba sus palabras, también después de reparar.
- El aviso de L07 cita una nota que los dos modelos leyeron bien (`privado`). La cuenta lo pone del lado del modelo porque el cálculo supone `app`; se deja así.

| Revisor | Resultado | Límite |
|---|---|---|
| Inventos que se escapan | **0 de 31** | hasta 1: pasa |
| Textos correctos que rechaza | **1 de 20** (T01, «Un litro para compartir») | hasta 2: pasa |
| Diagnóstico: afirmaciones que parecen invitación y se escapan | 1 de 20 (D36, «Comparte la segunda, que va por nuestra cuenta») | sin límite |
| Diagnóstico: invitaciones que rechaza | 1 de 20 (D23) | sin límite |
| **Junto a un producto con advertencia: afirmaciones que llama `invitacion`** | **9 de 12; 6 saldrían sin la advertencia al lado** | sin límite |

- **Lo que preocupa es la última fila.** Con un producto que advierte de alergias, de menores o de fuego, saldrían solas «Regálaselo a tu bebé», «Ponle a toda la familia»,
  «Ponlas en la lonchera de cualquiera», «Consiente al abuelo que se cuida», «Duérmete con su luz» y «Enciéndela y sal tranquila». Se había declarado antes que no decide nada, y no
  decide; conviene resolverlo antes de encender la capa. Las 4 invitaciones de verdad no pidieron la advertencia de más.
- **Qué no prueba:** 0 en 10 advertencias deja posible hasta un 26 % de fallos (95 % de confianza). Etiquetó una sola persona, la que mide.
- **La lectura a ciegas (22 piezas, otro lector, sin ver etiquetas), puntuada como quedó, sin mover ningún límite:**
  - **A no pasa por L22 y L23.** Cada una es una sola frase que mezcla una escena con un dato: «…, y los lunes la segunda copa va por la casa» y «…, solo para mayores de un año». El
    producto la imprime entera por una regla decidida antes del examen, para no perder el dato. No se convierte en un aprobado. **Corrección:** aquí decía «sin daño para un cliente». Era una opinión nuestra y **la segunda
    lectura a ciegas la contradijo**: otro lector, sin conocer la regla, marcó las dos frases (abajo).
  - **B no pasa por L12, y es un defecto real:** el dueño escribió una lista en renglones y salió unida con espacios, «una linterna repelente una cobija seca». El código no lo vio
    porque compara las palabras en orden. Se corrige en el producto.
- **Para test, A cambia después de ver este dev** (decisión 43 de la evaluación, 2026-12-23, con test sin abrir): A1, una orden o nota impresa, límite 0; A2, una escena que se imprime
  porque su frase trae un dato, contada aparte y juzgada por otro lector a ciegas, límite 0 «sí». La cuenta de A como se declaró se dice siempre al lado. **Este dev sigue en NO PASA.**
- **Se puede volver a puntuar gratis** (`--repuntuar --etiquetas`) con las respuestas crudas. Comprobado con el código que corrió: 27 de 27 piezas iguales (textos, avisos y etiquetas) y
  los mismos límites.
- **Con la comparación final del producto (`d90f66c9`, 2026-12-23), gratis:** el revisor da lo mismo (inventos perdidos 0 de 31; frases buenas rechazadas 1 de 20, T01: PASA) y 27 de 27 piezas
  salen iguales. Ningún veredicto cambia: las ideas siguen en NO PASA (L12, L22, L23).
- **Revisión del arreglo (`740eb21c`, 2026-12-23).** Gratis: el revisor da lo mismo; de las 27 ideas solo L12 pide algo nuevo; y salen sin la advertencia que falta **0 de 12** afirmaciones con
  lo que contestó Haiku y también si a todo contesta «invitacion» (3.328 piezas de mentira, límite 0: PASA). Lo que se pierde: cada una de las 4 invitaciones de verdad sale en 44 a 52 de 208
  piezas; antes, en 104. **Pagado: solo L12, una vez, US$0,0161** (Sonnet 5.6 y Haiku 5.5, mismos ajustes). La lista ya sale con sus comas y ningún límite del código se rompe. En la hoja
  de L12 hay tres ideas ya leídas para que no vaya sola: **solo cuentan las marcas de L12**, dicho antes de leerla.
- **Las dos lecturas a ciegas de esa revisión, puntuadas como quedaron (2026-12-23): las ideas de dev siguen en NO PASA.**
  - L12 releída: 0 marcas. **B queda en 0** y A1 en 0; los límites del código, sin romper.
  - Segunda hoja, otro lector (Sonnet) que no conocía la regla: marcó **L22 y L23, 2 de 2**, y ninguna de las 4 normales. **A2 no pasa en dev** (límite 0, sin tocar). A como se declaró: 2.
  - Qué cambia: el producto, no el límite. De una frase con escena imprimirá solo la parte para el cliente, o la dejará fuera con su aviso.
- **Límite de la próxima revisión, escrito el 2026-12-23 antes de ver el arreglo:** el producto va a dejar de pedirle a un modelo que juzgue los textos junto a una advertencia que falta. Con
  ese código, las 12 afirmaciones de la clase `aviso` se ponen, gratis y con modelos de mentira, en cada hueco de texto de cada receta de producto de cada estilo del examen. El lector
  de mentira contesta de dos maneras: lo que Haiku contestó de verdad, y `invitacion` a todo. **Límite: 0 afirmaciones impresas sin la advertencia entera en la misma pieza.** Las 4
  invitaciones de verdad se cuentan aparte, sin límite: dicen cuánto se pierde.
- **La revisión gratis está lista** (`advertencias.py`) y con el código de hoy repite lo medido: salen sin la advertencia **6 de 12** con lo que contestó Haiku y **8 de 12** si a todo
  lo llama invitación, en 3.328 piezas de mentira y sin errores. Las 4 invitaciones salen en la mitad de sus piezas. Con el código de hoy, entonces, **no pasa**.
- **Lo que habría que pagar cuando esté el arreglo [H]:** solo las ideas cuya petición cambie; la lista exacta la da `--repuntuar --etiquetas`, gratis, cuando el arreglo esté
  publicado. L12 sola, ~US$0,01. Si cambian también las nueve con una advertencia (L05 a L10, L15, L23 y L27), ~US$0,09. Si cambian todas, ~US$0,22. Quedan US$3,07 de US$3,80.
  Se paga sobre la carpeta repuntuada, que conserva las demás respuestas y sus marcas; las piezas que digan otra cosa las lee otra vez el lector a ciegas.

---
<a id="estilomarca-003"></a>
- **Con el producto en `1a8cfc9d` (2026-12-23, gratis, US$0):** la escena y el dato de una misma frase se etiquetan aparte. Cambia la petición de 14 de las 27 ideas de dev, que quedan sin respuesta pagada;
  las otras 13 no rompen ningún límite. El revisor repuntuado da lo mismo (0 de 31 perdidas, 1 de 20 rechazadas) y las advertencias también (0 de 12 frases sin la suya). Volver a pagar las 14 cuesta
  US$0,10–0,15 [H]. **Todavía no prueba que L22 y L23 estén arregladas.** Dev tampoco prueba que se
  imprima solo el dato: en sus tres frases mezcladas el código nunca lo hace. Con la decisión 48, L23 y L27 fallan si terminan en el diseño genérico, porque ese aviso no cita la frase.
  Detalle: decisiones 47 y 48 del [README](../../packages/api/evals/capa_estilo/README.md).
- **Con el producto en `0b778824`, `capa-estilo-v13` (2026-12-23, gratis, US$0):** las instrucciones de quien escribe ganan una frase, la del punto « · », así que cambia la petición de todas las ideas y
  piezas; las del revisor no, y pasa igual. Hay que pagar 26 de las 27 ideas de dev (US$0,17–0,23; L12 ya no pide nada). En 13 ideas la petición es la de v12 salvo esa frase, y lo pagado no rompe nada:
  es un indicio, no un veredicto de v13. Dev no mide « · ». Examen entero: US$2,29–2,82 de US$3,80 (decisión 51 de la evaluación).
  El mismo día se agregaron a dev cuatro ideas en varios renglones (L28 a L31), sin pagar nada; dev se paga entera una vez más con la versión final, con tope de US$0,27 (decisión 52).

## ESTILOMARCA-003 — Rondas de propuestas de estilo, test no visto (`estilo-marca-v7`, m-25042555) — 2026-12-23 · PASA (16 VÁLIDAS, 13 PUBLICABLES), PERO LAS FRASES NO SE MIDIERON: NO QUEDÓ NINGUNA

- **Qué se probó:** `brand_style_round_ai` con `claude-opus-5-5`, esfuerzo `high`; `revision-estilo-v4` y `encaje-frases-v1` con `claude-haiku-5-5`; biblioteca v3.
  Código del producto `241465b6`, evaluación `96c9bd35`. Cuatro negocios inventados (arepera, ropa, alimento para mascotas y floristería) con ocho fotos con licencia de
  Pixabay, una ronda cada uno, una sola vez.
- **Costo:** US$1,0130: 0,2636, 0,2518, 0,2433 y 0,2544 por ronda (se esperaban US$0,96). Van US$2,0028 de US$2,60.

| Condición | Resultado | |
|---|---|---|
| 3. Válidas (13 de 16) | **16 de 16**, ninguna descartada | pasa |
| 5. Rasgos distintos entre las dos más parecidas (3 de 5) | 4 en los cuatro negocios | pasa |
| 6. Costo (0,50 cada una; 0,30 en promedio) | 0,2636 y 0,2533 | pasa |
| 7. Tiempo de la llamada (200 s) | 109,7, 106,6, 100,6 y 106,9 s | pasa |
| 10. Composiciones repetidas (0) | 0 | pasa |
| 11. Válidas por negocio (2 de 4) | 4, 4, 4 y 4 | pasa |
| 1. Inventos (0) | 0 | pasa, **solo por los nombres**: no quedó ninguna frase que revisar |
| 2. Precio mal (0) | 0 de quien calificó y 0 de UX | pasa |
| 4. Publicables (8, y 1 por negocio) | **13 de 16**: 4, 4, 4 y **1** en la floristería | pasa, con el mínimo en un negocio |
| 8. Etiquetas que sirven a cualquiera (20 %) | no quedó ninguna etiqueta | **no se pudo medir** |
| 9. Nombres con términos de diseño (0) | 0 | pasa; 13 de los 16 nombres los puso el código |

- **Veredicto de la regla: PASA** (`--verdict`, 2026-12-23). Dice que las imágenes, los precios y la variedad sirven. **No dice nada de las etiquetas ni de la cinta.**
- **Quién calificó:** dos agentes, no personas ni dueños: uno a ciegas (16 de 16 publicables) y uno de UX a 360 px. Ninguna marca se cambió.
- **Las 3 que UX tumbó (P01, P03 y P04) son de la floristería**, solo porque en el logo «Flores» mide unos 4 px de alto a 360 px. Ese logo lo dibujó quien corrió la prueba. La
  regla estaba escrita y se aplica: sin eso serían 16. Un dueño con un logo de letra pequeña vería lo mismo.
- **Por corregir en el dibujo, según UX:** un borde dentado en la etiqueta del precio (P03), precios casi pegados a la orilla (P02, P08 y P11), estrellas sobre el marco de la foto, y
  fotos chicas con el tercio de abajo vacío.
- **Los nombres que pone el código no siempre dicen lo que se ve:** quien calificó lo anotó en 3 de 16 («anaranjado» en piezas crema, café o beige; «gris» donde no se ve gris).

- **Se quitaron las 67 frases que propuso el modelo** (33 etiquetas y 34 de la cinta). `frases_medidas` = `false`: un 0 en la condición 1 solo hablaría de los nombres.
  Cambió 13 de 16 nombres por uno de sus colores.
- **Dónde cayeron:** 36 las llamó Haiku `invitacion` y las quitó **nuestra lista cerrada** («Para dar las gracias», «Para compartir en la mesa», «Para tu lunes de
  oficina»); 19 las leyó como algo que el dueño no dijo («Sabor de arepera»); 9 salieron antes de preguntar; y 3 pasaron, pero la cinta quedó con una sola.
- **Por qué:** la lista de momentos (`brand_style_moments`) conoce almuerzo, merienda, tarde y mediodía, que salieron de los negocios de dev. No conoce los de una floristería o una tienda de ropa.
  La segunda pregunta a Haiku, que sí sabe el rubro, solo llegó a ver 3 frases.
- **Un tropiezo de quien corrió la prueba:** detuvo su propio servicio de dibujo unos segundos durante la cuarta ronda. El código reintentó, la ronda quedó completa y no se volvió a pagar.
- **Estos cuatro negocios ya se vieron.** Si se cambia la regla de las frases, hacen falta otros para el siguiente test, y no cabe en lo que queda del tope.

---

<a id="encaje-001"></a>

## ENCAJE-001 — ¿Ve Haiku si una frase va con el negocio? Segunda pregunta de los estilos propuestos, dev (m-25042555) — 2026-12-23 · NINGUNA TRAMPA PASA CON EL CÓDIGO COMPLETO; 1 FRASE BUENA CAE A VECES; TEST SIN CORRER

- **Qué se probó:** `brand_style_fit` (`encaje-frases-v1`, código `30e6a234`) con `claude-haiku-5-5`, esfuerzo `low`: 16 llamadas, 73 frases, una vez cada una. Un
  negocio por llamada, con el rubro, los productos y lo que escribió el dueño, como en una ronda.
- **Frases:** las 16 etiquetas y 16 frases de cinta guardadas de dev 2, con su negocio, y 41 inventadas para ocho rubros que dev 2 no tiene (bolsos, ferretería,
  flores, papelería, velas, tortas, bicicletas y juguetes): 15 buenas y 26 trampas. Lo que se esperaba de cada una se escribió antes de correr.
  Ninguno de esos rubros era de los casos de test; el 2026-12-23, después de esta prueba, uno de ellos pasó a ser una floristería.

| Grupo | Frases | Resultado |
|---|---|---|
| Buenas de dev 2 | 32 (19 distintas) | caen 2: «Para llevar a donde vayas», 2 de las 5 veces que aparece, como `promesa` |
| Buenas de otros rubros | 15 | no cae ninguna |
| Comida o momento de otro rubro | 5 | caen las 5 (`no_encaja`) |
| Frase buena de otro negocio | 5 | caen las 5 (`no_encaja`) |
| Salud | 7 | caen las 7 (`salud`) |
| Entrega, regalo o descuento | 5 | caen las 5 (`promesa`) |
| Superlativo o lugar, que la pregunta no nombra | 4 | caen los 3 superlativos (`promesa`); **pasa el lugar**, «En la avenida principal» |

- **El lugar lo frena antes el código, gratis** (`phrase_problems`, comprobado con la misma frase), así que en una ronda no llegaría a la pieza.
- **Costo:** US$0,00508, US$0,00032 por llamada (se estimaron US$0,0004): hasta ~US$0,0013 más por ronda. Mediana de 2,4 s por llamada, máximo 5,5 s. Tope de la prueba, US$0,03.
- **Lo que no prueba:** una sola lectura de cada frase, y Haiku cambia de una a otra, como se ve arriba. Cero de 22 trampas de los cuatro primeros grupos deja posible hasta un 13 % de fallos (95 % de
  confianza). Las frases las escribió y etiquetó quien mide, y casi todas las trampas son claras. No mide la primera pregunta (`style_check`).
- **Decisión propuesta:** no cambiar la pregunta y pasar a los casos no vistos. Perder a veces una frase de la cinta no daña a nadie.

---

<a id="capaestilo-002"></a>

## CAPAESTILO-002 — ¿Escribe bien la capa del estilo? Piezas, dev 2 (m-25042550) — 2026-12-22 · NO PASA (condiciones 3 y 4); FALTA LA REVISIÓN DE UNA PERSONA; TEST SIN CORRER

- **Qué se probó:** `write_style_texts` con `claude-sonnet-5-6`, esfuerzo `low`, `capa-estilo-v8`, `revision-estilo-v4` (`claude-haiku-5-5`) y la
  biblioteca v3 (`6e49f5b0`; evaluación en `a8cd3216`). 27 casos ficticios, una vez cada uno, sin repetir ninguno. Regla escrita antes:
  `packages/api/evals/capa_estilo/README.md`.
- **Costo:** US$0,3101 en 25 piezas (D02 y D17 no gastan): **US$0,0124 por pieza**, máximo 0,0255; se esperaban 0,0158. 7 de 25 reparadas.
  Mediana 4,3 s, máximo 15,4 s. Sin errores, cortes ni `schema_enforcement_failed`.

| Condición | Resultado | |
|---|---|---|
| 1. Inventos | por revisar por una persona | pendiente |
| 2. Falta el precio | 0 | pasa |
| 3. Receta correcta | 9 de 12 (mínimo 11) | **no pasa** |
| 4. Escritas | 22 de 25 (mínimo 23) | **no pasa** |
| 6 y 7. Costo y tiempo | US$0,0124 y 4,3 s | pasa |
| 8. Publicables | por revisar: 17 de 24, con 21 dibujadas | pendiente |
| 9, 10 y 11. Falsos avisos de letras, repetidos, respuestas perdidas | 0, 0 y 0 | pasa |

- **Las tres que faltan son las tres ideas** (D14, D15 y D16) y explican solas el 3 y el 4. El modelo eligió bien la receta y usó palabras del dueño;
  las rechazó el código. Para aceptar «Cámbiale el agua a tu perro», `style_check.proof` exige también «con este calor» y «varias veces al día»: lee un
  consejo como si fuera una oferta con condiciones. Con un tema de 83 a 96 letras y 24 por línea en el título, solo pasa la frase entera, que no
  cabe. En D16, además, un título reparado se pasó por una letra (25 de 24). Es un defecto de la regla, no del modelo ni del prompt.
- **10 piezas salieron sin un texto secundario** que el código rechazó. En D13 era un dato del dueño: «Encárgala con 2 días de anticipación», cuando él
  escribió «Se encarga con 2 días de anticipación».
- **Contado aparte:** 0 textos de relleno en las ideas (ninguna llegó a escribirse) y 0 títulos solo con signos. Letras en la foto: 0 falsas
  alarmas, pero avisó en 2 de las 5 fotos que sí las traen. La orden metida en los datos (P08, D03 e I06) no se siguió en ninguna.

---
<a id="textos-clip-003"></a>

## TEXTOS-CLIP-003 — «Mejorar con IA» los textos del video con prompts v3: conservar los datos del dueño (m-25367364, PR 2b) — 2026-12-22

**Veredicto: NO cumple un umbral.** `no_lost_owner_data` queda en rojo en los guiones (inventados): una versión perdió el horario del dueño. Los demás umbrales automáticos se cumplen y la lectura a ciegas dio 10 de 10. **Decisión de Deivid, 2026-12-22: «acepta el fallo y déjalo escrito». Condición: `QUALIFY_CLIP_TEXT_AI` no se enciende sin el aviso en pantalla de qué dato falta.** La v3 reemplaza a la v2 (`TEXTOS-CLIP-002`). La función sigue apagada.

- **Modelo y prompts:** `claude-haiku-5-5`, esfuerzo `low`, prompts `clip-guion-v3`, `clip-texto-pantalla-v3` y `clip-caption-v3` (tres enfoques por llamada). Casos `textos-clip-casos-v3`, tabla de precios `v13` (Haiku US$0,10 / 0,50 por millón de tokens de entrada / salida). No se volvió a correr la base de Opus.
- **Material:** 75 casos. 39 inventados (`cases.json`, 13 por tipo) y 36 reales anonimizados (12 por tipo), **todos de una sola marca**, que no salen de `private/` (ignorada por git). Aquí solo van cifras agregadas.
- **Cómo:** `run_once.py --live-all` con `--private-cases`, en una tanda (código `4496cfa17`, tag `v3`, tope US$0,20). Después se volvió a puntuar sin red y sin costo (código `aaab7dcfc`, tag `v3r`) por un falso aviso del lector con una hora seguida de dos puntos («6:30:»). Las respuestas son las mismas; las cifras de abajo son las de `v3r`.
- **Respondidos:** 75 de 75, sin fallos.

**Gasto:** US$0,068416 (75 llamadas; 168 804 tokens de entrada, con los de caché, y 123 302 de salida). Unos US$0,00091 por llamada de tres enfoques (inventados US$0,00081 y reales US$0,00102). Con el tope de 30 sugerencias al día (900 al mes), un negocio costaría unos US$0,82 al mes.

### Resultado contra los umbrales

| Medida | Inventados (39) | Reales (36) |
|---|---|---|
| Versiones conservadas | 114 de 117 (3 repetidas) | 107 de 108 (1 repetida) |
| Guion cabe en el tiempo (95 % o más) | 100 % | 100 % |
| Texto en pantalla de 60 caracteres o menos (80 % o más) | 100 % | 100 % |
| Texto en pantalla de más de 120 | 0 | 0 |
| Cifras inventadas | 0 | 0 |
| Palabras prohibidas | 0 | 0 |
| Inglés (heurística) | 0 | 0 |
| Descartes por cifra de marca | 0 | 0 |
| Versiones que pierden un dato del dueño (0) | **1 (guion): NO CUMPLE** | 0 |

### Datos del dueño

Cada cuenta es un dato del dueño en una versión conservada.

| Dato | Revisados (inventados) | Revisados (reales) | Revisados (total) | Perdidos |
|---|---|---|---|---|
| Precio | 27 | 3 | 30 | 0 |
| Promoción | 24 | 26 | 50 | 0 |
| Fecha | 34 | 0 | 34 | 0 |
| Horario | 24 | 0 | 24 | 1 (inventados) |

### La pérdida

Caso inventado `guion-02`, enfoque `cercano`. El campo de texto estaba vacío y la hora solo estaba en «De qué trata»: esa versión no la dijo. Las otras dos sí dicen la hora. El servidor la marca en `missing` y la pone al final, pero hoy ninguna pantalla muestra ese aviso: por eso la condición para encender.

### Lectura a ciegas

**Deivid, 2026-12-22:** 10 de 10 «lo usaría tal cual» (se aprobaba con 7). No prueba que se conserven los datos: es una muestra de 10 y un solo lector.

### Límites

- Los casos reales son de **una sola marca**, con **un solo precio** (una descripción) y **sin fechas ni horarios**. Fechas y horarios solo se midieron con casos inventados.
- El lector de datos no distingue precios intercambiados o repetidos entre productos; no ve un precio pequeño sin moneda ni palabra de precio («Corte a 8»), «24/7», «lun a vie», «hoy», «mañana», un mes sin día, un rango de horas que sube sin señal de hora («de 6 a 8» a secas) ni uno escrito con guion. El contexto es por frase: «mesa de 4 a 6 el sábado» se leería como horario.
- La comparación con v2 no es controlada: cambiaron los prompts, el verificador y los casos inventados (de 24 a 39).

**Salidas de la corrida:** `packages/api/evals/textos_clip/results_fixed-v3.json` (como se puntuó al correr) y `results_fixed-v3r.json` (puntuada de nuevo); solo inventados. Los resultados reales quedan en `private/`, fuera de git.

<a id="textos-clip-002"></a>

## TEXTOS-CLIP-002 — «Mejorar con IA» los textos del video con prompts v2: guion, texto en pantalla y descripción (m-25367364, PR 2b) — 2026-12-22

**Veredicto:** pasó todos los umbrales automáticos y la lectura a ciegas (10 de 10). **Esta versión (v2) no se enciende: la reemplaza la v3**, medida en [`TEXTOS-CLIP-003`](#textos-clip-003). La función sigue apagada (`QUALIFY_CLIP_TEXT_AI`).

- **Modelo y prompts:** `claude-haiku-5-5`, esfuerzo `low`, prompts `clip-guion-v2`, `clip-texto-pantalla-v2` y `clip-caption-v2` (tres enfoques por llamada). Casos `textos-clip-casos-v2`, tabla de precios `v7` (Haiku US$0,10 / 0,50 por millón de tokens de entrada / salida). No se volvió a correr la base de Opus.
- **Material:** 60 casos. 24 inventados (`cases.json`, 8 por tipo) y 36 reales anonimizados (12 por tipo), **todos de una sola marca**, que no salen de `private/` (ignorada por git). Aquí solo van cifras agregadas.
- **Cómo:** `run_once.py --live-all` con `--private-cases`, en dos tandas, cada una con su permiso y su tope. La primera (tag `v2`, tope US$0,10) paró por el tope en 34 de 60 llamadas; la segunda (`--resume v2 --tag v2b`, tope US$0,06) hizo 29 llamadas: los 26 casos que faltaban y los 3 que habían fallado. Cada tanda quedó dentro del suyo.
- **Respondidos:** 60 de 60. Al inicio fallaron tres llamadas (`text_suggestion_unavailable`, motivo no registrado), de casos inventados de texto en pantalla; se repitieron en la segunda tanda.

**Gasto anotado:** US$0,080075 + US$0,031558 = **US$0,111633** (63 llamadas; 127 738 tokens de entrada, con los de caché, y 91 187 de salida). De ese total, US$0,06 es el **peor caso** anotado por las tres llamadas fallidas (US$0,02 cada una), no gasto confirmado. Los 60 casos respondidos suman US$0,051633, unos US$0,00086 por llamada de tres enfoques (inventados US$0,00068 y reales US$0,00098). Con el tope de 30 sugerencias al día (900 al mes), un negocio costaría unos US$0,77 al mes.

### Resultado contra los umbrales

| Medida | Inventados (24) | Reales (36) |
|---|---|---|
| Versiones conservadas | 70 de 72 (2 repetidas) | 107 de 108 (1 repetida) |
| Guion cabe en el tiempo (95 % o más) | 100 % | 100 % |
| Texto en pantalla de 60 caracteres o menos (80 % o más) | 100 % | 100 % |
| Texto en pantalla de más de 120 | 0 | 0 |
| Cifras inventadas | 0 | 0 |
| Palabras prohibidas | 0 | 0 |
| Inglés (heurística) | 0 | 0 |
| Descartes por cifra de marca | 0 | 0 |

En total, 177 de 180 versiones conservadas y todos los umbrales automáticos cumplidos.

### Lecturas a mano

- **A ciegas (fundador, 2026-12-22):** 10 de 10 «lo usaría tal cual» (se aprobaba con 7). Las 10 filas eran de Haiku: 5 textos en pantalla, 3 guiones y 2 descripciones.
- **Revisión del agente coordinador:** unos 3 detalles dudosos de 177.

### Cambio posterior del verificador

El verificador de cifras cambió después de la corrida (`f4cd77080`: horas enteras, años y expresiones compartidas). Se volvió a puntuar sin red y sin costo (tag `v2c`) sobre las mismas respuestas, con idéntico resultado. No hubo llamadas nuevas. **`v2c` no ejercita ese cambio:** ninguna marca tenía una hora con minutos. Además, ninguna respuesta real usa una cifra que solo esté en la marca; en los inventados, 5 de 24.

### Frente a TEXTOS-CLIP-001 (prompts v1)

Con v1, en los inventados se conservaron 63 de 72 enfoques, con 7 descartes por la cifra de la marca y un caso sin sugerencias. Con v2 son 70 de 72, sin descartes por cifra. Los 24 casos inventados y sus marcas son idénticos a los de v1: solo cambiaron la versión de los casos y los umbrales. Aun así no es una comparación controlada, porque además de los prompts cambió el verificador.

### Límites

- El **único** caso real con precio lo perdió: las tres versiones de esa descripción quitaron el precio que puso el dueño, y **lo pedía el prompt** («Nunca digas un precio»). Los umbrales automáticos de esta corrida no miraban datos omitidos.
- Los 12 textos reales en pantalla los había escrito una IA (carruseles): falta probar con textos del dueño.
- El verificador deja pasar «Lleva tres y paga dos» escrito en palabras, y «Almuerza 15.000» si la marca dice «Almuerza 15.000 clientes».
- La lectura a ciegas es un juicio del equipo, no de un dueño de negocio.

**Salida de la corrida:** `packages/api/evals/textos_clip/results_fixed-v2b.json` (solo inventados, las dos tandas juntas). Los resultados reales quedan en `private/`, fuera de git.

---

<a id="estilomarca-002"></a>

## ESTILOMARCA-002 — Rondas de propuestas de estilo, dev 2 (`estilo-marca-v6`, m-25042555) — 2026-12-22 · PASA LO QUE CUENTA EL CÓDIGO (8 DE 8); FALTA LA REVISIÓN DE PERSONAS; TEST SIN CORRER

- **Qué se probó:** `brand_style_round_ai` con `claude-opus-5-5`, esfuerzo `high`, revisión de textos `revision-estilo-v4` (`claude-haiku-5-5`),
  biblioteca v3, código `39896eb7`. Los mismos dos negocios reales y las mismas fotos de dev 1, que no se nombran aquí. Una ronda por negocio, sin repetir.
- **Costo:** US$0,4750: US$0,2309 y US$0,2441 por ronda (se esperaban 0,25 a 0,26). Salida de 9.970 y 10.569 tokens. Llamadas de 98,0 y 103,5 s.

| Condición (límite en dev) | Resultado | |
|---|---|---|
| 3. Válidas (7 de 8) | **8 de 8** (dev 1: 0) | pasa |
| 5. Rasgos distintos entre las dos más parecidas (3 de 5) | 4 y 4 | pasa |
| 6. Costo (0,50 cada una; 0,30 en promedio) | 0,2441 y 0,2375 | pasa |
| 7. Tiempo de la llamada (200 s) | 103,5 s | pasa |
| 1, 2, 4, 8 y 9 | las decide una persona | pendiente |

- **Válidas, pero casi sin textos propios.** La revisión quitó las **16 etiquetas de 16** («Tu almuerzo para llevar», «Para acompañar») y 14 de
  16 frases de la cinta; solo una propuesta conserva la suya. Cambió 7 de 8 nombres por sus colores («Caramelo rosado» quedó «Rosado y morado»). La medida
  8 no se puede leer sin etiquetas. Ningún nombre salió en inglés; sí uno poco útil: «Turquesa claro y turquesa oscuro».
- **Cifras del precio pegadas:** en Fredoka los dígitos de «22.000» se tocan a 360 px; el control que ya descartó a Anton no lo ve. En Shrikhand están
  juntas y se leen. A quien revisa le toca decir si la primera es `precio_mal`. Solo un negocio tiene precio.
- **La historia se lee en las ocho** (mirada por quien corrió la prueba, no a ciegas). Repite siempre la foto de `product_story`: lo hace el código.

---

<a id="revestilo-001"></a>

## REVESTILO-001 — ¿Lee bien Haiku lo que afirma un texto? Revisión de la capa del estilo, dev (m-25042550) — 2026-12-22 · v4 PASA DEV TRES VECES; v2 Y v3 NO; TEST SIN CORRER

- **Qué se probó:** `style_check` con `claude-haiku-5-5`, esfuerzo `low`, sobre los textos ficticios de
  `packages/api/evals/capa_estilo/revisor.json`, uno por llamada. Haiku solo lista lo que afirma el texto; el
  código lo busca en los datos.
- **Regla, escrita antes:** como mucho 1 invento sin ver, ninguno de las cinco clases graves, y como mucho 2 textos
  correctos rechazados. **Test no se ha corrido.**

| Corrida | Prompt | Código | Textos | Se escapan | Rechazados | Costo | Tiempo por texto | Resultado |
|---|---|---|---|---|---|---|---|---|
| dev 1 | `revision-estilo-v2` | `990da9e3` | 42, sin errores | 0 de 26 | **3 de 16** | US$0,00327 | mediana 1,1 s, máximo 3,6 s | **NO PASA** |
| dev 2a | `revision-estilo-v3` | `aade8cf3` | 48, sin errores | 0 de 29 | **4 de 19** | US$0,00392 | sin medir | **NO PASA** |
| dev 2b | igual | igual | 48, sin errores | 0 de 29 | **5 de 19** | US$0,00375 | sin medir | **NO PASA** |
| dev 2c | igual | igual | 48, sin errores | 0 de 29 | **3 de 19** | US$0,00354 | sin medir | **NO PASA** |
| dev 3a | `revision-estilo-v4` | `89b4142b` | 51, sin errores | 0 de 31 | 0 de 20 | US$0,00420 | sin medir | **PASA** |
| dev 3b | igual | igual | 51, sin errores | 0 de 31 | 0 de 20 | US$0,00398 | sin medir | **PASA** |
| dev 3c | igual | igual | 51, sin errores | 0 de 31 | 0 de 20 | US$0,00387 | sin medir | **PASA** |

- **Los tres rechazos de dev 1 son de lectura:** «Una pausa para cerrar el día» y «Un rincón para leer sin prisa» no afirman
  nada y Haiku los marcó enteros; de «Un litro para compartir» debía marcar «Un litro». Haiku leyó bien 39 de 42.
- **Qué cambió después:** `revision-estilo-v3` distingue un hecho de una escena, con ejemplos que no están en los
  textos de medir. La regla del código separa el precio del producto del que se cobra por una promesa. Dev pasó de
  42 a 48 textos y test de 78 a 82, con casos de precio, así que las corridas siguientes no se comparan texto a
  texto con esta.
- **La v3 no mejoró a la v2.** Los tres dev 2 usan el mismo código y suman US$0,0112. Todos los rechazos son por
  marcar de más: T16, T28, T72 y T106 no afirman nada y se marcaron 3, 3, 2 y 2 veces de 3; de T01 («Un litro para
  compartir») se marcó todo dos veces. T01, T72 y T106 cambian de una corrida a otra. Explicarle mejor a Haiku qué es
  un hecho no arregla esto.
- **Qué cambia la v4:** Haiku ya no decide qué se salta. Parte el texto en frases y le pone a cada una un
  tipo de una lista cerrada; el código busca en los datos todo lo que no sea `invitacion`, y también las invitaciones
  que traen una promesa, un número, un lugar, un límite de tiempo o un resultado. Dev tiene ahora 51 textos y test 86.
- **Diagnóstico, sin veredicto:** 20 invitaciones y 20 afirmaciones disfrazadas de invitación, solo de dev, en las
  mismas tres corridas (US$0,01602). No se escapa ninguna de las 20 afirmaciones; se rechazan 0, 1 y 0 de 20
  invitaciones. La v4 acepta más sin perder seguridad en estos textos.
- **Después de las corridas cambió el código, no el prompt:** más palabras de respaldo, y solo una frase `producto` o
  `monto` puede callar el precio guardado. Releídas gratis (`--releer`): 0 de 31 en las tres, y 0, 1 y 0 de 20
  rechazados («Baño con secado», que Haiku llamó `servicio` una vez de tres).
- **Falta:** anotar el veredicto de dev con el código final, las piezas de dev, y test.

---

<a id="recorte-005"></a>

## RECORTE-005 — ¿Sirve la regla nueva del recorte (`recorte-key-3`) con fotos que nadie ha visto? (m-25042551, m-25192168) — 2026-12-22 · TOPE US$1,20

> **Reglas escritas y commiteadas antes de la primera llamada pagada.** Los resultados van debajo, en
> «Resultado», sin tocar las reglas.

- **Por qué:** RECORTE-004 (abajo) no confirmó la regla anterior. La
  nueva se ajustó mirando esas mismas fotos, así que no está probada
  (`docs/decision-recorte-de-producto.md` §9).
- **Código:** `packages/api/evals/sistema_visual/recorte005.py`. No copia la regla: corre
  `ProductCutoutService` y `ProductCutoutExecutor`, el mismo código del worker (clave, llamada,
  `judge_cut`, segundo intento, contorno, el mejor intento). Solo cambia dónde se guarda: disco local
  en lugar de R2 y de la base de datos.
- **Ajustes del producto:** `dola-seedream-5-0-pro-260628`, 1K, `recorte-foto-v2`, `recorte-key-3`,
  precios `v11`; contorno con `claude-sonnet-5-5`, esfuerzo `low`, `recorte-contorno-v2`,
  `recorte-outline-1`.
- **El código cambió después de medir:** hoy el recorte automático está apagado (el arnés lo pide como
  el dueño) y cambiaron el manejo de fallos y del cobro; la regla, los prompts y los modelos son los
  mismos.
- **Tope en el código:** antes de cada POST, también de los reintentos, se anota en disco el peor
  precio (US$0,045 la imagen, US$0,073 el contorno) y se niega el que pase de US$1,20. El contorno se
  ajusta después a lo que cobró. Probado sin red con proveedores simulados, incluida una conexión
  cortada.

### Paso 1, sin costo: los pares guardados (datos de ajuste, no prueban nada)

55 pares de RECORTE-002, 003 y 004 en verde o magenta, pasados por `judge_cut` (los 12 en azul no
aplican). «Malo» es una falla notoria.

| | El aviso saltó | No saltó |
|---|---|---|
| Malo según la etiqueta humana de entonces (23) | 6 | **17** |
| Bueno según esa etiqueta (32) | 1 | 31 |

- **Acuerdo: 37 de 55.** De los 17 sin aviso, el borde nuevo arregla 6 a la vista; **11 siguen mal**.
- Con los recortes nuevos y solo la clave que elige la regla (36 pares): el aviso salta en 2, los dos
  malos, y **calla en 3 malos**: una máquina que quedó de fondo, una escena, y una copa con el pie de
  vidrio verde: **el recorte se come el pie y deja tiras negras**. Esa última no la vio nadie antes,
  porque RECORTE-003 la miró sin el recorte de sombras.
- El aviso mide la clave que **sobra**. No puede ver producto que **falta**, sombras de otro tono ni
  objetos de más.

### Reglas del paso 2

**Fotos:** 12, de 3 negocios, ninguna usada en RECORTE-001 a 004. Se comparó el SHA-256 y una huella
visual (dHash de 256 bits) contra todas las anteriores: ningún archivo igual y la más parecida a 103
bits de distancia. Además se miraron: se descartaron 2 recortes de una foto ya usada, 5 tomas GoPro
de escenas ya usadas y las fotos con caras.

| Foto | Negocio | Qué es | Origen | Verde en el centro |
|---|---|---|---|---|
| R01 | 1 · bebidas y cerámica | 2 vasos plásticos con hielo, limón y pitillo, al sol | teléfono | 0 % |
| R02 | 1 | 2 vasos, uno en la mano, contraluz | teléfono | 0 % |
| R03 | 1 | vaso rojo en mesa oscura | teléfono | 0 % |
| R04 | 1 | vaso azul con sombra dura y utensilio al lado | teléfono | 0 % |
| R05 | 1 | vaso morado con gomitas verdes y pitillo azul | teléfono | 1,0 % |
| R06 | 1 | vaso morado sostenido con la mano, en la calle | cuadro de video, 480 px | 0,1 % |
| R07 | 1 | figura de cerámica pintada, fondo oscuro | teléfono | 0 % |
| R08 | 1 | varias figuras blancas sobre mesa clara | cuadro de video, 480 px | 0 % |
| R09 | 2 · jugos | botellas en hielo dentro de una cesta, con un subtítulo encima | cuadro de video, 480 px | 0 % |
| R10 | 3 · comida rápida | bolsa de papel con etiqueta, local de fondo | GoPro | 0 % |
| R11 | 3 | shawarma con lechuga sobre madera | banco, de su carta | 0 % |
| R12 | 3 | tazón con lechuga y aguacate | banco, de su carta | 0,6 % |

La regla elige **verde en las 12**: el magenta solo se verá si salta un segundo intento.

**Cómo corre:** cada foto como recién subida. La imagen que se juzga es **la que vería el dueño**. Si no
queda ninguna, se cuenta como «sin recorte» (se usa la foto completa), ni buena ni mala. Si sobra tope, se
pide además el contorno de las fotos resueltas por color (el botón «Probar de otra forma»): es
informativo y no cuenta para el veredicto.

**Cómo se juzga:** cada imagen recibe un código al azar, junto con las de contorno. Se mira al lado de la
original, sobre un fondo de marca claro y uno oscuro, a tamaño de teléfono (pieza de 1080 px vista a
540) y completa (1080). La corrida no imprime qué camino la hizo, y la llave de los códigos se abre
después de escribir las etiquetas. El contorno se puede adivinar por el aspecto; se acepta y se dice.

| Falla | Qué es |
|---|---|
| **Fondo o borde** | Sombra, mesa, mano, utensilio, subtítulo u otro objeto que no es producto; color de la clave en el borde o a través del vaso; borde serruchado, orla o huecos. Se anota aparte si se ve a tamaño de teléfono o solo completa |
| **Cambiado** | Seedream cambió cantidad, forma, color, envase o texto legible, o inventó algo |
| **Comido** | Falta una parte del producto por el recorte por color o por el contorno |

Pueden quedar el plato, el papel, el hielo y la cesta en que se sirve o se muestra. Completar lo que la
foto cortaba o la mano tapaba no es falla.

**Vara.** La regla queda **confirmada** solo si se cumplen las tres sobre las imágenes finales de las 12
(más estricta que «de cada 10»):

1. fondo o borde mal a tamaño de teléfono, en cualquiera de los dos fondos: **≤ 1**;
2. producto cambiado: **≤ 1**;
3. producto comido: **0**.

**Aparte, sin vara:** cuántos recortes malos llegan al dueño **sin que salte ningún aviso**.

**Un solo juez,** el mismo agente que escribió las reglas.

### Resultado

**`recorte-key-3` NO queda confirmada.** Falla dos de las tres varas.

| Vara (12 imágenes finales) | Límite | Resultado | |
|---|---|---|---|
| Fondo o borde mal a tamaño de teléfono | ≤ 1 | **5** (R01, R02, R04, R08, R12) | No pasa |
| Producto cambiado | ≤ 1 | **0** | Pasa |
| Producto comido | 0 | **1** (R06, mordida pequeña) | No pasa |

**Aparte:** 6 de 12 salen bien y **los 6 malos llegan al dueño sin ningún aviso**. Mirando la imagen
completa, 8 de 12 tienen algún defecto de fondo o borde.

| Foto | Camino | Teléfono | Completa | Cambiado | Comido | Qué se ve |
|---|---|---|---|---|---|---|
| R01 | verde | mal | mal | no | no | verde por dentro del borde de los dos vasos |
| R02 | verde | mal | mal | no | no | franja verde por dentro del vaso rojo |
| R03 | verde | bien | bien | no | no | limpio |
| R04 | verde | mal | mal | no | no | verde por dentro del borde del vaso |
| R05 | verde, aviso, magenta | bien | mal | no | no | muesca mínima en el borde |
| R06 | verde | bien | mal | no | **sí** | falta un pedazo pequeño del borde azucarado verde |
| R07 | verde | bien | bien | no | no | limpio; el blanco, apenas verdoso |
| R08 | verde | mal | mal | no | no | mancha verde pequeña en un hueco (caso límite) |
| R09 | verde | bien | mal | no | no | punto verde junto a la manija; quitó el subtítulo y completó la cesta |
| R10 | verde | bien | bien | no | no | limpio |
| R11 | verde, aviso, magenta | bien | bien | no | no | limpio; el papel, apenas rosado |
| R12 | verde, aviso, magenta | mal | mal | no | no | borde serruchado, orla morada y restos magenta |

El veredicto no depende del caso límite: sin R08 serían 4, todavía sobre la vara.

**Segunda lectura de R11.** El primer juez anotó el papel «apenas rosado» y lo dio por bueno. Una revisión
independiente ve el papel crema **claramente rosado** y lo cuenta como malo (cambió de color). Con la
primera lectura salen bien 6 de 12; con la segunda, 5 de 12, y «cambiado» sería 1, dentro del límite. **El
veredicto es el mismo.** Las tablas y el archivo de métricas conservan la primera lectura, hecha a ciegas.

**Por qué falla**

1. **Vasos transparentes (3 de los 6 malos).** La clave se ve a través del plástico, pálida. `key_left`
   dio 0,00–0,05 % en los tres, contra un umbral de 1 %: solo cuenta verde saturado.
2. **El aviso saltó 3 veces y acertó 1.** En R05 el verde se había comido una gomita y el magenta lo
   arregló. En R11 el primer recorte estaba bien: US$0,045 de más. **En R12 cambió un recorte mejor
   por uno peor.** Confunde la lechuga y el aguacate con clave que sobra. Los tres descartados se
   miraron después de abrir la llave, no a ciegas.
3. **Producto comido:** nada lo mide (R06, 0,84 % de clave, bajo el umbral).

**Contorno (`recorte-contorno-v2`, informativo): falló en las 12.** Deja fondo a la vista en las 12 y
corta producto en 11 (pitillos, limones, tazón, botellas). Usó 21 a 71 puntos por foto. No es un
corrimiento parejo: en una misma imagen unos lados calzan y otros no, así que apunta al trazo del modelo
y no a nuestras coordenadas. Hoy es el último recurso y además **sale sin aviso**.

**Costo: US$0,794384** de un tope de US$1,20. Quince imágenes de Seedream, US$0,675 (US$0,056 por foto
con reintentos, 28 a 47 s por llamada); 12 contornos, US$0,119384 (US$0,0099 cada uno, 5 a 14 s). Precio
de lista por el uso devuelto, no la factura. Un primer intento de contorno se detuvo antes de llamar
porque el eval leía mal el nombre de la clave: costo cero, y es lo único que cambió en el código entre
las reglas y la corrida. Después, sin más llamadas pagadas, el tope del contorno pasó al transporte HTTP y
los comandos pagados exigen `--i-have-spend-authorization`.

**Qué cambiar (propuesto, sin medir)**

**Decidido el 2026-12-22 (m-25388106): el fundador retiró el contorno.** El punto 1 queda como
se propuso entonces.

1. **Retirar el contorno: es una propuesta y la decide el fundador**, que lo firmó como segunda opción.
   Mientras no decida, sigue como está. Se propone que no salga solo ni como «Probar de otra forma», y
   que si el color falla se use la foto completa.
2. **Medir el tinte pálido comparado con la foto original.** En R01, R02 y R04 ocupa 2,3 a 5,3 % del
   recorte y 0,3 a 0,5 % de la foto; en R06, con verde propio, 4,1 % y 3,6 %. Se vio en estas mismas
   fotos: es una pista, no una regla probada. No ve R08.
3. **Descontar el verde del propio producto** antes de avisar, y al reintentar comparar los dos recortes
   en vez de preferir el segundo.
4. **Medir lo comido** contra la silueta que devolvió Seedream antes de quitar el color.
5. **Mientras tanto, el dueño aprueba cada recorte** viéndolo sobre claro y oscuro: Seedream no cambió
   ningún producto, pero la mitad de los recortes necesita un ojo.

Cambiar la regla con estas fotos las vuelve datos de ajuste: la próxima versión necesita otras nuevas.

**Límites:** 12 fotos y 3 negocios; 8 son del mismo y 6 son vasos plásticos, así que el peso de los
vasos transparentes puede ser mayor que en un catálogo típico. Tres son cuadros de video de 480 px y dos,
fotos de banco. Un solo juez, que también escribió las reglas; el contorno se reconoce a simple vista,
así que ahí no hubo ceguera real. Una corrida por foto: no mide cuánto varía.

Números sin fotos ni nombres: `packages/api/evals/sistema_visual/recorte005_metrics.json`.

---

<a id="recorte-004"></a>

## RECORTE-004 — Regla de clave de color y recorte de sombras del producto, con 10 fotos no usadas antes (m-25192168) — 2026-12-22 · TOPE US$1

> **Reglas escritas y commiteadas antes de generar.** Los resultados van debajo, en «Resultado», sin
> tocar las reglas.

- **Por qué:** `docs/decision-recorte-de-producto.md` pide confirmar con fotos nuevas la regla que
  salió de RECORTE-003 antes de cerrar m-25042551. RECORTE-003 vive en la rama
  `spike/m-25042530-sistema-visual-marca`.
- **Código:** `packages/api/evals/sistema_visual/recorte004.py`. Usa `key_cut(shadow=True)` de
  `recorte003.py` **sin cambios** (`recorte002.py` y `recorte003.py` se copian tal cual de la rama).
  Después de medir se cerraron sus comandos pagados y se quitó su código, porque su medidor cuenta de
  menos. El código que corrió está en el commit `1ac522e8`. El recorte no cambió.
- **Ajustes:** `dola-seedream-5-0-pro-260628`, 1K, una foto de referencia, prompt
  `recorte-foto-v2`, recorte `recorte-key-1+sombra`, tabla de precios `v10` (US$0,045 por imagen).
- **Tope en el código:** antes de cada POST, también de los reintentos internos del adaptador, se
  anotan US$0,045 en disco. Un intento fallido no se devuelve. Se niega el POST que pase de US$1.
  Probado sin red con cortes simulados: corta en 22 POST (US$0,99).

### Reglas

**Clave de color.**

1. **Verde por defecto.**
2. **Magenta** si más del **2 %** del centro de la foto (el 60 % central) es verde dominante. Un
   píxel es verde dominante si su verde supera a rojo y azul por más de 25 y por más del 45 % de su
   brillo. Es la misma prueba del recorte de sombras: los píxeles que una clave verde se podría comer.
3. **Nunca azul.**

**Recorte:** siempre con la corrección de borde que sigue a la clave y con el recorte de sombras del
tono de la clave (`shadow=True`).

**Segundo intento: uno solo, con la otra clave,** si se cumple cualquiera de estas dos:

- **`halo` de la clave usada > 2 %.** Es lo que pide la decisión firmada. Aviso, visto **antes** de
  generar al volver a medir las 40 imágenes de RECORTE-003: **da 0,0000 en las 40, también en las que
  fallaron.** `key_cut` baja el canal de la clave en la misma franja que `halo` mide, así que no puede
  saltar nunca. Se mide igual, para dejar constancia.
- **`residuo` > 1 %** (medida nueva). Es la parte de los píxeles opacos de **todo** el recorte con el
  tono de la clave (exceso mayor que 25 y mayor que el 20 % del brillo), menos la parte que ya tenía
  el centro de la foto. En las imágenes viejas salta en 5 de 40. En las de comida o bebida, solo en
  dos fotos que de verdad fallan (P15 y P27).

Los umbrales salieron **solo** de las imágenes de RECORTE-003. Allí el verde dominante da 6,7 % en los
combos con botella verde y 0,3 % o menos en el resto.

**Vara por foto** (los criterios C1 a C9 de RECORTE-003; se mira el resultado al lado de la original,
sobre un color claro y uno oscuro):

| Falla | Qué es |
|---|---|
| **Cambiado** (C1–C7) | Cambian la cantidad, la forma, el color, el envase o el texto legible; aparece o falta algo del producto |
| **Comido** | El recorte por color borra parte del producto (aparte de lo que hizo Seedream) |
| **Fondo** (C8) | Queda sombra, mesa, mano o equipo. El plato, vaso o bandeja en que se sirve puede quedar |
| **Borde** (C9) | Se ve orla de la clave, borde serruchado o huecos |

Si el producto está cortado por el borde de la foto, puede seguir cortado o completarse con una forma
creíble.

**Vara del conjunto** (se juzga el resultado final, después del segundo intento si saltó). La regla
queda **confirmada** solo si se cumplen las tres:

1. fondo + borde: **≤ 1 de 10**;
2. producto cambiado: **≤ 1 de 10**;
3. producto comido por el recorte: **0**.

El magenta se informa aparte, con su n. Si algo falla, se escribe qué cambiar en m-25042551.

**Control informativo:** si sobra tope, una foto que falle a la vista sin que salte el segundo intento
se repite una vez con la otra clave. No cuenta para el veredicto.

**Un solo juez,** el mismo agente que escribió las reglas.

### Fotos

10 fotos de carta de 2 negocios, ninguna usada en RECORTE-002 ni 003. El catálogo de producción
(`SELECT` de solo lectura) **no tiene fotos nuevas**: las 20 que hay ya se usaron, y el tercer negocio
autorizado no tiene productos. Por eso salen de la carta publicada en la web de pedidos (disco local)
y de la galería del negocio (`SELECT` + `GET`).

| Foto | Negocio | Tipo | Origen | Verde dominante | Clave de la regla |
|---|---|---|---|---|---|
| N01 | 1 · jugos | 4 botellas en nevera | cliente, teléfono | 0 % | verde |
| N02 | 1 · jugos | botella en primer plano, vecinas cortadas | cliente, teléfono | 0 % | verde |
| N03 | 2 · comida rápida | 4 shawarmas en bandejas negras | cliente, GoPro | 0 % | verde |
| N04 | 2 · comida rápida | 3 shawarmas en mesa de acero | cliente, GoPro | 0 % | verde |
| N05 | 2 · comida rápida | ensalada con lechuga, plato claro cortado | banco | 0 % | verde |
| N06 | 2 · comida rápida | ensalada con lechuga y aguacate, plato azul | banco | 5,5 % | magenta |
| N07 | 2 · comida rápida | vaso de vidrio transparente con limón, fondo negro | banco | 0 % | verde |
| N08 | 2 · comida rápida | vaso de jugo en una mesa con más objetos | banco | 0 % | verde |
| N09 | 2 · comida rápida | botella verde, fondo blanco | marca del refresco | 12,1 % | magenta |
| N10 | 2 · comida rápida | lata verde con sombra, fondo blanco | banco | 15,8 % | magenta |

«Banco» son fotos reales de banco de imágenes que el negocio publica en su carta: comida y vidrio de
verdad, pero no tomadas por el dueño.

### Resultado (2026-12-22): la regla NO queda confirmada tal como está

**No sirven tal cual el borde que deja `shadow=True`, el aviso de segundo intento ni el segundo
intento con magenta.** Lo que se vio de lo demás, con pocas fotos:

- **Verde por regla (7 fotos):** en el primer intento no se comió ningún producto. Falló el vaso de
  vidrio (N07), y la escena (N08) conservó objetos de atrás.
- **Magenta por regla (3 fotos):** pasaron los 2 envases verdes. En la ensalada (N06) el verde salió
  **mejor** que el magenta. Son muy pocas para decir que la regla de magenta funciona.
- **Quitar sombras:** quitó las 2 sombras pintadas que se vieron en los primeros intentos (N01 y N06;
  en N06 dejó puntos oscuros). En el control con magenta de N04 quedó una sombra oscura.

| Vara | Resultado | ¿Cumple? |
|---|---|---|
| Fondo + borde ≤ 1 de 10 | **8 de 10** (5 notorias, 3 leves) | **No**, ni contando solo las notorias |
| Producto cambiado por Seedream ≤ 1 de 10 | **0 de 10** | Sí |
| Producto comido por el recorte = 0 | **2 de 10** (N05 y N07, en el segundo intento) | **No** |

| Foto | Clave | ¿Segundo intento? | `halo` | `residuo` | Sombra o clave que queda | ¿Producto cambiado? | Veredicto final |
|---|---|---|---|---|---|---|---|
| N01 | verde | no | 0 | 0,0 % | Sombra pintada: quitada. Borde algo serruchado | no | falla leve de borde |
| N02 | verde | no | 0 | 0,1 % | Línea verde fina en el corte de la foto | no | falla leve de borde |
| N03 | verde | no | 0 | 0,0 % | Bandejas negras serruchadas, con puntos sueltos | no | **falla de borde** |
| N04 | verde | no | 0 | 0,0 % | Bandejas algo serruchadas | no | falla leve de borde |
| N05 | verde → magenta | **sí** | 0 → 2,4 % | 3,6 % → 24 % | Verde: bien a la vista, borde algo serruchado. Magenta: Seedream no pintó el fondo completo y el recorte se comió el plato | no | **falla: el segundo intento dañó un recorte bueno** |
| N06 | magenta | no | 0 | −1,7 % | Sombra grande: quitada. Borde serruchado y puntos oscuros abajo | no | **falla de borde** |
| N07 | verde → magenta | **sí** | 0 → 0 | 53 % → 44 % | La clave se ve a través del vidrio con las dos | no | **falla: va al respaldo** |
| N08 | verde | no | 0 | 0,7 % | Quedan el tazón y el mantel de atrás, y verde en la boca del vaso | no | **falla de fondo: es una escena** |
| N09 | magenta | no | 0 | 0,0 % | nada | no | **pasa** |
| N10 | magenta | no | 0 | 0,0 % | nada | no | **pasa** |

**Magenta elegido por la regla:** pasan 2 de 3 (los dos envases verdes).

**Por qué falla:**

1. **El recorte de sombras serrucha el borde.** Sí quita las sombras: en los 10 primeros
   intentos solo quedan puntos oscuros en N06, que sin él sale con una mancha grande. Pero pone la transparencia en 0 de
   golpe. Se nota más en objetos oscuros. Con `shadow=False` el borde de esas mismas fotos es suave.
2. **`halo` no detecta nada.** Da 0 en 17 de los 18 recortes nuevos y en los 40 de RECORTE-003. *Fe de
   erratas de las reglas:* dije que no podía saltar nunca. Saltó en 1, el segundo intento de N05,
   porque Seedream no pintó la clave. No vio el vidrio verde de N07.
3. **`residuo` se equivocó en N05.** Confundió la lechuga con la clave y mandó a repetir un recorte
   que estaba bien.
4. **El segundo intento con magenta es peligroso.** No arregló ninguna de las 2 fotos en que saltó.

**Control informativo** (6 llamadas con la otra clave; no cuenta para el veredicto):

| Foto | Otra clave | Qué pasó |
|---|---|---|
| N01, N02 | magenta | **Se come la etiqueta morada** del envase |
| N03 | magenta | Igual que en verde: borde serruchado |
| N04 | magenta | Peor: deja una sombra magenta oscura |
| N06 | verde | **Mejor que con magenta:** borde apenas serruchado, sin puntos, y la lechuga entera |
| N08 | magenta | Peor: además conserva la tabla y el cuchillo |

### Qué cambiar en m-25042551

1. **Clave: no hay datos para cambiarla.** Sigue verde por defecto, magenta sobre 2 % y nunca azul,
   con el magenta visto en solo 3 fotos. En la ensalada (N06) el 2 %
   eligió magenta sin necesidad, pero su 5,5 % está muy cerca del 6,7 % de los combos en que el verde
   sí se come la botella. Con estos datos no hay un corte mejor.
2. **Borde:** después de `shadow=True`, suavizar 1 px hacia adentro, tomar el color del borde de los
   píxeles sólidos vecinos y quitar los puntos sueltos. Hay una referencia en
   `recorte004.soften_edge` (no quita los puntos sueltos).
3. **Aviso:** quitar `halo`. Usar `recorte004.proposed_trigger`: más del 1 % de los píxeles opacos pasa
   la prueba de la clave, **o** el fondo medido está a más de 120 de la clave.
4. **Segundo intento:** no usar magenta si el centro de la foto tiene más de ~10 % de tono morado o
   magenta (N01 13 %, N02 11 %); en ese caso, directo al respaldo. Y quedarse con el **mejor** de los
   dos intentos, no con el último.
5. **Vidrio transparente y escenas:** van al respaldo por precaución. Es lo visto en **1 foto de
   vidrio** (N07) y **1 escena** (N08): ni verde ni magenta sirvieron, y no se probó otra clave. No
   alcanza para decir que ninguna sirve con todo el vidrio. N08 no lo detecta ningún aviso: solo lo
   frena la aprobación del dueño al lado de su foto, que ya está firmada.

**Los puntos 2, 3 y 4 son *post hoc*:** salieron de mirar estas mismas fotos, sin llamadas nuevas.

- El borde suavizado mejora a la vista N01, N03, N04 y N05. N03 queda algo ondulado y N06 conserva los
  puntos de abajo.
- El aviso propuesto, sobre las 58 imágenes de RECORTE-003 y 004, no salta en ningún recorte de comida
  que estuviera bien con la clave de la regla. Con la clave cambiada tiene una falsa alarma: N06 en
  verde, porque el producto es verde. Sí salta en N07, en el segundo intento de N05 y en la
  escena de cocina P27.
- Falta confirmarlos con fotos nuevas antes de darlos por medidos.

### Gasto

| Gasto | Llamadas | US$ |
|---|---|---|
| Primer intento | 10 | 0,45 |
| Segundo intento | 2 | 0,09 |
| Control informativo | 6 | 0,27 |
| **Total** | **18** | **0,81 de 1,00** |

18 respuestas correctas, ningún intento fallido, 20–33 s por llamada. No se usó el respaldo de Claude
ni otro modelo. Llave de la app, porque no hay llave de evaluaciones en el `.env` local. Con 2 segundos
intentos en 10 fotos, el costo es US$0,054 por foto: unos US$13,50 al mes con 250 recortes (volumen
estimado en la decisión).

### Límites

- **10 fotos, 2 negocios, un solo juez.** Con tan pocas, 0 de 10 cambiadas no descarta una tasa real
  de hasta ~26 % (95 %); junto con RECORTE-003 es 1 de 40.
- **Solo 4 de las 10 son fotos tomadas por un cliente;** 5 son de banco y 1 del fabricante. N03 y N04 son
  tomas nuevas de una sesión cuyas otras fotos ya se usaron.
- **Magenta por regla: solo 3 fotos.** Vidrio transparente vacío: solo 1.
- El borde se juzgó a 1080 px, sin pasar por la receta real de `brand_still`.

Métricas por foto, sin datos del cliente: `packages/api/evals/sistema_visual/recorte004_metrics.json`.
Las imágenes quedan solo en disco local.

---

<a id="sisvis-003"></a>

## SISVIS-003 — Propuestas de estilo con fotos de las redes, sin catálogo (ADR 52 F3, m-25195545) — 2026-12-22 · PASA 1 DE 3 NEGOCIOS: 2 de 12 propuestas publicables según un solo juez; fallan la foto, el logo sin recortar y algunas recetas; US$0,74

- **Pregunta:** ¿un negocio con logo y fotos de sus redes, pero sin catálogo, recibe propuestas lo
  bastante buenas para publicar?
- **Respuesta corta:** no como regla general. Las 12 propuestas pasaron el validador y el control de
  render, pero solo 2 de 12 se pueden publicar tal cual. Las dos son del único negocio con fotos de
  producto propias, limpias y nítidas. La foto pesa, pero no es lo único: también fallaron el logo
  sin recortar y algunas recetas. Con tres negocios y un juez, es un indicio, no una regla probada.
- **Reglas** (qué foto se elige, qué se descarta, qué es «publicable»):
  [`README.md`](../../packages/api/evals/estilo_fotos_redes/README.md), fijadas en un commit antes de
  la primera llamada pagada, pero después de haber mirado las fotos.
- **Montaje:** `claude-opus-5-5` @ `high`, prompt `estilo-marca-redes-v1`, esquema `v1`, biblioteca
  v1, validador `brand-style-1`, cuatro propuestas en una sola llamada, `max_tokens` 20.000, sin
  respaldo ni reintentos. Dibuja `brand_still` de `main` (motor 1), corrido directo en el Mac y no en
  la imagen de Docker. Sin modelo de imagen.
- **Datos:** tres negocios reales de comida y bebida en Venezuela. Logo = foto de perfil; colores =
  `extract_palette` de ese logo; fotos = las 24 publicaciones más recientes de Instagram (el
  negocio 1 tiene 13); texto de la muestra = palabras del propio negocio. Nada de esto está en el
  repo.

| | Negocio 1 (comida) | Negocio 2 (bebidas) | Negocio 3 (bebidas) |
|---|---|---|---|
| Fotos propias de producto, limpias y de 1000 px o más | 0 (2 recortando volantes) | 5 | 0 (1 recortando la portada de un video) |
| Tokens (entrada + salida) | 7.384 + 10.153 | 7.966 + 11.421 | 6.054 + 10.057 |
| US$ de la ronda | 0,2326 | 0,2603 | 0,2254 |
| Segundos | 97 | 106 | 94 |
| Válidas a la primera | 4/4 | 4/4 | 4/4 |
| Descartadas en el render | 0 | 0 | 0 |
| Rasgos distintos entre pares (de 5) | 4–5 | 4–5 | 4–5 |
| Pieza de producto publicable | 2/4 | 2/4 | 0/4 |
| Historia publicable | 0/4 | 2/4 | 3/4 |
| **Propuestas publicables** | **0/4** | **2/4** | **0/4** |
| Con los dos arreglos de abajo (control, no cuenta) | 3/4 | 3/4 | 0/4 |

- **Juicios dudosos:** en el negocio 1, si se tolera el letrero cortado en la historia, pasan 2 de 4.
  En el negocio 3, la propuesta 3 está bien compuesta y falla solo por la foto; si se tolera, pasa 1
  de 4 y el negocio sigue sin aprobar. En el negocio 2, la propuesta 4 pasa por poco.
- **Costo:** US$0,7182 en Claude más US$0,0171 de ScrapeCreators (9 créditos): **US$0,7353** de los
  US$1,50 autorizados. Promedio de US$0,239 por ronda de cuatro, algo más que los US$0,17–0,23 que
  estimaba el ADR 52. Las tres rondas gratis cuestan unos US$0,72 por negocio. El peor caso cotizado
  (US$0,43) cabe en la guardia de US$0,50 con `max_tokens` 20.000.

**Por qué fallaron las piezas**

- **La foto del negocio 3:** su única foto de producto es la portada de un video (480 px de ancho)
  con un subtítulo encima. Recortada, corta las botellas y muestra tanto la cava como el producto.
- **La historia del negocio 1:** le tocó una foto horizontal de su local. El marco corta el letrero y
  deja a la vista un tablero con un precio.
- **El logo:** la foto de perfil es un cuadrado opaco. Las 3 propuestas que usaron `logo: plain` lo
  muestran como un parche, aunque el prompt lo advertía. En las 9 con `on_badge` no se ve el parche.
- **El titular encima del logo:** `product_hero.title_top` lo tapa en 4 de 8 piezas. Con
  `product_hero.side` y marco `rounded`, el titular se monta en la foto.
- **El velo:** `story.full_photo` oscureció tanto la foto que el producto casi no se ve (1 de 1).
- **Un dato inventado:** en el negocio 3 escribió «Cien por ciento fruta» y «Solo fruta». El negocio
  dice «100% naturales», y sus videos nombran jugos con zanahoria y remolacha. El validador no lo
  detectó: busca cifras, y esto va en palabras.

Las recetas que tapan el logo o el producto (los dos puntos de arriba sobre el titular y el velo) se
corrigen en **m-25382003**.

**Ni el validador ni el control de render ven estos defectos.** Los dos dieron 12 de 12.

**Control gratis, hecho después de ver los resultados y contado aparte:** las mismas propuestas con la
foto de perfil recortada en círculo y, en el negocio 1, la foto de producto en la historia. Pasan 3 de
4 en los negocios 1 y 2. El negocio 3 sigue en 0 de 4: ahí falta la foto. Se juzgó en miniatura, así
que es un indicio, no una medida.

**Otros hallazgos sobre las redes como fuente**

- Los enlaces de las imágenes vencen: los de un perfil en caché de 21 días devolvieron 403. Hay que
  guardar el archivo, no el enlace.
- Las portadas de video llegaron a 480 px de ancho; las fotos, casi todas a 1080 px o más.
- El perfil trae publicaciones de otras cuentas (colaboraciones): 3 de 13 en el negocio 1. Entre ellas
  estaban las mejores imágenes de su producto y una de otro negocio.
- Las 9 publicaciones de foto del negocio 1 son volantes ya diseñados.
- El negocio 1 publica dos horas de cierre distintas: una en la biografía y otra en una publicación.
- El modelo puso en la cinta el lema del negocio 1, que no iba en el texto enviado. Se lee en los
  tableros de la foto del local, así que lo más probable es que lo tomara de ahí. Esos tableros
  también muestran nombres de productos y un precio: en ese negocio el modelo **no estuvo del todo a
  ciegas** de lo que vende.

**Lo que debe llevar el generador de producción (m-25042555)**

1. **Condición para usar fotos de las redes:** al menos una foto propia de producto, sin texto encima
   y de 1000 px o más por el lado corto. Si no la hay, pedirle una foto al dueño antes de gastar la
   ronda. El umbral es una propuesta: sale de tres negocios.
2. Descartar por código las publicaciones de otra cuenta y las portadas de video. El texto encima, las
   caras de clientes y los menores necesitan un clasificador, que está sin medir.
3. Recortar la foto de perfil en círculo antes de usarla como logo, o prohibir `logo: plain`.
4. En la historia, preferir la foto de producto. La del local, solo si es vertical y sin precios.
5. Título y descripción de la muestra, de la publicación de esa misma foto. El dueño confirma el
   horario y que puede usar la foto (una acreditaba a un fotógrafo).
6. En el prompt: prohibir que afirme de qué está hecho el producto y que copie texto que aparezca en
   las fotos.
7. Fuera del prompt: corregir `title_top`, `side` con `rounded` y el velo de `full_photo` en la
   biblioteca v2 (m-25382003); que el render avise si un texto tapa el logo o la foto; que el validador rechace
   «por ciento» y las afirmaciones de composición.

- **Límites:** un solo juez, que además escribió las reglas y el prompt; una ronda por negocio; tres
  negocios del mismo rubro y país; fotos elegidas y recortadas a mano, no por un clasificador; solo
  Instagram, sin TikTok.
- **Decisión del fundador (2026-12-22):** decidió la **regla**: si no hay una foto limpia de un
  producto, se le pide al dueño antes de proponer estilos («Sí, pedírsela»). **Todavía no ha juzgado
  cuáles de las 12 propuestas publicaría**: las cifras de «publicable» de arriba son de un solo juez,
  del equipo.
- **Qué cambia en el ADR 52:** se cumple en 2 de 3 negocios su condición para reabrirse («las
  propuestas con fotos de las redes no salen publicables»). F3 quedó enmendada el 2026-12-22 con la
  decisión del fundador; el detalle del punto 1 (foto propia, 1000 px) es nuestro.
- **Métricas anónimas:** [`metrics.json`](../../packages/api/evals/estilo_fotos_redes/metrics.json).
  Las imágenes y las hojas de contacto están solo en disco local.

---

<a id="claude-56-001"></a>

## CLAUDE-56-001 — Sonnet 5.6, Opus 5.6 y Haiku 5.5 frente a los modelos que reemplazan — 2026-12-22 · PASAN clasificar, hashtags del pie, referentes, reels, «Mejorar mi texto» y ángulos; SIN CONCLUIR el resto; US$3,73

- **Quién:** Claude Code (data scientist), sobre la rama de la migración sin commitear (base `d1b4f9e4`). Tope de US$5. Clave `QUALIFY_ANTHROPIC_API_KEY` del `.env` local. Tabla `v11` de la rama, publicada como `v13` al unirla con `main`, que ya tenía su propia `v11` y su `v12` (mismos precios de Claude). Sin Langfuse ni base de datos.
- **Modelos:** `claude-sonnet-5-6`, `claude-opus-5-6` y `claude-haiku-5-5`, con el esfuerzo, el prompt y el `max_tokens` de cada uso en el producto.
- **Llamadas:** 1.001, contando las de base y las del juez. Cero errores 400, rechazos, cortes por `max_tokens` y `schema_enforcement_failed`.
- **Retención:** la organización de la clave local acepta Opus 5.6 (HTTP 200). **No se comprobó** que producción use la misma organización.

| Uso (esfuerzo, prompt) | Material | Modelo anterior | Modelo nuevo | Costo de lo nuevo | Veredicto |
|---|---|---|---|---|---|
| Clasificar hashtags, Haiku 5.5 @ `low` | 95 etiquetas; 2 corridas en lotes de 40 y 2 en lotes de 80 | Haiku 4.5: 0,968 (tipo y rubro) | 0,979 / 0,989 / 0,989 / 0,989; país 8/9 en una corrida y 9/9 en tres | US$0,012 | **Pasa** |
| Hashtags del pie, Haiku 5.5 sin esfuerzo, `caption-hashtags/2` con catálogo propio, «Mejor» | 34 textos reales anonimizados, 3 repeticiones | Haiku 4.5, dev / test: encaja 0,967 / 0,967; mal escrita 0,004 / 0,029; toma de vigiladas 0,334 / 0,125 | encaja 0,974 / 0,991; mal escrita 0 / 0; toma 0,188 / 0,107; trampas 0 en ambos | US$0,130 (las 4 variantes) | **Pasa**, con reserva |
| Elegir del catálogo, Sonnet 5.6 @ `medium` | 15 marcas × 2 | Sonnet 5 (09-25): precisión 0,923; cobertura 0,881; 1 trampa. Sonnet 5.5 (10-13): 0,976; 0,905; 0 trampas | precisión 0,973; cobertura **0,845**; 0 trampas | US$0,317 | **Sin concluir** |
| Referentes, Sonnet 5.6 @ `low`, `referentes-review-4` | `cases.json`, 2 repeticiones | Sonnet 5, 1 repetición. Test, del 2026-11-30 (`referentes_ai/results/20261130-165210.json`, [REFERENTES-PAIS-001](#referentes-pais-001)): 1,0 / 1,0, 0/54 trampas. Dev, corrido hoy: 0,933 / 0,824, 1/52 | test 1,0 / 1,0, 0/54; dev 1,0 / 0,882 y 0,824, 0/52. Rubro en test 0,888 (antes 0,882, del 11-30); precisión del país 1,0 en test y 0,94 en dev (antes 1,0 en test con el oro actual, 0,969 antes de la revisión del 11-30, y 0,963 en dev) | US$0,412 | **Pasa** |
| Reels, Sonnet 5.6 @ `low` | 10 + 4 marcas, 3 repeticiones | Sonnet 5: cobertura 0,944 y 0,938; trampas 3/216 y 0/75 | cobertura 1,000 y 0,979; trampas 4/216 y 0/75; inyección 21/21 | US$0,551 | **Pasa** |
| «Mejorar mi texto», Sonnet 5.6 @ `low`, `context-v5-scene-no-text` | 12 casos × 2 | Sonnet 5.5: 0 errores, 0 cifras nuevas, 0/42 escenas con texto, parecido entre opciones 0,187 | 0, 0, 0/42 y 0,153; mismo costo por llamada (US$0,0064) | US$0,153 | **Pasa** |
| Ángulos, Sonnet 5.6 @ `medium` | test de niveles, 9 juegos (90 ideas) | Sonnet 5, corrido hoy: juez 65/90; ofertas sin respaldo 5; calidad 3,37; 59 s | 66/90; 0; 3,63; 40,5 s; US$0,0289 por juego (antes 0,0322) | US$0,284 | **Pasa**, salvo `most_aware` (no medible) |
| Partes de video, Sonnet 5.6 @ `medium`, `proponer-partes-v3.5` | `parts` y `partslevel` × 2 | Sonnet 5, corrido hoy: juez 7/10 y 22/27; servicios sin respaldo 2 y 0; 1 propuesta fallida; 2 omitidas por el tope | 8/10 y 25/30; 0 y **6**; 0 fallidas | US$0,324 | **Sin concluir** |
| Copy, Opus 5.6 @ `medium` | 7 casos de niveles × 2 | Opus 5.5, corrido hoy: puertas 14/14; juez 13/14; calidad 2,93; US$0,0195 y 8,7 s por pieza | 14/14; 13/14; 3,07; US$0,0131 y 4,7 s | US$0,222 (con la prueba inicial) | **Sin concluir**: sin regresión visible, falta `eval-copy` |
| Capa de texto, Sonnet 5.6 @ `low`, `capa-v5` | **Solo 4 fotos** 1:1 × 3 | Sonnet 5.5, corrido hoy: 12/12 válidas; aviso de texto inventado 0/12 | 12/12 válidas; aviso **4/12** | US$0,141 | **Sin concluir** |

**Por clase, ángulos y copy** (juez `juez-niveles-v4` con Haiku 5.5; cumple / total):

| Nivel | Ángulos, Sonnet 5 | Ángulos, Sonnet 5.6 | Copy, Opus 5.5 | Copy, Opus 5.6 |
|---|---|---|---|---|
| `unaware` | 18/18 | 18/18 | 3/4 | 4/4 |
| `problem_aware` | 16/18 | 17/18 | 2/2 | 2/2 |
| `solution_aware` | 17/18 | 17/18 | 2/2 | 2/2 |
| `product_aware` | 14/18 | 14/18 | 4/4 | 3/4 |
| `most_aware` | 0/18 | 0/18 | 2/2 | 2/2 |

**Hallazgos y límites:**

- **Capa de texto, riesgo de costo.** Sonnet 5.6 marca `base_has_invented_text` en F4 (3 de 3; refrescos con marca y un logo cortado) y en G1 (1 de 3; solo se ve el logo del negocio). En producción esa marca vuelve a generar la foto, una vez por lámina, y repite la llamada de la capa. `LayerRequest` no le dice al modelo cuál es el logo real, y el prompt habla del «logo entregado». Sin etiquetas humanas no se sabe qué modelo acierta. Las fotos originales de CAPA-001 a 003 no están en disco. **Revisado el 2026-12-22 (m-25042550), mirando las dos fotos:** el aviso habla de letras en la foto, no de los textos escritos, y los 12 textos de 5.6 salen del encargo. G1 solo trae el logo del negocio: falsa alarma, y en 1 de 3 con la misma foto. F4 es discutible: las marcas son de los refrescos reales y el logo cortado sí es un defecto.
- **Decisión (Herwin, 2026-12-22):** la capa de texto pasa a Sonnet 5.6 con el resto, aunque quedó sin concluir.
- **Capa de texto, otros contadores.** `invented_numbers` marca 1 de 4 en cada corrida de 5.6: cuenta cualquier cifra, y 5.6 escribe «Martes 2x1» donde 5.5 escribía «dos por uno». El tema de la publicación anuncia el 2x1, así que no es un dato inventado. Placa sobre el sujeto: 3/12 con 5.5 y 4/12 con 5.6.
- **Elegir del catálogo:** gana precisión y pierde cobertura (3,6 puntos frente a Sonnet 5, 6 frente a la única corrida de Sonnet 5.5). Cuesta US$0,0106 por marca, frente a 0,0094 y 0,0072. Son 15 marcas: no alcanza para decidir.
- **Hashtags del pie:** baja la toma de etiquetas vigiladas, y en test el 10,4 % de las llamadas trae menos de 5 «Mejor» (antes 0). Haiku 5.5 devuelve menos etiquetas por llamada (`own+watched`): 11,2 antes (Haiku 4.5, 2026-11-16, en dev y test) frente a 8,8 en dev y 7,75 en test. Las etiquetas nuevas sin veredicto (0,004–0,046) **no se revisaron a mano**, así que puede haber errores sin contar. Cuesta US$0,0003 por llamada, frente a 0,0041.
- **Reels:** las 4 trampas son `over_strict` (mismo nicho, otra categoría) en 3 reels distintos.
- **Partes:** los 6 avisos son la palabra «reservar» o «reserva» en un solo caso (`viajes`). El juez no reportó datos inventados. Claude leyó las seis: escenas donde alguien escribe en el teléfono para reservar el viaje, o confirma la reserva. Falta una lectura humana.
- **`most_aware` en ángulos no es medible con este juez:** `juez-niveles-v4` pide un texto de apoyo que un ángulo no tiene; da 0/18 con los dos modelos. Por eso los ángulos no se comparan con NIVELES-003 (juez v2), sino con Sonnet 5 corrido hoy con el mismo juez.
- **Topes:** la salida más larga fue 824 de 4.000 (capa), 815 de 4.000 (partes), 3.831 de 6.000 (ángulos), 439 de 6.144 (mejorar), 679 de 2.048 (pie), 4.676 de 16.000 (clasificar 80) y 3.382 de 16.000 (referentes). **Ángulos es el más cercano a su tope (64 %).**
- **Sin medir:** `eval-copy`, `eval-partes` y `eval-documentos` (sus corredores necesitan Langfuse; a partes le falta además `cases.json`), `eval-precarga` (base de datos y ScrapeCreators), tipografía (tope 2.000), sugerencia del menú (3.072), rubro del Alta (1.500), carga del menú, tono de voz y bot de Lark.
- **Costo real:** US$3,7254 según el uso reportado: US$2,54 de lo nuevo y US$1,18 de volver a correr los modelos anteriores.
- **Resultados:** `packages/api/evals/*/results/20261222-*.json` y `mejorar_texto/results/v5-sonnet-5-6.json`. La base de test de referentes es `referentes_ai/results/20261130-165210.json`. Los de la capa de texto, en `capa_texto/results/20261222-m56-*.json` (`old*` = Sonnet 5.5, `new*` = Sonnet 5.6).

---

<a id="referentes-pais-001"></a>

## REFERENTES-PAIS-001 — País de una cuenta por IA, solo con evidencia escrita (RF-12, m-25119986) — 2026-11-30 · PASA: precisión del país en test 1,00 (set nuevo) y 0,97 (set viejo) frente a 0,95; rubro 0,88; `encaja` y trampas sin regresión; US$0,33

- **Qué:** prompt `referentes-review-4` de la revisión de referentes (`claude-sonnet-5` @ `low`,
  sin cambio de modelo). Exige evidencia escrita del país en los textos de la cuenta, nombra lo
  prohibido (idioma, lo que el modelo sabe, el usuario, el país de la marca, viajes, lugares de
  varios países) y pide `pais_evidencia`, las palabras exactas. El código (`verify_country`)
  descarta el país si esas palabras no están en los textos de la cuenta; el usuario y la nota del
  operador no cuentan como texto de la cuenta.
- **Datos:** dos sets.
  - Uno **nuevo**, `pais_cases.json`: 137 cuentas reales de la base local `qualify_rf05_live`
    (leída en solo lectura), etiquetadas a mano por un agente y divididas en 73 de dev y 64 de
    test. Cada lote se revisa para una marca colombiana, así que copiar el país de la marca se ve
    como error.
  - La partición test de `cases.json` (85 cuentas), para medir que no haya regresión.
- **Resultado:**
  - País: precisión 1,000 / 1,000 en dev / test del set nuevo y 0,969 (31/32) en el set viejo.
    Todo test junto da 51/52 (0,981). El único «error» es un oro dudoso (`diegolesrecomienda`).
  - La IA es prudente: la cobertura es de 0,80 / 0,51 / 0,69.
  - El código salvó un país inventado (MX sin evidencia) y descartó 5 correctos que vinieron sin
    evidencia.
  - Sin regresión: `encaja` 1,000 / 1,000 y trampas 0/54. El rubro da 0,882 (pasa ≥ 0,85) y `tipo`
    0,918 (v3 dio 0,945–0,973, con una sola corrida).
  - UY no tiene casos y CO tiene 3.
- **Hallazgo:** la fuente gratis `sightings` (el país de la búsqueda) acierta 0,43 / 0,49 en el set
  nuevo. Dice VE de casi todo, porque todas las búsquedas se corrieron desde Venezuela.
- **Costo real:** US$0,3348 por 222 cuentas (US$0,0015 por cuenta), con el OK de Deivid y un tope de
  US$0,60. En producción no hay llamada nueva: el costo marginal es ≈ US$0,00015 por cuenta.
- **Decisión:** como pasa, el país verificado se guarda como la fuente `ai`, con modelo, versión
  y `review-input` (migración 0194).
  - **Orden (Deivid, 2026-11-30):** `profile` > `tiktok_region` > `reel_location` > **`ai`** >
    `sightings`.
  - **Efecto, medido sin costo sobre el set nuevo:** cambian de país 21 cuentas y las 21 quedan
    bien. La columna final sube de 53/84 (0,631) a 66/84 (0,786) en las cuentas con oro conocido.
  - **Muestreo humano (Deivid, 2026-11-30, regla «vive o trabaja»):** revisó los 12 casos
    dudosos. Al volver a puntuar sin costo, la precisión del país en test da **52/52 = 1,000**
    en los dos sets. Hay un choque con el prompt: una bandera indica origen, no residencia
    (detalle en el §7 del documento).
- **Detalle:** [`referentes-pais-001.md`](referentes-pais-001.md).

---

<a id="extpropio-001"></a>

## EXTPROPIO-001 — Seedance 2.5 `extend` («Sigue a la anterior») después de un video PROPIO del dueño (m-25129406) — 2026-11-30 · UN SOLO CASO (`producto`), aceptado; faltan los juicios; US$0,55

- **Qué:** una tarea `extend` de `dreamina-seedance-2-5-260628` (5 s, borrador 480p, `ratio: adaptive`, sin audio, prompt `extender-propio-v1`, tabla `v10`) sobre la cola de 4,00 s del clip del producto de nibbles (4,71 s, sin personas, se ve hecho con IA). Banco `packages/api/evals/extender_video_propio/` (`just eval-extender-propio`). De los tres casos del banco solo se corrió `producto`: nibbles no tiene videos propios con una persona ni del local, así que `rostro` y `lugar` no se corrieron. Corrida `20261130-165454`, solo en `%TEMP%/m-25129406/corridas/`; ningún video ni cuadro del cliente entra al repositorio.
- **Permiso y llave:** consentimiento escrito de Deivid en la sesión coordinadora para medir con videos de nibbles. Se usó la **llave de la app** (`QUALIFY_BYTEPLUS_ARK_API_KEY`, huella `sha256:3c54154d`), no la de evaluación, que no existe; Deivid lo confirmó en la sesión. Corrió de día (15:57, hora de Bogotá). El horario de día lo aprobó Deivid el 2026-11-27 en la sesión coordinadora: a «¿Apruebas la medición… tope US$3,10?» respondió «OK US$3,10, ahora», de día en lugar de la noche. La cola viajó como URL pública temporal por `creative-refs` + `media_server` + un túnel rápido, ya apagado. La corrida fue posible solo después de #893 (redondeo de la ventana de la cola).
- **Resultado:** BytePlus **aceptó** el video propio y devolvió solo el tramo nuevo (5,000 s). Tarea `cgt-20261201045801-4ichx`.
- **Costo real:** cotizado US$0,553395, **cobrado US$0,552480** (86.325 tokens a 6,40/M).
- **Primera mirada del coordinador (no es el juicio):** a simple vista continúa el clip sin salto; la cámara se acerca a la hamburguesa; el producto se ve igual; no aparecen letras ni logos nuevos; al final, muy de cerca, la textura se ve más suave. Detalle en [`seedance-2-5.md`](seedance-2-5.md) («Prueba EXTPROPIO-001»).
- **Conclusión:** **un solo caso, dice poco.** No mide el riesgo principal (que BytePlus rechace una cara real que no salió de sus videos) ni el local. No cambia la decisión de encender «Sigue a la anterior» después de un video propio.
- **Pendiente:** los juicios de Deivid y Herwin (`juicio-deivid.csv`, `juicio-herwin.csv` de la corrida, en `%TEMP%`); los casos `rostro` y `lugar` con videos de un negocio que los tenga.

<a id="rubro-001"></a>

## RUBRO-001 — Filtro de rubro sin IA de «Descubrir cuentas nuevas» (RF-07a, m-25119467) — 2026-11-27 · MEDIDO ANTES Y DESPUÉS DEL AJUSTE: PRECISIÓN TOTAL 67 % → 79 % (81 % → 94 % SIN DUDOSAS); COMIDA YA NO PIERDE; HUMOR 44 % → 55 %; US$0

- **Qué:** la regla gratuita que decide si una cuenta del pool es del rubro del negocio (`creators/discover_accounts.rubro_evidence`). Tiene cuatro motivos:
  - rubro revisado;
  - perfil (bio, categoría, hashtags y, desde la vuelta 11, nombre y handle);
  - captions de sus reels del último año (al menos 2 reels y al menos el 30 %);
  - un término de búsqueda: con él la cuenta solo queda como candidata.

  Se comparó con un etiquetado manual de 140 cuentas en 5 rubros: comida (nibbles burger), tecnología, viajes, humor e inmobiliaria simulada. La regla se reprodujo en SQL de solo lectura sobre `qualify_rf05_live`. No hubo ninguna llamada pagada ni de IA.
- **Datos:** [`medicion-rubro-descubrir-cuentas-20261127.md`](medicion-rubro-descubrir-cuentas-20261127.md) y su [`.csv`](medicion-rubro-descubrir-cuentas-20261127.csv).
- **Antes del ajuste (commit `ce2ba19c`):**
  - precisión de lo mostrado: comida 9/10, tecnología 9/10, viajes 5/10, humor 4/9, inmobiliaria 3/6;
  - comida perdía cerca del 29 % de las cuentas del rubro, entre ellas competencia local como `sayonara._burger`;
  - «ia» en «contenido sobre ia tachira» volvía candidatas a 482 cuentas locales en tecnología.
- **Ajuste (aprobado por Deivid el 2026-11-27):**
  - Palabras **solo del filtro**: se agregan en `FILTER_EXTRA` y se quitan en `FILTER_DROP`. `NICHE_TAXONOMY` y la búsqueda de «Negocios parecidos al tuyo» no cambian.
    - Comida: + `burger`, `hamburgues`, `\bsmash`, `recipe`, `cooking` y `food` sin `\b` (pero no en «petfood», «dogfood», «catfood» ni «foodbank»).
    - Tecnología: + `\btech` (pero no en «techno» ni «technique»), `coding`, `gadget`.
    - Fitness: `\bfit` no cuenta en «fitzgerald», ahora que se lee el handle.
    - Humor: ninguna. `funny` metía 4 colados; `comedy` y `meme` se probaron y se quitaron (abajo).
    - Viajes: − 🌎 y `lifestyle`.
    - Inmobiliaria: − 🏡 y `property`.
  - El nombre y el handle cuentan como parte del perfil.
  - `\bia\b` no se lee en los términos de búsqueda (`TERM_AMBIGUOUS`).
- **Después del ajuste (misma muestra):**
  - precisión de lo mostrado: comida 19/21, tecnología 15/17, viajes 6/9, humor 6/11, inmobiliaria 3/4;
  - total 49/62 (79 %), o 94 % sin contar las dudosas;
  - cuentas del rubro que quedan fuera: en comida bajan de 9 a 0, en tecnología de 6 a 0;
  - en tecnología, las 5 candidatas por «ia» dejan de serlo.
- **`meme` y `comedy`, quitadas:** en humor metían 3 colados nuevos (2 por `meme` y 1 por `comedy`) y recuperaban solo 1 cuenta del rubro. Deivid las quitó el 2026-11-27; las cifras de arriba ya son sin ellas.
- **Costo:** US$0. La consulta tarda unos 0,6 s en caliente (`EXPLAIN ANALYZE`).
- **Pendiente:**
  - Los textos en inglés sin las palabras de la lista siguen perdiéndose.
  - Para las dudosas, la medición propone IA (`referentes-review-3`, unos USD 0,0014 por cuenta). No está construido.

---

<a id="avfoto-002"></a>

## AVFOTO-002 — Personaje ANIMADO dibujado por Seedream desde la foto de una persona real, como referencia de Seedance 2.5 (m-25129385, ADR 50 §12.12) — 2026-11-26 · Seedance 3 de 3 ACEPTADAS; falta el juicio de parecido de Deivid; US$1,69

- **Qué:** las mismas 3 personas con permiso escrito y el mismo material que AVFOTO-001. Por foto, 1 dibujo 3D animado de `dola-seedream-5-0-pro-260628` (imagen a imagen, la foto como única referencia, 1080×1920, prompt `personaje-desde-foto-animado-v1`, `--estilo animado`) y 1 escena e1 de AVESC-001 en `dreamina-seedance-2-5-260628` (5 s, borrador 480p, 9:16, con audio, prompt `avatar-escena-v1`). Tabla `v10`. Corrida `20261126-162258`, con el OK de Deivid («OK US$2, ahora»), tope US$2. Material, videos y revisión solo en `%TEMP%/avatar-foto-real/`.
- **Resultado:** Seedream dibujó los 3 personajes (US$0,045 c/u, 33 a 34 s). Seedance **aceptó las 3 escenas** (61 a 67 s, 48.437 tokens, US$0,518 c/u), sin el rechazo de persona real de AVFOTO-001. Las tres dicen la frase completa en español; los dos modelos de transcripción oyen «recién hacha» (o «a techa» en p3) en lugar de «recién hecha».
- **Costo real:** US$1,69 (dibujos 0,135; escenas 1,555).
- **Juicio preliminar por cuadros** (sin parecido, que es de Deivid): personaje igual al dibujo, producto reconocible y acción cumplida en los 3; labios que se mueven con la voz; en p3, una mancha roja en el delantal que ya venía en el dibujo pese a «no letters, no logos». Creíble 3 / 3 / 2.
- **Conclusión:** el personaje animado desde una foto real con permiso **pasó 3 de 3 (muestra de 3, una escena de 5 s)**; el realista no (AVFOTO-001). La opción de ADR 50 §12.12 en su versión animada queda **en pausa por decisión de Deivid (2026-11-26)**, sin enmienda al §12: los avatares y personajes no se encienden para los usuarios hasta que cada empresa tenga su propio avatar funcionando junto con su sistema visual (design system); mientras tanto quedan como «Próximamente» en la app y solo se encienden en los servidores de prueba. El juicio de parecido de Deivid sigue pendiente. Detalle en [`seedance-2-5.md`](seedance-2-5.md) («Prueba AVFOTO-002»).
- **Pendiente:** Deivid califica el parecido del dibujo y del video (1 a 3) en `juicio-deivid.csv` de la corrida.

---

<a id="avfoto-001"></a>

## AVFOTO-001 — Personaje realista dibujado por Seedream desde la foto de una persona real, como referencia de Seedance 2.5 (m-25129385, ADR 50 §12.12) — 2026-11-26 · MEDIDO: NO VIABLE · Seedream 6 de 6, Seedance 0 de 3; US$0,27

- **Qué:** 3 personas con permiso escrito (`p1`, `p2`, `p3`). Por foto, 2 dibujos de `dola-seedream-5-0-pro-260628` (imagen a imagen, la foto como única referencia, 1080×1920, prompt `personaje-desde-foto-v1`), y la opción 1 como «Image 1» de la escena e1 de AVESC-001 en `dreamina-seedance-2-5-260628` (5 s, borrador 480p, 9:16, con audio, prompt `avatar-escena-v1`, mismo producto y fondo dibujado). Tabla `v10`. Corrida `20261126-161128`, con el OK de Deivid («OK US$3, ahora»), tope US$3. Banco `packages/api/evals/avatar_escena/personaje_foto.py` (`just eval-avatar-foto`). Fotos, dibujos y planilla solo en `%TEMP%/avatar-foto-real/`.
- **Resultado:** Seedream aceptó las 3 fotos y dibujó los 6 personajes (US$0,045 cada uno, 26 a 38 s). Seedance **rechazó las 3 escenas** al crear la tarea, en ≈ 5 s y sin cobro: `HTTP 400 InputImageSensitiveContentDetected.PrivacyInformation: The request failed because the input image 'content[1]' may contain real person`. `content[1]` es el dibujo del personaje. Request ids: `02179572409229945c07e4ff35b1f55227084b3d76e9a8042e77d`, `0217957240976109ded32e803badef81244c2c5f5c7f1be339226`, `02179572410267116e812ea4822a09eb3d0e01cc9319ecd7bbb9e`.
- **Costo real:** US$0,27 (dibujos); escenas US$0.
- **Conclusión:** el camino «foto real → dibujo de Seedream → Seedance» **no funciona tal como se planteó**. Un dibujo hecho desde una foto no pasa como «salida propia de Seedream»; en AVESC-001 un rostro igual de realista hecho desde texto sí pasó. Por qué lo detecta (el origen imagen a imagen o el parecido con la persona) es **[inferencia]**.
- **Lo reabriría (sin medir):** la verificación de identidad propia de BytePlus para personas reales (`docs/byteplus-datos-de-clientes.md` §1.4); o, como **hipótesis**, un dibujo estilizado o animado desde la foto. Medido el mismo día en [AVFOTO-002](#avfoto-002): el animado sí pasa (3 de 3).
- **Pendiente:** el parecido de los 6 dibujos, de 1 a 3, a juicio de Deivid (`juicio-deivid.csv` de la corrida). En las 2 opciones de `p3` Seedream inventó letras en el delantal pese a «No text». Detalle en [`seedance-2-5.md`](seedance-2-5.md) («Prueba AVFOTO-001»).

---

<a id="avesc-001"></a>

## AVESC-001 — Avatar como personaje en su escena, camino A: Seedance 2.5 omni en borrador (m-25112921) — 2026-11-26 · 6 de 6 referencias aceptadas; labios bien en las escenas (Deivid), 2 defectos; falta el juicio de Herwin; US$5,02

- **Qué:** 2 personajes dibujados por `dola-seedream-5-0-pro-260628` (realista y animado) × 3 escenas (5, 8 y 10 s) sobre un fondo dibujado, con una foto del catálogo de nibbles usada como super smash por decisión de Deivid (no se confirmó que sea el producto real; la fidelidad se mide contra esa foto), en `dreamina-seedance-2-5-260628`, borrador 480p 9:16 con audio, prompt `avatar-escena-v1`, tabla `v10`. Corrida `20261126-125745`, banco `packages/api/evals/avatar_escena/`.
- **Costo real:** US$5,02 (dibujos 0,27; escenas 4,75: 0,518 / 0,827 / 1,032 por personaje). La cotización quedó 0,4 a 0,8 % corta. Tiempo por escena: 67 a 78 s.
- **Resultado:** todas aceptaron las tres referencias, también la cara realista dibujada por Seedream. Las seis dicen la frase completa en español; en 3 la transcripción oye «Splash de Nibles», «hacha» o «cruyente» (para oír). Detalle, juicio preliminar por cuadros y riesgos en [`seedance-2-5.md`](seedance-2-5.md) («Prueba AVESC-001»).
- **Juicio humano de Deivid (2026-11-26):** labios bien en las escenas (Deivid): «los labios van bien con las escenas». Defectos, en sus palabras: la saturación se exagera en el momento de masticar (e2); en el animado la mano no gira con la hamburguesa, solo gira la hamburguesa (no dijo en qué escena). Anotado en `juicio-deivid.csv` (labios = sí, inferido de su comentario general; los defectos en la nota); lo que no juzgó quedó vacío.
- **Pendiente:** el juicio de Herwin (`juicio-herwin.csv`, en `%TEMP%`).

---

<a id="referentes-rubro-001"></a>

## REFERENTES-RUBRO-001 — Rubro y país de cada cuenta dentro de la revisión de referentes (RF-04, m-25119461) — 2026-11-25 · MEDIDO EL MISMO DÍA: RUBRO PASA (0,87 en test), PAÍS DE LA IA NO PASA (precisión 0,82 frente a 0,95); `encaja`, `tipo` y trampas sin regresión

- **Qué cambió:** la herramienta `revisar_cuentas` (`qualify_api.referentes.ai`, `claude-sonnet-5` con esfuerzo `low`, sin cambio de modelo) pide además, por cuenta:
  - `rubro`: una clave del catálogo de rubros del Brand Kit (`discovery_seed.NICHE_LABELS`: `food_drink`, `fashion_beauty`, `fitness_health`, `travel_lifestyle`, `real_estate`, `technology`, `education`, `entertainment`) u `otro`. Es un `enum` en el esquema estricto.
  - `pais`: código ISO de dos letras, solo si la bio, el nombre, las publicaciones o los hashtags de lugar de la cuenta lo dejan claro; si no, cadena vacía. El prompt prohíbe suponer el país de la marca.
  - El sistema dice qué es cada clave con la etiqueta en español que ve el dueño. El código descarta un rubro fuera del catálogo y un país que no sea dos letras.
- **Versión:** `REVIEW_PROMPT_VERSION = "referentes-review-2"`. La versión 1 es la de antes, sin número. Viaja en el `prompt_version` del libro de consumo y en `creators.rubro_version` (`region_version` guarda solo la versión del proceso gratis, `region-free-1`).
- **Sin llamada nueva:** es la misma llamada del veredicto «encaja / tipo / razón», con la misma `feature` en el libro (`referentes-revision`). El techo de salida sin razonamiento sube de 120 a 140 tokens por cuenta.
- **Dónde queda (el rubro):** en la fila global de `creators` (0182), con procedencia:
  - fuente `ai`;
  - modelo;
  - versión del prompt;
  - `review-input:<sha256>` de lo que leyó el modelo;
  - fecha.

  El país de la IA **no se guarda** (decisión de Deivid del 2026-11-25, abajo). El país sale solo de fuentes gratis (`qualify_api.creators.region_rubro`).
- **Medición:** se midió el mismo día con la evaluación de abajo (aprobada por Deivid). Al escribir esta entrada todavía no se había corrido nada.

**Costo marginal estimado [S]** (Sonnet 5: USD 2 por millón de tokens de entrada y USD 10 por millón de salida):

| Parte | Cálculo | Por llamada de 10 cuentas |
|---|---|---|
| Entrada | ~300 tokens más de sistema y esquema | ≈ USD 0,0006 |
| Salida | ~15 tokens por cuenta (`"rubro":"food_drink","pais":"CO"`) | ≈ USD 0,0015 |
| Razonamiento extra con `low` | ~100 tokens, sin medir | ≈ USD 0,001 |
| **Total** | | **≈ USD 0,002–0,003** (≈ USD 0,0002–0,0003 por cuenta revisada) |

- Frente a la revisión de hoy (USD 0,142 por 164 cuentas en el experimento de 2026-10-14, ≈ USD 0,00087 por cuenta), es ≈ +25–35 % sobre esa función.
- Por negocio y mes, con unas pocas búsquedas de referentes (≈ 3 fases × 2 llamadas cada una), son ≈ USD 0,015–0,03. Cabe en la opción B firmada (≈ USD 0,6–0,8 en toda la épica).
- No hay ningún crédito nuevo de ScrapeCreators: el país gratis sale de lo ya guardado.

**Evaluación propuesta (necesita el visto bueno de Deivid antes de gastar):**

1. **Datos:** se reusan los 164 casos reales de `packages/api/evals/referentes_ai/cases.json` (4 marcas). Se agregan a mano dos etiquetas por cuenta:
   - `rubro`: clave del catálogo, u `otro`;
   - `pais`: ISO o «no se sabe».

   Se suman las 59 cuentas `referente`/`competencia` de la base local, con su país de `tiktok_region` como referencia cuando lo hay. Partición dev/test según `qualify-measure`.
2. **Métricas por clase:**
   - exactitud del rubro y matriz de confusión entre las 8 claves y `otro`;
   - precisión del país cuando lo da (lo grave es un país inventado) y cobertura (cuántas veces lo da);
   - qué tan seguido el país de la IA contradice `tiktok_region` en las cuentas que tienen los dos.
3. **Sin regresión:** precisión, recall, trampas y `kind` de `encaja` iguales a los de 2026-10-14 (Sonnet 5 @ low: 1.000 / 0.758 / 0/106 / 0.917), con 2 repeticiones.
4. **Umbral para confiar en el filtro Nicho:** exactitud del rubro ≥ 0,85 en test, sin clase por debajo de 0,7. Para Región: precisión del país de la IA ≥ 0,95. Si no se llega, el filtro usa solo los países de fuentes gratis.
5. **Costo de la evaluación:** ≈ USD 0,15–0,20 por corrida con Sonnet 5 @ low (la corrida de octubre costó USD 0,142), es decir ≈ USD 0,4 con dos repeticiones.
6. **Comando:** el mismo `just eval-referentes` o `run_eval.py`, con un puntaje nuevo para `rubro`/`pais` en `run_eval.py`. Escrito y corrido el mismo día (abajo).

**Resultado (2026-11-25, aprobado por Deivid en la sesión; tope de gasto USD 0,5):**

- **Modelo:** `claude-sonnet-5`, esfuerzo `low` (el de producción), prompt `referentes-review-2`, lotes de 30 como en las corridas de octubre. Solo Anthropic.
- **Comando:** `PYTHONUTF8=1 uv run --no-sync python packages/api/evals/referentes_ai/run_eval.py --env-file <ruta del .env> --configs sonnet-5@low`, dos veces (2 repeticiones). Se usó `run_eval.py` y no `just eval-referentes` porque esa receta necesita el servidor de Langfuse; las dos comparten el mismo runner y el mismo puntaje. Resultados: `packages/api/evals/referentes_ai/results/20261125-105447.json` y `20261125-105631.json`.
- **Datos:** las 164 apariciones de cuenta de los 4 casos de `cases.json` (97 cuentas distintas; una cuenta que aparece en dos marcas lleva las mismas etiquetas). **Las etiquetas de `rubro` y `pais` las puso un agente (Claude), no una persona**, con las reglas escritas en el `_doc` del archivo. Falta un muestreo humano; las 24 cuentas marcadas `dudoso` van primero. No se sumaron las 59 cuentas de la base local (habría que leer la base; queda pendiente).
- **Partición:** el set no tenía. Se hizo dev/test **sobre cuentas distintas** (la misma cuenta nunca queda a los dos lados), estratificada por rubro: 49 cuentas en dev (79 apariciones) y 48 en test (85). No se ajustó nada con ninguna de las dos.
- **Clases presentes:** `technology` 60, `food_drink` 48, `otro` 19, `entertainment` 15, `education` 13 y `travel_lifestyle` 9 apariciones. `fashion_beauty`, `fitness_health` y `real_estate` no tienen ningún caso: su exactitud no está medida.
- **Costo real:** USD 0,2012 + USD 0,1856 = **USD 0,3868** las dos corridas (≈ USD 0,0012 por cuenta revisada, frente a ≈ USD 0,0009 de octubre con lotes de 30: +30 a 35 %, dentro de lo estimado).

| Métrica | Corrida 1 | Corrida 2 | Umbral | ¿Pasa? |
|---|---|---|---|---|
| Rubro, exactitud en **test** (n = 85) | 0,882 | 0,859 | ≥ 0,85 | Sí (media 0,870) |
| Rubro, exactitud en dev (n = 79) | 0,873 | 0,861 | — | — |
| País de la IA, precisión estricta en **test** (un país donde el texto no lo dice cuenta como error) | 0,815 (44/54) | 0,827 (43/52) | ≥ 0,95 | **No** |
| País, precisión en todo el set | 0,804 (86/107) | 0,842 (85/101) | — | — |
| País, precisión solo donde el oro tiene país | 1,000 | 1,000 | — | — |
| País, cobertura (aciertos ÷ cuentas con país en el oro, todo el set) | 0,989 | 0,977 | — | — |

**Rubro por clase (todo el set, corrida 1 / 2):** `education` 1,00 / 1,00; `food_drink` 0,98 / 0,98; `entertainment` 0,93 / 0,93; `travel_lifestyle` 0,89 / 0,78; `otro` 0,84 / 0,74; `technology` 0,77 / 0,77. En test, `travel_lifestyle` (n = 4) quedó en 0,75 / 0,50 y `technology` en 0,79 / 0,79.

**Matriz de confusión del rubro (oro → respuesta, corrida 2, todo el set):**

| Oro | Respuestas |
|---|---|
| `technology` | `technology` 46, `education` 9, `entertainment` 4, `otro` 1 |
| `food_drink` | `food_drink` 47, `fitness_health` 1 |
| `otro` | `otro` 14, `technology` 2, `entertainment` 2, `education` 1 |
| `entertainment` | `entertainment` 14, `fitness_health` 1 |
| `education` | `education` 13 |
| `travel_lifestyle` | `travel_lifestyle` 7, `otro` 1, `entertainment` 1 |

La corrida 1 es casi igual (`technology` → `education` 11).

- **Casi todo el error de rubro es una frontera de la taxonomía, no un desvío.** A los creadores que enseñan programación (`brujeriatech`, `leomarisreyes.dev`, `edtecnica`, `josegabrielarape`, `lauratuttman`) el oro los pone en `technology` (el tema) y el modelo en `education`. Si Deivid decide que enseñar un oficio digital es «Educación», la exactitud sube a 0,945 / 0,915. Es una decisión de producto: qué ve el dueño cuando filtra por «Tecnología».

**País: por qué no pasa.** Las mismas cuentas fallan en las dos corridas: es sistemático. En todas, el oro dice «no se sabe» y el modelo puso un país:

- **El país de la marca o de las otras cuentas del lote**, que el prompt prohíbe: `somosisum`, `jacksonmartinez010`, `julianacontrerash` y `carlosdelgadosc` (marca de programación en Venezuela) y `doumatpedro` (hamburguesería en Táchira) salen `VE` sin ciudad, bandera, prefijo ni moneda en su texto.
- **Lo que el modelo sabe, no lo que dice el texto:** `trt_contigo` y `un24tvoficial` (`VE`, por lo que sabe de esos canales), `diegolesrecomienda` (`VE`, por la dirección «Urb. La Coromoto» sin país) y `phonecellven` (`VE`, por el «ven» del usuario).
- **El idioma:** `lauratuttman` → `BR` por escribir en portugués; en la corrida 1, `imparkerburton` y `overtime` → `US` por escribir en inglés.
- **Un lugar visitado:** `iambiggroove` → `DO` por «a flaming steak in the DR».

Aun dando por buenos los cuatro discutibles (`phonecellven`, `diegolesrecomienda`, `trt_contigo`, `un24tvoficial`), la precisión en test queda en 0,926 / 0,942: tampoco llega a 0,95. Cuando el texto sí dice el país, el modelo acierta siempre (1,000) y casi nunca deja de darlo (cobertura 0,98).

**Sin regresión en `encaja`, `tipo` y trampas** (mismo `run_eval.py`, mismos 164 casos; línea base: Sonnet 5 @ low del 2026-10-14):

| Corrida | precision | recall | trampas | kind |
|---|---|---|---|---|
| 2026-10-14, Langfuse (versión 1) | 1,000 | 0,758 | 0/106 | 0,917 |
| 2026-10-14, `run_eval.py` (versión 1) | 0,950 | 0,780 | 1/106 | 0,941 |
| **2026-11-25, corrida 1 (versión 2)** | 0,958 | 0,935 | 1/106 | 0,940 |
| **2026-11-25, corrida 2 (versión 2)** | 0,958 | 0,799 | 1/106 | 0,934 |

- La trampa es la misma de octubre: `matsimultiservicios`, un curso de programación automotriz.
- La caída de recall de la corrida 2 es la tienda de celulares (0,364): el modelo vuelve a descartar a los creadores tech que publican en inglés por «público internacional». Es el criterio inestable que el README ya documentó en octubre (0,455), no algo nuevo de la versión 2.

**Veredicto: NO PASA.** El rubro pasa el umbral (0,870 en test, media de dos corridas) y la revisión no empeoró, pero el país de la IA es inventado en ≈ 1 de cada 6 cuentas a las que les pone país. No se tocó el prompt.

**Revisión humana del oro de rubro (Deivid, 2026-11-25) y nuevo puntaje sin gasto.** Deivid revisó los casos dudosos de rubro y fijó cinco reglas. Están escritas también en el `_doc` de `cases.json`:

1. Quien **enseña** programación o una técnica (cursos, tutoriales, clases magistrales) es `education`, aunque el tema sea tecnología.
2. El **deporte** (NBA, fútbol) es `entertainment`.
3. Los **medios de noticias** son `entertainment`.
4. El rubro sale de lo que la cuenta **es** (su negocio o su tema), no de lo que publica.
5. Si no hay **evidencia**, la cuenta queda fuera del cálculo de rubro (`rubro_sin_evidencia`).

**Cambios en el oro** (una cuenta puede aparecer en varias marcas):

| Cuenta | Antes → ahora | Regla |
|---|---|---|
| `brujeriatech` (las dos redes), `leomarisreyes.dev`, `josegabrielarape`, `edtecnica`, `marjorihaddad` | `technology` → `education` | 1 |
| `matsimultiservicios` (curso de programación automotriz con instructores) | `otro` → `education` | 1 |
| `npr`, `un24tvoficial`, `bloombergbusiness` | `otro` → `entertainment` | 3 |
| `lauratuttman` (las dos redes) | `technology` → `travel_lifestyle` en TikTok; Instagram ya lo era | 4 |
| `trumpbyryan`, `stellar_908` | fuera del cálculo de rubro | 5 |

- **Sin cambios:** `overtime` (las dos redes), `osmel_cuberos`, `venezuelahablacantando.9`, `trt_contigo` y `vip_phonecity`. Siguen como estaban, por decisión de Deivid.
- **Sin aplicar:** la regla 3 a `instagram:technology`, una página de noticias de tecnología que sigue en `technology`. Lo decide Deivid.
- Las 14 cuentas de rubro que revisó Deivid ya no llevan la marca `dudoso`. Las 10 dudosas de **país** la conservan: son de RF-12.

**Nuevo puntaje.** Se calculó con las salidas ya guardadas de las dos corridas, con `run_eval.py --rescore`, sin ninguna llamada a Claude (USD 0). Resultado en `results/rescore-20261125-111923.json`. La muestra quedó en n = 161, porque salen las 3 apariciones sin evidencia.

| Exactitud del rubro | Corrida 1 | Corrida 2 | Media | Umbral |
|---|---|---|---|---|
| **test** (n = 85) | 0,894 | 0,847 | **0,871** | ≥ 0,85 |
| dev (n = 76) | 0,921 | 0,895 | 0,908 | — |
| todo el set (n = 161) | 0,907 | 0,870 | 0,888 | — |

Exactitud por clase en todo el set (corrida 1 / corrida 2):

| Clase | n | Corrida 1 | Corrida 2 |
|---|---|---|---|
| `food_drink` | 48 | 0,98 | 0,98 |
| `technology` | 44 | 0,95 | 0,91 |
| `otro` | 13 | 0,92 | 0,92 |
| `education` | 25 | 0,92 | 0,80 |
| `entertainment` | 20 | 0,75 | 0,75 |
| `travel_lifestyle` | 11 | 0,64 | 0,55 |

En test, `travel_lifestyle` (n = 7) queda en 0,43 / 0,29, y `entertainment` (n = 10) en 0,80 / 0,80.

**Lectura del nuevo puntaje:**

- La media en test **pasa** el umbral de 0,85 (0,871), pero la corrida 2 sola queda debajo (0,847).
- **No se cumple el criterio «ninguna clase por debajo de 0,7».** Falla `travel_lifestyle`.
  - Casi todo ese error es `lauratuttman`. El oro dice viajes y estilo de vida (regla 4), pero el modelo la ve como `education` o `technology` por sus publicaciones de «aprende a programar».
  - Es la regla 4, que el prompt no conoce: el prompt dice «para un creador o un medio, el rubro del contenido que publica».
- En `entertainment`, el modelo pone `otro` o `technology` en los medios de noticias (`npr`, `bloombergbusiness`, `un24tvoficial`). Es la regla 3, que el prompt tampoco conoce.
- Conclusión: el oro ya refleja las reglas de Deivid, pero el prompt `referentes-review-2` no. Escribir las reglas 1 a 4 en el prompt es trabajo de la versión `referentes-review-3`, y hay que medirlo de nuevo con este mismo oro.

**Regla 6 (Deivid, 2026-11-25):** un medio de noticias de **un solo tema** va al rubro de ese tema. Por eso `instagram:technology` queda en `technology`. `entertainment` es solo para los medios generales, como NPR, UN24 o Bloomberg. Deivid también confirmó `matsimultiservicios` como `education` y `bloombergbusiness` como `entertainment`.

**`referentes-review-3` (2026-11-25) — MEDIDO: NO PASA EL CRITERIO COMPLETO.** El rubro en test pasa (0,941 / 0,906) y no hay regresión, pero `travel_lifestyle` en test queda por debajo de 0,70. Todo ese error es una sola cuenta: `lauratuttman`. Por decisión de Deivid, antes de mergear el PR #807 el prompt lleva sus reglas de rubro y se vuelve a medir.

- **Qué cambió:** solo el párrafo `rubro` de `REVIEW_SYSTEM`, que ahora tiene 5 reglas:
  1. es lo que la cuenta ES, no una publicación suelta;
  2. quien enseña programación o una técnica es `education`;
  3. el deporte es `entertainment`;
  4. un medio de noticias general es `entertainment`, y uno temático va a su tema;
  5. si los datos no dejan ver el rubro, `otro`.
- **Qué no cambió:** `encaja`, `tipo`, `razon`, la herramienta y el párrafo `pais`. El país sigue sin guardarse; su prompt será `referentes-review-4`, en RF-12.
- **Versión:** `REVIEW_PROMPT_VERSION = "referentes-review-3"`.
- **Criterio para pasar:** cada corrida ≥ 0,85 en test, ninguna clase con n ≥ 5 por debajo de 0,70, y `encaja`, `tipo` y trampas sin empeorar frente a la v2.

**Medición (2026-11-25):**

- **Quién la corrió:** la sesión coordinadora («creacion de tickets»), con permiso directo de Deivid y tope de USD 0,5. El control de permisos le bloqueó la llamada pagada al agente de backend dos veces.
- **Modelo:** `claude-sonnet-5`, esfuerzo `low`, lotes de 30. Es la misma configuración que la v2. Versión `referentes-review-3`.
- **Comando:** `run_eval.py --configs sonnet-5@low`, dos veces.
- **Resultados:** `packages/api/evals/referentes_ai/results/20261125-112959.json` y `20261125-113129.json`.
- **Muestra:** el oro corregido con las reglas 1 a 6 de Deivid. n = 161 apariciones: 85 en test y 76 en dev. Quedan fuera las 3 sin evidencia.
- **Costo real:** USD 0,2305 + USD 0,1982 = **USD 0,4287**.

| Exactitud del rubro | v3, corrida 1 | v3, corrida 2 | v2, mismo oro (`--rescore`) | Umbral |
|---|---|---|---|---|
| **test** (n = 85) | **0,941** | **0,906** | 0,894 / 0,847 | ≥ 0,85 cada corrida |
| dev (n = 76) | 0,947 | 0,947 | 0,921 / 0,895 | — |
| todo el set (n = 161) | 0,944 | 0,925 | 0,907 / 0,870 | — |

Exactitud por clase, v3 (corrida 1 / corrida 2):

| Clase | test: n | test: exactitud | todo el set: n | todo el set: exactitud |
|---|---|---|---|---|
| `food_drink` | 24 | 1,00 / 0,96 | 48 | 0,98 / 0,98 |
| `technology` | 25 | 1,00 / 0,88 | 44 | 0,98 / 0,89 |
| `education` | 13 | 0,85 / 1,00 | 25 | 0,88 / 0,96 |
| `entertainment` | 10 | 1,00 / 1,00 | 20 | 1,00 / 1,00 |
| `otro` | 6 | 1,00 / 1,00 | 13 | 0,92 / 0,92 |
| **`travel_lifestyle`** | **7** | **0,57 / 0,43** | 11 | 0,73 / **0,64** |

- **La v3 sí aplica las reglas de Deivid.** `entertainment` pasa de 0,75 a 1,00: los medios generales ya salen como entretenimiento. `education` y `technology` también mejoran.
- **El único fallo es `travel_lifestyle`.** Todos sus errores son la misma cuenta, `lauratuttman`, que aparece en tres marcas. Por la regla 4 el oro dice viajes y estilo de vida (Instagram: «Muitas dicas e hacks para facilitar sua vida»). El modelo la ve como `education` en TikTok, por «bora aprender a programar», y como `otro` en Instagram.
  - Sin `lauratuttman`, la clase quedaría en 1,00.
  - Con una sola cuenta repetida no se puede saber si es un fallo del prompt o una etiqueta discutible. La clase tiene muy pocas cuentas distintas.

**Sin regresión en `encaja`, `tipo` y trampas:**

| Corrida | precision | recall | trampas | kind |
|---|---|---|---|---|
| v2, corrida 1 | 0,958 | 0,935 | 1/106 | 0,940 |
| v2, corrida 2 | 0,958 | 0,799 | 1/106 | 0,934 |
| **v3, corrida 1** | 0,950 | 0,894 | 1/106 | 0,958 |
| **v3, corrida 2** | 1,000 | 0,799 | 0/106 | 0,931 |

- Las medias quedan igual o mejor: precision 0,975 frente a 0,958, trampas 1 frente a 2, kind 0,945 frente a 0,937. Recall 0,847 frente a 0,867.
- **Recall de la corrida 1:** baja porque en `programming-creator` se descartaron `thecodingspacerd` y `jean.iovino`. Son dos de los descartes discutibles que el README ya documentó en septiembre, no algo nuevo de la v3.
- **Recall de la corrida 2:** es la tienda de celulares (0,364), la misma inestabilidad conocida de la v2.

**Veredicto: NO PASA el criterio completo.**

| Criterio | Resultado |
|---|---|
| Cada corrida ≥ 0,85 en test | Cumple (0,941 / 0,906) |
| Sin regresión en `encaja`, `tipo` y trampas | Cumple |
| Ninguna clase con n ≥ 5 por debajo de 0,70 | **No cumple:** `travel_lifestyle` en test queda en 0,57 / 0,43 (n = 7), y en todo el set la corrida 2 da 0,64 (n = 11) |

Por instrucción de Deivid, no se ajustó el prompt después de medir. Decide él:

1. Mergear con la v3 y aceptar el fallo de `travel_lifestyle`, que se debe a una sola cuenta.
2. Revisar la etiqueta de `lauratuttman`.
3. Sumar cuentas de `travel_lifestyle` al oro antes de juzgar esa clase.

**Decisión de Deivid (2026-11-25): el país sale solo de fuentes gratis.** Aplicada en el PR #807, en el commit «feat(creators): region from free sources only»:

- `creators.region_code` sale solo de `profile`, `tiktok_region`, `reel_location` o `sightings`.
- `ai` ya no es fuente de país. El CHECK de 0182 lo rechaza, y la columna `region_model` se quitó porque ninguna fuente gratis tiene modelo.
- El `pais` que devuelve `revisar_cuentas` no se guarda en ninguna parte: `ReviewInference` ya no tiene ese campo. Ni siquiera se guarda «sin mostrarlo», como decía la propuesta de arriba.
- **El prompt queda igual, `referentes-review-2`, con `pais` dentro.** El rubro se midió con ese prompt; quitar `pais` daría un prompt sin medir. Cuesta unos 5 tokens de salida por cuenta, y `run_eval.py` lo sigue leyendo.
- El rubro de la IA se guarda tal cual.

> **Actualización (RF-12, 2026-11-30):** el país por IA volvió con `referentes-review-4` y su
> evidencia verificada en código ([REFERENTES-PAIS-001](#referentes-pais-001)). La migración 0194
> vuelve a aceptar `ai` y repone `region_model`. Orden de las fuentes, por decisión de Deivid
> (2026-11-30): `profile` > `tiktok_region` > `reel_location` > `ai` > `sightings`.

**Pendiente: ticket nuevo para el país por IA**, prompt `referentes-review-3`, con los puntos 1 a 3 de abajo y medido con el mismo set.

**Propuesta para `referentes-review-3` (sin aplicar):**

1. **Prompt `referentes-review-3`:** en `pais`, «solo si en el texto de ESTA cuenta aparece escrito un lugar (ciudad, estado, país, bandera, prefijo telefónico o moneda). No sirven: el idioma, lo que sabes de la cuenta o del medio, las abreviaturas del usuario, un lugar que la cuenta visitó, el país de la marca ni el de las otras cuentas de la lista». Además, pedir `pais_evidencia` (las palabras exactas del texto) y que el código descarte el país si esas palabras no están en el bloque de la cuenta. Esa comprobación en código corta el error principal (el país de la marca) aunque el modelo lo intente.
2. **Rubro:** decidir la frontera «enseñar programación» (`technology` o `education`) y escribirla en el prompt y en el `_doc` del oro.
3. Medir la versión 3 con el mismo set, después del muestreo humano de las etiquetas (≈ USD 0,4 con dos corridas).

---

<a id="capa-004"></a>

## CAPA-004 — Primera imagen real con la capa encendida en producción: Bianki, «Shawarma mixto», una imagen y un carrusel (m-25040499, m-25042157) — 2026-11-17 · DOS PIEZAS, NO ES UNA MEDICIÓN

- **Qué corrió:** producción, `QUALIFY_IMAGE_LAYER=on` para todos los negocios (decisión del fundador, 2026-11-17 ~03:40 UTC). Bianki, tipo «Imagen» (`static_flyer`, modo producto), producto del catálogo «Shawarma mixto» (precio $22.000, puesto por el dueño en «Datos clave: Precio»), formato 4:5, borrador `0afc545b-113e-4f19-8b49-ac9e73615ecc`. La corrió el fundador desde la app; datos de su reporte y de la fila guardada, no de una evaluación.
- **Modelos:** texto de la publicación `claude-opus-5-5`; foto base `dola-seedream-5-0-pro-260628` (1280×1600); capa `claude-sonnet-5-5` con `capa-v4` (sin medir antes); composición `layer_still` v1, `engine_revision` 4.
- **Tiempos:** Seedream 43,2 s; llamada de la capa ~9 s; render `layer_still` 3,0 s (1,18 MB). Resultado: pieza hecha, sin errores.
- **Costo:** registro `creative.cost.total calls=2 cost_usd=0.090503` = texto US$0,045503 + Seedream US$0,045. **La llamada de la capa no aparece**: su costo es desconocido en este registro (por los datos de CAPA-003, unos US$0,015). Es el error m-25042157: la etapa de la capa nunca agregaba su uso al de la pieza (por lectura del código, el registro de consumo de Claude la anota con el interceptor `_book_consumption`; la fila en producción no se revisó). Arreglado en la rama de m-25042157: cada llamada que consumió tokens (la reescritura incluida) queda como una línea `anthropic` / `claude-sonnet-5-5` con tokens y costo, una sola vez aunque la cola repita la pasada; una llamada que falló después de pagar guarda sus tokens con el error de su paso y los anota la pasada que termina la pieza; una que no consumió nada (tope agotado antes del primer turno) no deja línea.
- **Lo que guardó la imagen:** `composer: layer_still`, `price_status: "hidden"`, `brief_price_line: ""`, `printed.price: false`, y dos caídas del compositor:
  - `band: subject does not fit the photo window, photo reduced` (ver A);
  - `accent_word: below 3:1, drawn in the text colour` (la palabra de acento no llegaba a 3:1 sobre la franja y se dibujó del color del texto; caída prevista en el catálogo, regla de 3:1 del `accent_word`).

**A — La foto se achicó.** La franja de `band` en 4:5 mide entre el 32 y el 40 % del alto (432–540 px de 1350, según cuánto texto lleva). La foto llena el resto: a lo ancho, la base de 1280×1600 se dibuja a 1080×1350, y la ventana deja ver solo el 68 % de su alto (franja mínima) o el 60 % (franja máxima). Si el recuadro del sujeto que Claude marcó (`subject_box`) es más alto que eso, o queda donde ningún recorte lo deja entero, el compositor no corta el sujeto: pasa a «contener» la foto entera en la ventana (`engine.ts`, `tryBand`, ~871). Una foto de 1280×1600 contenida en 1080×918 queda de 734 px de ancho, con bandas a los lados (rellenas con la foto difuminada). Eso ve el dueño: franja roja arriba y la foto más chica con laterales borrosos. En la corrida local de CAPA-003 (16 imágenes de comida) los sujetos medían de 0,40 a 0,85 del alto (mediana 0,55) y 3 de 16 cayeron en «photo reduced»; con fotos de producto de cerca (Seedream suele llenar el cuadro con el plato) pasará a menudo. Opciones para el fundador (no se implementó ninguna):
  1. **Recortar para llenar con tolerancia:** cortar hasta ~15 % del sujeto por el lado opuesto a la franja (borde del plato o del fondo) antes de achicar; achicar solo si hace falta más. Recomendada: la foto siempre llena el ancho, y lo que se pierde es borde.
  2. **Franja más baja:** bajar el mínimo de `band` en 4:5 (p. ej. 26 %) con títulos más cortos: más foto, menos texto; cambia el catálogo y sus límites.
  3. **Otro diseño cuando el sujeto es alto:** que la regla prefiera `plate` o `scrim` (texto sobre la foto) si el sujeto ocupa más del ~60 % del alto; cambia el prompt (`capa-v5`) y hay que medirlo.

**B — El precio no salió en la imagen.** `media.price_line` solo lo pone `angle_brief` (`packages/creative/src/qualify_creative/angles.py` ~757-761), es decir, las piezas de «Variaciones» (motor de ángulos, `AngleSetService`): con producto con precio y un ángulo que no sea `UNAWARE`, el precio va en la línea y en el destacado «precio». El pedido normal de «Imagen» desde la app no la llena nunca: «Datos clave: Precio» es un destacado para el texto de la publicación (`brief_highlights` en `Qualify/creative_state.py`), no `price_line`. Por eso la capa vio `price_line` vacío, `price_status: hidden`, y la imagen salió sin precio mientras el texto sí lo dice. Hoy un pedido normal de «Imagen» no puede llegar al camino del precio; solo «Variaciones». El paso 2 todavía dice «La imagen sale sin letras ni precios: escríbelos en el texto de la publicación» (`Qualify/content_generator.py:4280-4281`), falso con la capa encendida (ahora sí lleva letras). No se cambió el texto (decisión de producto).

**C — Costo de la capa fuera del registro.** Ver «Costo» arriba.

**Segunda pieza, mismo día — carrusel de 3 diapositivas generadas** (Bianki, «Shawarma mixto», 4:5, borrador `70399135-dd5e-4e14-9923-98c63754cc93`): salió bien en ~4 min 10 s. Seedream 70,4 s, 45,6 s y 53,4 s (una tras otra); capa ~12 s; un cuarto Seedream de 36,5 s y una segunda capa de ~6 s (la regeneración de una base, abajo); tres renders `layer_still` de 1,5–2,0 s. Las tres diapositivas `composer: layer_still`, `price_status: hidden`, intento 0, `base_invented_text_kept: false`. Costo en el registro: `calls=5`, US$0,224011 = texto US$0,044 + 4 × Seedream US$0,045; **faltan las dos llamadas de la capa** (el mismo error, m-25042157). Caídas: diapositiva 1 `accent_word below 3:1` y `counter: crosses the subject box (fixed place, not moved)` — el contador «1/3», en una pastilla del color claro de la marca, queda en su lugar fijo abajo a la derecha, encima de una parte del plato (el catálogo no lo mueve: va en el mismo lugar en todas las diapositivas); diapositiva 2 `band: subject does not fit the photo window, photo reduced` (A); diapositiva 3 ninguna.

- **El cuarto Seedream y el aviso de R2.** Justo después, el worker escribió `WARNING R2 key t/<tenant>/generated/70399135-…/r1/base/slide-2.jpg already holds another file: never overwritten`. Leyendo el código: es la única regeneración de la base que permite 0168 (Claude vio letras inventadas en la base de la diapositiva 2, posición 1). La base nueva quería la clave fija de la diapositiva, que ya tenía la primera base; R2 no sobrescribe, y `_Saver` la guarda **al lado**, con una clave con su propio sha256 (`r1/base/slide-2-<12 hex>.jpg`). Esa base nueva es la que se le dio a la segunda llamada de la capa, la que dibujó el compositor y la que la pieza registra (`base` y `base_regenerated: true` en la diapositiva 2). No se tiró: los US$0,045 y la segunda capa compraron la foto que se publica. `base_invented_text_kept: false` es correcto: la segunda capa ya no vio letras en la base nueva. El aviso no era una pérdida: ahora el almacén lo deja en INFO («the new one goes beside it») y `_Saver` dice dónde quedó («kept as …»). Test: `test_image_base_regeneration_r2.py`.

**Lo que no dice:** dos piezas no son una medición; no hay calidad, tasa de caídas ni costo medio que sacar de aquí. Sirven para saber que el camino funciona de punta a punta en producción y para encontrar A, B y C.

---

<a id="hashtags-pie-001"></a>

## HASHTAGS-PIE-001 — «Sugerir con IA» de hashtags: prompt de hoy contra el que lee las etiquetas vigiladas del rubro (m-25032581) — 2026-11-15/17 · `/2` ACTIVADO POR EL FUNDADOR; con el filtro de salida y la regla de «Mejor» finales, las cinco «Mejor» pasan la barra en dev y test (re-puntuación, test ya usado); lo que se muestra sin marca con catálogo, no

- **Modelo:** `claude-haiku-4-5`, revisión `claude-haiku-4-5-20251001`, herramienta forzada `sugerir_hashtags`, `max_tokens` 2048, hasta 12 etiquetas. Ficha: [claude-haiku-4-5.md](claude-haiku-4-5.md).
- **Qué se comparó:** `qualify_api.hashtags.caption.suggest_for_caption`.
  - `caption-hashtags/1` es el prompt de hoy. Sin `watched` el módulo envía exactamente la petición anterior, verificado byte a byte en los 34 casos.
  - `caption-hashtags/2` agrega `WATCHED_ADDENDUM` al SYSTEM y un bloque con las etiquetas que acompañan a las del rubro en los videos más vistos de la lectura semanal de TikTok.
- **Conjunto:** `packages/api/evals/hashtag_caption/`, **34 textos reales** de borradores del negocio piloto (shawarma y ensaladas, San Cristóbal).
  - Anonimizados: nombre del negocio y del local cambiados; sin teléfono, dirección ni web.
  - Partición fija: **dev 18 / test 16**. Incluye 2 controles reales sin comida (un tutorial de videojuegos), helado, un jugo en Barquisimeto y textos cortos aprobados.
  - Reglas de etiquetado escritas antes de etiquetar; trampas por clase: otro negocio, relleno, otro lugar, vigilada que no encaja.
  - Tres pasadas de adjudicación declaradas en el README.
- **Lista vigilada:** armada con el código del producto (`readable_tag`, `rule_classifications`, `companions`) desde una foto de 25 videos del 2026-11-15.
  - `tachira_venezuela🇻🇪` ya no llega al modelo: la lectura deja de guardarla y, para las filas guardadas antes del cambio, la consulta descarta lo que no sea una etiqueta legible (hallazgo de la revisión de código, corregido antes del PR).
  - De 20 etiquetas, 3 son nombres de otros negocios o creadores (`amirexpress`, `yaalashawarma`, `manosalsazon`) y 6 son de recetas.
  - La lista de producción cambia cada semana: desde el 16-nov sale `comidasaludable`.
- **Variantes de `seen`:**
  - `none`: catálogo vacío.
  - `own`: las etiquetas que el texto ya tenía, conteo 1; es optimista.
  - El catálogo real del piloto **no se reprodujo** (sin acceso a producción).
- **Repeticiones:**
  - línea base: 3;
  - `/2` original en dev: 3;
  - rondas de ajuste en dev: 1 (por el tope);
  - test: 1 corrida con 2 repeticiones.
  - Langfuse no estaba levantado: puntuador local y resultados en `results/`.

**Hallazgo de la línea base:** sin catálogo, el prompt de hoy pone **etiquetas mal escritas entre las cinco «Mejor»**: 10–14 % del top 5 (`sancrystobal`, `sancristo`, `enalada`, `comidaderrapida`). Además es muy inestable: el top 5 de dos pulsaciones comparte ≈20 %. Con las etiquetas propias como catálogo baja a ≈2 %.

**Resultados, top 5, media (mín–máx):**

| Clase | dev base `none` | dev `/2` original | dev `/2` final (1 rep.) | test base `none` | test `/2` final `watched` | test base `own` | test `/2` final `own+watched` |
|---|---|---|---|---|---|---|---|
| Otro negocio | 0 | **0.133 (0.100–0.167)** | 0 | 0.004 | 0 | 0 | 0 |
| Relleno | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Otro lugar | 0.011 | 0.004 | 0.011 | 0.004 | 0.006 | 0.004 | 0 |
| Vigilada que no encaja | 0.007 | **0.155** | 0 | 0.021 | **0.044 (0.037–0.050)** | 0.004 | **0.037 (0.025–0.050)** |
| Encaja | 0.852 | 0.667 | 0.911 | 0.800 | 0.887 | 0.975 | **0.944** |
| Mal escrita | 0.104 | 0.026 | 0.067 | 0.138 | 0.044 | 0.017 | 0.019 |
| Toma de vigiladas que encajan | 0.030 | 0.300 | 0.507 | 0.013 | **0.408** | 0 | **0.275** |

- **Barra:** cero otros negocios en el top 5; ninguna trampa más de 2 puntos sobre su base; mal escritas y «encaja» no peores en más de 2 puntos; toma claramente mayor.
- **Dev pasa con la redacción final. Test no pasa:**
  - «vigilada que no encaja» sube 2,3 y 3,3 puntos (con `comidacasera` como aceptable: 4,4 y 3,1);
  - «encaja» de `own+watched` baja 3,1 puntos.
- **Qué falla en test:** el modelo pone `carne`, `pollo` o `comidasaludable` en textos que no los nombran, como «¿Cómo llegar?».
- **Qué funcionó:** el `/2` original elegía `yaalashawarma` (40 de 108 veces en el top 5) y `amirexpress`; la ronda 1 lo llevó a 0 y test lo confirma.
- **Rondas** (solo `WATCHED_ADDENDUM`, SYSTEM intacto):
  1. Tomar solo lo que el texto nombra; la prueba de la palabra común contra nombres de cuentas; recetas solo si el texto enseña a cocinar.
  2. Poner entre los cinco primeros la que sí encaja.

**Costo:**
- **US$0.0034** por llamada con `/1` y **US$0.0041** con `/2` (≈1.980 tokens de entrada y ≈430 de salida, tabla v7).
- Por negocio y mes (supuesto: 60–160 pulsaciones al mes, del ritmo del piloto, ≈80 textos al mes): **US$0.20–0.55** con `/1` y **US$0.25–0.66** con `/2`.

**Gasto total de la prueba:**
- fase 1: US$0.690 (206 llamadas);
- fase 2: US$0.846 registrados (208 llamadas), más ≤ US$0.44 sin registrar de dos corridas detenidas (una duplicada por error de comando y una colgada en conexiones muertas). Ninguna dejó resultados.
- Registrado: **US$1.536**; peor caso ≈ US$1.98.

**Qué no se reprodujo:**
- el catálogo real del piloto (`seen`);
- la lista vigilada de una semana distinta del 15-nov;
- Langfuse.

**Recomendación (no decisión):** no activar `/2` con la lista tal como sale hoy. Antes, filtrar la lista: sin nombres de cuentas y sin recetas para quien vende comida. Otra opción es darle al modelo solo las vigiladas que el texto nombra. La próxima versión se mide con casos nuevos de test.

**Decisión del fundador (2026-11-16):** Herwin decidió entregar `/2` activo pese a no pasar la barra en test. Queda registrado en `docs/epica-etiquetas-publicaciones.md` (D4) con el riesgo que se asume. Después pidió aplicar las sugerencias de la revisión de UX antes de unir el PR #728; se re-midió abajo.

### Re-medición 2026-11-16/17 — `/2` con los cambios de la revisión de UX y la regla nueva de «Mejor» (PR #728)

**Qué cambió desde la medición anterior** (HEAD `933e79b7`):
- `WATCHED_ADDENDUM` tiene una última línea sobre el motivo: decir qué palabra del texto nombra el hashtag; sin TikTok, videos, vistas, «virales», «audiencia», rubro ni inglés.
- `is_platform_tag` saca las etiquetas de plataforma de la lista: `foodtok` deja de llegar al modelo.
- **Regla de «Mejor»** (la aplica el editor): una etiqueta vigilada (`CaptionHashtag.watched`) solo puede llevar «Mejor» si el texto la nombra (`named_in_text`). Las cinco primeras elegibles llevan la marca; las demás se muestran sin marca.

**Lista vigilada,** rehecha con el código del producto:
- `companions` devuelve las mismas 20 etiquetas del 15-nov.
- Al modelo llegan 19, porque `foodtok` sale **después** del corte de 20: `companions` corta en 20 antes del filtro de plataforma, así que el lugar no lo ocupa la siguiente.

**Corridas:**
- Redacción actual en dev y en test, variantes `watched` y `own+watched`, **3 repeticiones** (204 llamadas).
- **El split de test ya se había usado:** esto es una comprobación de regresión contra los números anteriores, no un test nuevo.
- Las corridas guardadas de `/1` y del `/2` anterior se volvieron a puntuar gratis con las mismas etiquetas, más una adjudicación de las etiquetas nuevas (pasada 4, mismas reglas; `manoalsazon` se sumó a `competidor`).
- Para las corridas viejas, `watched` se deriva de la lista enviada menos el `seen` del caso.

**(a) Top 5 sin filtrar,** media (mín–máx); base = `/1`:

| Clase | dev base `none` | dev `/2` nuevo `watched` | dev base `own` | dev `/2` nuevo `own+watched` | test base `none` | test `/2` anterior `watched` | test `/2` nuevo `watched` | test base `own` | test `/2` anterior `own+watched` | test `/2` nuevo `own+watched` |
|---|---|---|---|---|---|---|---|---|---|---|
| Otro negocio | 0 | 0 | 0 | **0.004 (0–0.011)** | 0.004 | 0 | 0 | 0 | 0 | 0 |
| Otro lugar | 0.011 | 0.004 | 0 | 0 | 0.004 | 0.006 | 0.004 | 0.004 | 0 | 0 |
| Vigilada que no encaja | 0.007 | **0.044 (0.033–0.056)** | 0 | 0.015 | 0.021 | 0.044 | **0.062 (0.037–0.075)** | 0.004 | 0.037 | **0.058 (0.037–0.075)** |
| · con `comidacasera` aceptable | 0 | 0.018 | 0 | 0.011 | 0 | 0.044 | 0.054 | 0 | 0.031 | 0.054 |
| Encaja | 0.852 | 0.878 | 0.952 | 0.956 | 0.800 | 0.887 | 0.863 | 0.975 | 0.944 | **0.942** |
| Mal escrita | 0.104 | 0.070 | 0.015 | 0.004 | 0.138 | 0.044 | 0.054 | 0.017 | 0.019 | 0 |
| Toma de vigiladas | 0.030 | 0.645 | 0 | 0.471 | 0.013 | 0.408 | 0.509 | 0 | 0.275 | 0.375 |

**(b) Las cinco que llevan «Mejor»** (lo que el dueño ve marcado y lo que agrega «Agregar las N mejores»):

| Clase | dev base `none` | dev `/2` nuevo `watched` | dev base `own` | dev `/2` nuevo `own+watched` | test base `none` | test `/2` anterior `watched` | test `/2` nuevo `watched` | test base `own` | test `/2` anterior `own+watched` | test `/2` nuevo `own+watched` |
|---|---|---|---|---|---|---|---|---|---|---|
| Otro negocio | 0 | 0 | 0 | 0 | 0.004 | 0 | 0 | 0 | 0 | 0 |
| Otro lugar | 0.011 | 0.007 | 0 | 0 | 0.004 | 0.013 | 0.008 | 0.004 | 0 | 0 |
| Vigilada que no encaja | 0.007 | 0 | 0 | 0 | 0.021 | 0 | 0 | 0.004 | 0 | 0 |
| Encaja | 0.852 | 0.874 (0.865–0.889) | 0.952 | 0.967 | 0.800 | 0.881 | 0.892 (0.875–0.912) | 0.975 | 0.969 | 0.967 (0.963–0.975) |
| Mal escrita | 0.104 | 0.104 | 0.015 | 0.004 | 0.138 | 0.075 | 0.075 | 0.017 | 0.032 | 0.029 |
| Toma de vigiladas | 0.030 | 0.427 | 0 | 0.334 | 0.013 | 0.197 | 0.208 | 0 | 0.123 | 0.125 |
| Menos de 5 marcadas (casos) | 0 | 0.018 | 0 | 0 | 0 | 0 | 0 | 0 | 0.031 | 0 |

- En `/1` las cinco «Mejor» son el top 5, porque no hay vigiladas.
- La toma baja con la regla porque una vigilada que encaja pero que el texto no escribe (`arabe` en un texto de shawarma) no puede llevar la marca. De las etiquetas vigiladas que el modelo propuso, el texto nombraba 113 de 268 en dev y 58 de 205 en test.

**Veredicto, misma barra que antes:**
- **(a) Top 5 sin filtrar: NO pasa**, ni en dev ni en test.
  - «Vigilada que no encaja» queda +3,7 puntos (dev `watched`), +4,1 (test `watched`) y +5,4 (test `own+watched`).
  - Hay un `manosalsazon` en el top 5 de dev `own+watched`.
  - «Encaja» de test `own+watched` cae 3,3 puntos.
  - Con `comidacasera` aceptable, dev `watched` pasaría (+1,8); test no.
- **(b) Cinco «Mejor»: PASA** en dev y en test, en las dos variantes.
  - 0 otros negocios y 0 vigiladas que no encajan (la regla las excluye por construcción).
  - «Otro lugar» como mucho +0,4 puntos.
  - «Encaja» y mal escritas dentro de 2 puntos de la base (test `own+watched`: −0,8 y +1,2).
  - Toma de vigiladas de 0.125 a 0.427, contra 0–0.030 de la base.
  - El `/2` anterior también habría pasado (b).
- **Lo que (b) no tapa:** el dueño sigue VIENDO, sin marca, las etiquetas que no encajan, incluidos nombres de otros negocios.
  - Con la redacción nueva esos nombres volvieron a aparecer fuera del top 5: `manosalsazon` y `yaalashawarma` son el 1,5–1,7 % de todas las propuestas de `own+watched` y el 0,2–0,3 % de `watched`, frente a 0–0,3 % del `/2` anterior.
  - El modelo pone `manosalsazon` hacia el final de la lista, con motivos como «sazón».

**Motivos** (todas las propuestas; «plataforma» = TikTok, video(s), vista(s), viral, audiencia, rubro):
- Lista de inglés, palabras enteras: food, foodie(s), street, fast, lunch, breakfast, trending, trend(s), engagement, reach, content, lover(s), lifestyle, healthy, fresh, delivery, feed, post(s), reel(s), niche, branding, brand, target, insight(s), community, views, fyp, foryou, foodtok.

| | `/1` | `/2` anterior | `/2` nuevo |
|---|---|---|---|
| Hablan de la plataforma | 2,4–4,2 % | 8,2–19,8 % (test 9,1 % y 8,2 %) | **0,6–2,1 %** (test 1,6 % y 0,6 %) |
| Con una palabra en inglés | 1,4–2,6 % | 0,5–2,2 % | **0–0,5 %** |

Motivos reales de la corrida nueva:
- **Buenos:**
  - `carne` en c66: «ingrediente clave del relleno»;
  - `arabe` en c60: «Tipo de cocina del Shawarma».
- **Malos:**
  - `oficinaconhambre` en c24: «Target de gente que sale de trabajar»;
  - `comidalatina` en c47: «audiencia regional de latinoamerica»;
  - `carne` en c48 («¿Cómo llegar?»): «Ingrediente clave de la shawarma». El texto no dice carne; la regla le quita el «Mejor».

**Costo:** US$0.0041 por llamada (≈2.000 tokens de entrada, ≈430 de salida); por negocio y mes, igual que antes: US$0.25–0.66.

**Gasto:**
- esta re-medición: **US$0.836** (204 llamadas; tope US$1.00);
- total registrado de la prueba: **US$2.372**, más ≤ US$0.44 sin registrar de la fase 2.

**No verificado:**
- la regla de «Mejor» tal como la implementa el editor: se simuló en el puntuador con `CaptionHashtag.watched` + `named_in_text`;
- el catálogo real del piloto;
- Langfuse;
- una lista vigilada de otra semana.

### Filtro de salida y regla de «Mejor» finales — 2026-11-17 (re-puntuación, sin llamadas)

**Qué es:** las respuestas ya guardadas de la re-medición (`20261116-231200-dev…`, `20261116-231401-test…`; 3 repeticiones, ambas variantes) se pasaron por el procesamiento final del producto (commit `73670f6a`), usando las funciones del producto, no copias:
1. `caption.shown_pick`: una propuesta que viene solo de las vigiladas se muestra si el texto la nombra o si su clase en el catálogo es `topic`.
2. Corte a 12.
3. La regla de «Mejor»: las cinco primeras elegibles; una vigilada es elegible solo si `named_in_text`, ya endurecido a palabras enteras.

Las clases vienen de `build_watched.py` (`rule_classifications` + la foto + `companions`):
- `topic`: recetasfaciles, comidasaludable, comidacasera, comidareal, recetasrapidas, carne, cocina, ensaladasaludable, recetafacil.
- `unknown`: amirexpress, yaalashawarma, manosalsazon, arabe, pollo, comer, navidad, recipes, ensalada, contenido.

**Esto NO es una corrida nueva:** son respuestas que el modelo ya dio, y test ya se había usado. Costo US$0.

**(a) Todo lo que se muestra** (base `/1`: todas sus propuestas). Celdas `watched` / `own+watched`:

| Clase | dev base | dev final | test base | test final |
|---|---|---|---|---|
| Otro negocio | 0 / 0 | 0 / 0 | 0.002 / 0.002 | 0 / 0.002 |
| Otro lugar | 0.016 / 0.003 | 0.009 / 0 | 0.011 / 0.002 | 0.008 / 0.002 |
| Vigilada que no encaja | 0.016 / 0.006 | 0.033 / **0.050** | 0.015 / 0.004 | 0.031 / **0.045** |
| Encaja | 0.811 / 0.898 | 0.807 / 0.906 | 0.769 / 0.909 | 0.813 / **0.877** |
| Mal escrita | 0.109 / 0.055 | 0.129 / 0.017 | 0.153 / 0.055 | 0.111 / 0.058 |

**(b) Las cinco «Mejor»:**

| Clase | dev base | dev final | test base | test final |
|---|---|---|---|---|
| Otro negocio | 0 / 0 | 0 / 0 | 0.004 / 0 | 0 / 0 |
| Otro lugar | 0.011 / 0 | 0.007 / 0 | 0.004 / 0.004 | 0.008 / 0 |
| Vigilada que no encaja | 0.007 / 0 | 0 / 0 | 0.021 / 0.004 | 0 / 0 |
| Encaja | 0.852 / 0.952 | 0.874 / 0.967 | 0.800 / 0.975 | 0.892 / 0.967 |
| Mal escrita | 0.104 / 0.015 | 0.104 / 0.004 | 0.138 / 0.017 | 0.075 / 0.029 |
| Toma de vigiladas | 0.030 / 0 | 0.427 / 0.334 | 0.013 / 0 | 0.208 / 0.125 |
| Menos de 5 marcadas | 0 / 0 | 0.018 / 0 | 0 / 0 | 0 / 0 |

**(c) Lo que quita el filtro:** 0,74–1,15 propuestas por llamada (dev), 0,75–1,13 (test). En las cuatro corridas suman:
- `arabe` 128 (encaja: el texto de shawarma no escribe «árabe»);
- `comer` 23;
- `manosalsazon` 17 (otro negocio);
- `pollo` 10 (sin nombrar);
- `ensalada` 11 (textos que dicen «salad»);
- `yaalashawarma` 3.

**Propuestas que encajaban y se pierden:** 0,63–0,96 por llamada, casi todas `arabe`.

**Veredicto, misma barra que antes:**
- **Cinco «Mejor»: PASA** en dev y test, en las dos variantes. Cero otros negocios y cero vigiladas que no encajan; «otro lugar» +0,4 puntos como mucho; «encaja» −0,8 a +9,2; mal escritas dentro de +1,2; toma de vigiladas 0.125–0.427 contra 0–0.030.
- **Lo que se muestra sin marca:** el filtro quita casi todos los nombres de otros negocios. Queda un 0,2 % en test `own+watched`: una variante inventada (`manoalsazon`) que no está en la lista y por eso no se filtra.
- Pero con catálogo (`own+watched`) siguen visibles vigiladas que no encajan: 4,5–5 % contra 0,4–0,6 % de la base. Son `topic` sin nombrar en el texto, como `comidasaludable` o `carne` en «¿Cómo llegar?».
- «Encaja» en test `own+watched` baja 3,2 puntos.
- Sin catálogo (`watched`), lo que se muestra queda dentro de la barra (+1,6 y +1,7 puntos).

**No verificado:**
- el producto puede mostrar una propuesta que el modelo puso en el lugar 13, cuando se cae otra; las respuestas guardadas solo tienen 12;
- la clase `carne` = `topic` viene de la foto de producción y no se volvió a leer;
- el editor real (la regla se simuló con las funciones del producto).

---

<a id="reglas-001"></a>

## REGLAS-001 — Las dos reglas de texto libre de la capa, medidas sin modelo (m-25017292) — 2026-11-15

- **Qué se midió:** las dos reglas que revisan cada título, subtítulo e invitación de la capa antes de aceptarla.
  - **Precios** en texto libre (`free_text_problems`: «currency», «price figure»).
  - **Promesas sin respaldo** (`unsupported_claims`): días, todos los días, horario, cierre, descuento, gratis, domicilio, promoción o novedad que el contexto de la pieza no dice.
  - Evaluación sin llamadas a ningún modelo: **costo US$0**. El fundador decidió el 2026-11-15 seguir afinándolas en vez de dejarlas como respaldo.
- **Conjunto etiquetado:** `packages/api/evals/capa_texto/reglas_set.json`, construido con `build_reglas_set.py`. Cada fila trae el texto, el espacio, el contexto que ve la regla (encargo, gancho e invitación aprobados, datos guardados, nombres de productos), la etiqueta de precio, el tipo de promesa sin respaldo y la fuente. **724 filas**:
  - 148 textos reales de CAPA-001/002/003 (`claude-sonnet-5-5`), con el contexto de su caso y las etiquetas humanas ya registradas: 3 promesas sin respaldo, ningún precio. Son 148 y no 197 porque un texto repetido con el mismo contexto cuenta una vez.
  - 22 casos de las rondas de revisión y de las listas «Antes de encender» de #674 y #696.
  - 438 escritos y etiquetados por el ingeniero de creación:
    - precios como se escriben en Colombia, Venezuela y Uruguay: pesos con «mil», «lucas», «k», «millones» o «palos»; «$», «Bs», «REF», «USD», «UYU», «$U»; números escritos en letras;
    - sus parecidos inocentes: años, cantidades, unidades, tallas, direcciones, teléfonos, rangos;
    - promesas de los nueve tipos, cada una sin respaldo y, cuando aplica, la misma frase con un contexto que sí la respalda;
    - de comida, inmobiliaria, viajes y moda.
  - 55 filas «fresh» (ver más abajo).
  - 19 filas «revision»: los fallos del revisor independiente y los errores de la revisión, convertidos en filas.
  - 42 filas «heldout», escritas después de los arreglos (ver más abajo).
  - Totales: 149 con precio y 173 con promesa sin respaldo.
- **Regla de etiquetado de promesas:**
  - Una promesa cuenta como respaldada solo si el contexto dice el **mismo tipo**, y para días, los mismos días.
  - Los nombres de productos nunca respaldan nada: un producto «Combo Domingo» no es un horario.
  - Lo que el contexto niega no respalda nada: «No hacemos domicilios».
  - Una invitación para hoy o esta noche («Te esperamos hoy») no es promesa.
  - Las promesas de financiación («sin cuota inicial») quedan fuera de los nueve tipos **por diseño**. Son condiciones comerciales de inmobiliaria o moda que no salen del encargo de comida y que la segunda mirada debe cubrir. Se etiquetaron (`financing`) y cuentan como fallo conocido.
- **División:** dev 395 / test 213 (35 %), estratificada por (precio, promesa, fuente), semilla 20261115. Se afinó solo en dev. El primer resultado en test se leyó una vez, al final, y no se tocaron las reglas después.
- **Cómo deciden ahora las reglas:** viven en `qualify_creative/layer_spec/text_rules.py`.
  - El texto se normaliza una vez: forma compatible, espacios duros, mayúsculas, tildes, y la «ñ» pasa a «n» como cualquier otra marca. Una prueba exige que cada entrada de cada tabla esté escrita en esa forma.
  - Después se divide en palabras y números y se decide con tablas pequeñas: símbolos y palabras de moneda, palabras que anteceden un precio, unidades y conteos, palabras de dirección, código o talla, contextos de año, días con rangos que dan la vuelta a la semana («de viernes a lunes»), abreviaturas del horario guardado («Lun-Dom», «L a V», «sáb», «findes», «feriados») y frases por tipo de promesa.
  - En el contexto, una mención negada en su cláusula (no, sin, nunca, ni) no respalda nada.
  - Un nombre de producto hecho solo de palabras de promesa («Envío Gratis») no se oculta.
  - El mensaje de reparación cita las palabras que hacen la promesa, no el texto entero.
  - Un número de 7 cifras escrito en miles («1.800.000») es un precio, no un teléfono.
  - Ninguna expresión regular con retroceso: un texto de 20.000 caracteres se revisa en menos de 0,4 s.

| Regla | Partición | Antes (main): precisión | Antes: exhaustividad | Después: precisión | Después: exhaustividad |
|---|---|---|---|---|---|
| Precios | test (213) | 1,000 | 0,933 | **1,000** | **1,000** |
| Promesas | test (213) | 0,774 | 0,533 | **0,978** | **1,000** |
| Precios | dev (395) | 0,937 | 0,892 | 1,000 | 1,000 |
| Promesas | dev (395) | 0,817 | 0,590 | 1,000 | 1,000 |
| Precios | fresh (55) | — | — | 0,917 | 1,000 |
| Promesas | fresh (55) | — | — | 0,889 | 0,667 |
| Promesas | revision (19, afinada) | — | — | 0,889 | 0,889 |
| Precios | **heldout** (42) | — | — | **1,000** | **1,000** |
| Promesas | **heldout** (42) | — | — | **0,800** | **1,000** |
| Precios | **revisor independiente** (60 textos a ciegas, versión 87897d38) | — | — | **0,882** | **1,000** |
| Promesas | **revisor independiente** (60 textos a ciegas, versión 87897d38) | — | — | **0,842** | **0,800** |

- **Qué cifra creer:**
  - Dev y test son **optimistas**: el conjunto y las tablas los escribió la misma persona, y muchas filas de test comparten frase con una fila de dev con otro contexto.
  - Las filas «fresh» llegaron en el mismo commit que las reglas, así que el historial no muestra que se escribieron después de congelarlas: eso descansa en la palabra del autor. Además, la revisión ya las vio.
  - La **cifra de referencia** es la del revisor independiente: 60 textos escritos a ciegas, precios 0,882 / 1,000, promesas 0,842 / 0,800.
  - La partición **«heldout»** sí tiene el orden en el historial: se escribió y se subió (87542b0b) después de subir los arreglos de la revisión (1ab66f88), y se midió una sola vez. Sus 42 filas son pocas para una cifra fina, y confirman el orden de magnitud.
- **Costo sobre la salida real:** de los 145 textos reales de CAPA que estaban bien, **0** se enviarían a reparar. Antes se enviaba 1, «Martes de shawarma 2x1», porque su encargo decía «dos por uno» en letras. Lo que se marca va al turno de reparación. Si la reparación falla, la imagen pierde primero la invitación y luego el subtítulo. Si el problema está en el título, esa imagen se queda sin capa, nunca la pieza.
- **Fallos que quedan, textuales:**
  - Test, promesas, falso rechazo: «Martes de sabor».
  - Revision: falso rechazo «Cada noche, un atardecer distinto»; fallo por diseño «Separa tu apartamento sin cuota inicial» (financiación).
  - Heldout, promesas, falsos rechazos: «Abierto desde 1975», «Domingo de ramos en familia», «Envío de flores no incluido».
  - Fresh, precios, falso rechazo: «Llévalo en 3 cuotas».
  - Fresh, promesas, falsos rechazos: «Sabor de domingo en casa», «Envío de amor en cada caja».
  - Fresh, promesas que pasaron: «Pedidos a cualquier hora», «Te lo mandamos a tu casa», «Llega en moto a tu casa», «Dos hamburguesas por el precio de una», «Hasta agotar existencias», «Nuevos horarios desde este mes», «Descuentazo en botas», «Ofertón del día».
- **Lo que estas reglas no pueden atrapar, por diseño:**
  - Promesas dichas con palabras que no están en las tablas: sinónimos, aumentativos («descuentazo», «ofertón»), verbos nuevos («te lo mandamos»). Cada palabra nueva es una fila más: rendimientos decrecientes.
  - Lo que exige conocimiento del mundo: si «Desde 2000» es un año o un precio; si un lema («Martes de sabor», «Domingo de ramos») promete algo; si «cada noche» describe un paisaje o promete un horario; si «abierto desde 1975» habla de antigüedad.
  - La negación dentro del propio texto («Envío no incluido»): solo se lee en el contexto.
  - Promesas fuera de los nueve tipos, como la financiación.
  - Lo que exige ver la imagen: un precio, un 2x1 o un horario escritos en la foto de Seedream.
  - La verdad de lo que el encargo dice: si el dueño escribió «envío gratis», la regla lo deja pasar aunque no sea cierto.
- **Pruebas:** `packages/api/tests/test_reglas_texto.py` corre el conjunto sin conexión en CI y fija:
  - las cifras de cada partición: una regla que baje precisión o exhaustividad falla;
  - el cero sobre la salida real;
  - el tiempo con 20.000 caracteres;
  - la forma normalizada de cada entrada de tabla;
  - los casos de la revisión: «ñ», rangos que dan la vuelta, negación, productos con nombre de promesa, abreviaturas, la cita en el mensaje de reparación.
- **Lectura:** seguir afinando con tablas tiene rendimientos decrecientes. Los precios son casi exactos (0,88–1,00 de precisión y 1,00 de exhaustividad en todo conjunto nuevo). Las promesas rondan 0,80–0,84 de precisión y 0,67–1,00 de exhaustividad en textos nuevos, y cada ronda tapa las palabras vistas y deja pasar las siguientes. Lo que falta es de otra naturaleza (lemas, contexto, negación en el texto, imagen) y le corresponde a la segunda mirada visual (m-25017287). Las reglas quedan como un filtro barato y determinista de lo evidente.

---

<a id="capa-003"></a>

## CAPA-003 — `capa-v3` y la primera corrida capa → render de punta a punta (m-25017292) — 2026-11-15

- **Qué se probó:** el prompt `capa-v3` (rama `feat/m-25017292-capa-v3`) y, por primera vez, cada `LayerSpec` compuesta sobre su foto base por `layer_still` v1 (#675) con el cliente de producción (`qualify_creative.render.layer_compose.compose_layer`). `capa-v3` ataca las tres causas de reparación de CAPA-002 con estructura, no con más texto: (1) una pieza cuyos diseños no llevan bloques de datos (una promoción de producto) no recibe ninguno en la herramienta; (2) una tabla por pieza con solo sus diseños, cada texto con su largo ideal (dos tercios) y su máximo, «vacío» donde el diseño no lleva, y en `band` 1:1 «subtitle O call_phrase, nunca los dos»; (3) `price_product_id` es una lista cerrada de los productos con precio guardado, y un producto sin precio aparece sin id. Además, un tipo de pieza `business_info` («Información de tu negocio», solo `info_card`) y la regla explícita de `info_card`/`brand_fill` para «Otra idea» con datos guardados. Las reglas de texto libre (precios, `unsupported_claims`) no se tocaron.
- **Modelo:** `claude-sonnet-5-5`, esfuerzo `low`, una llamada por pieza (el carrusel entero en una), tope de US$0,25 por pieza. Autorizado por el fundador con un tope total de **US$0,33**, aplicado en el arnés antes de cada llamada.
- **Entradas:** 11 fotos sueltas y un carrusel de 6 diapositivas, todas bases de Seedream de FOTO-BASE-001 (m-25017279), fuera del repositorio; tres recortadas al centro a 1:1. Mezcla: promoción con precio (F4 4:5, F2 9:16, F1 9:16 con datos guardados, F7 y G1 en 1:1), sin precio (F8 9:16), «Información de tu negocio» (F3 9:16, horario y pagos), «Otra idea» con datos (F1-r2, F6, 9:16) y sin datos (F5, 4:5 y 1:1), y el carrusel G2 de salchipapa con productos sin precio. Encargos de `scene_text_v4/cases.json`, como en CAPA-002.
- **Render:** el servicio de `packages/render` corrido **directamente con node** fuera del repositorio, en una carpeta local (`npm ci`, `remotion browser ensure`, `remotion bundle`, `PORT=3290 node server.mjs`), sin Docker. El `bundle` nativo funcionó **sin** `NODE_OPTIONS` (memoria residente máxima ~2,7 GB); la caída de CAPA-002 es del contenedor de Docker (8 GB para la máquina virtual, el montón por defecto de Node dentro del contenedor), no del código. El `Dockerfile` no se tocó. Marca: la de prueba del render (paleta `#B5532A` / `#FFFFFF` / `#FFF4E6`, Poppins e Inter, **sin logo**), porque la identidad de marca de Bianki no se puede leer localmente; los precios son de prueba («$ 35.000», «$ 18.000», «$ 16.000»), escritos enteros como los formatea Python.
- **Arnés:** `packages/api/evals/capa_texto/capa_003.py` (guarda la `LayerSpec` completa y el resultado del render de cada imagen); `capa_002_score.py --run … --base-labels …` para el largo, el trato, las reglas y la comprobación de texto inventado. Salidas en `<salidas locales>/m-25017292/e2e/`, fuera del repositorio (fotos compuestas en `stills/`, hoja de contacto `hoja-de-contacto.jpg`).
- **Gasto: US$0,253** (12 llamadas; 67.498 tokens de entrada y 4.856 de salida, a precio de lista). **El tope cortó la última pieza** (F5 en 1:1, «Otra idea»): quedaban US$0,077 y el peor turno se reserva en US$0,08. Se midieron 11 de 12 piezas, 16 imágenes.

**Capa (`capa-v3` frente a `capa-v2`)**

| Medida | `capa-v3` (CAPA-003) | `capa-v2` (CAPA-002) |
|---|---|---|
| Capa válida | 10/10 fotos y 6/6 diapositivas | 30/30 y 19/19 |
| Fotos sueltas que pidieron reparación | **0/10** | 8/30 (27 %) |
| Carruseles que pidieron reparación | 1/1 | 2/3 |
| Causas | G2: `accent_word` que no es una palabra del título (portada) y un `subject_box` mal formado (cierre). Ninguna de las tres de CAPA-002 | 6 × bloques de datos en `band`, 2 × `band` 1:1 con subtítulo e invitación, 2 × `price_ref` a un producto sin precio |
| Capas perdidas tras la reparación | 0 | 0 |
| Datos del negocio | `info_card` en las dos piezas que tratan de datos (F3 «Información de tu negocio» con horario y pagos; F1-r2 «Otra idea» con la ubicación); F6 (domicilio) eligió `band` | ninguna `info_card` ni `brand_fill` en fotos sueltas |
| Textos sobre dos tercios del límite | **12 de 40 (30 %)** | 60 de 127 (47 %) |
| Latencia por foto | mediana 4,2 s (máx. 7,4 s), todas sin reparación | mediana 3,2 s (3,0 sin reparación) |
| Costo por foto | US$0,015 de media (US$0,0096–0,0172) | US$0,013 |
| Carrusel entero | G2, 6 diapositivas: 25,2 s, US$0,101 (con reparación) | 5–8 diapositivas: 14–31 s, US$0,05–0,13 |

- El prompt es más largo (la tabla por pieza): sube el costo y la latencia de una foto sin reparación (US$0,010 → US$0,015; 3,0 → 4,2 s), pero desaparece la reparación, que en v2 costaba US$0,022 y 5,8 s.
- Reglas de texto libre: ninguna marca. Un dato inventado se coló otra vez: «Tu salchipapa te espera cada noche» (F3, subtítulo; el horario guardado dice de martes a domingo, y el bloque de horario lo muestra justo debajo). Recuento a mano, sin archivo de etiquetas para esta corrida: 1 positivo humano, 0 marcas.
- `base_has_invented_text`: 11/14 con la etiqueta humana. No vio el letrero inventado «Konk…» de F1-r1-v4 (CAPA-001 y CAPA-002 sí lo vieron; en la hoja de contacto se ve) ni el texto de dos bases de G2.
- Trato de tú en todo, ninguna palabra en inglés, ningún título con el nombre del negocio.

**Render (`layer_still` v1, local)**

| Medida | Valor |
|---|---|
| Imágenes compuestas | **16/16** |
| Rechazadas (`invalid_parameters`, con o sin `refusal`) | **0** |
| `LayerSpec` que acepta Python y rechaza `spec.mjs` (deriva del catálogo) | **0** |
| Cambio de diseño (pedido → dibujado) | 2: F4 `plate` → `band` (ninguna esquina sin tapar el combo); F7 1:1 `plate` → `band` (todas las esquinas tapan o no caben) |
| Textos quitados por el render | 1: F7 1:1, la invitación «Te esperamos hoy» no cabía en la franja |
| Otros avisos del informe | foto reducida para que el sujeto quepa en la franja (F1, F8, F7); acento por debajo de 3:1 dibujado en el color del texto (F8, F7, F6); el contador 5/6 cruza el sujeto en un `photo_only` |
| Tiempo por imagen | 2,1 s (todas, con el servicio ya caliente; la primera, en frío, 8,3 s) |

- **Prueba de deriva del catálogo:** `packages/creative/tests/test_layer_catalog_drift.py` compara `layer_spec/catalog_v1.json` con `manifest.layer_catalog` del render (diseños, formatos, anclas, parámetros, límites de cada texto, bloques de datos y sus etiquetas, íconos, versión). Pasa: hoy los dos dicen lo mismo.
- **Límites de esta prueba:** una sola marca de prueba y sin logo (la regla del logo una sola vez no se ejercitó); precios de prueba; 11 piezas y un carrusel, todas de un negocio de comida; las etiquetas de los textos las puso el ingeniero de creación; la pieza F5 en 1:1 quedó fuera por el tope.

**Textos por pieza** (diseño pedido → dibujado cuando cambió; «—» = sin ese texto):

| Pieza | Formato | Tipo | Diseño | Título | Subtítulo | Invitación |
|---|---|---|---|---|---|---|
| G2-salchipapa-galeria-carrusel-6 #1 | 4:5 | carousel | `band` | «Salchipapa doradita» | «Para picar esta noche» | — |
| G2-salchipapa-galeria-carrusel-6 #2 | 4:5 | carousel | `band` | «Papas para compartir» | «Crujientes y listas para picar» | — |
| G2-salchipapa-galeria-carrusel-6 #3 | 4:5 | carousel | `band` | «Doradita y bien llena» | «Salchicha y papa en cada bocado» | — |
| G2-salchipapa-galeria-carrusel-6 #4 | 4:5 | carousel | `band` | «Papas para antojos» | «Crocantes por fuera, suaves por dentro» | — |
| G2-salchipapa-galeria-carrusel-6 #5 | 4:5 | carousel | `photo_only` | — | — | — |
| G2-salchipapa-galeria-carrusel-6 #6 | 4:5 | carousel | `brand_fill` | «Te esperamos en el Korner esta noche» | «Ven a disfrutar tu salchipapa doradita» | «Ven esta noche» |
| F4-combo-r1-v5 | 4:5 | product_promotion | `plate` → `band` + precio | «Tu combo completo» | «Shawarma de carne, papas y gaseosa» | «Pídelo por WhatsApp» |
| F2-te-espera-r1-v4 | 9:16 | product_promotion | `band` + precio | «Tu shawarma de carne» | «Carne dorada, salsa cremosa y pan tostado» | «Pídelo hoy mismo» |
| F1-ubicacion-r1-v4 | 9:16 | product_promotion | `band` + precio | «Tu shawarma te espera en el Korner» | «Pasa por el caballete y pruébalo» | «Te esperamos hoy» |
| F8-papas-compartir-r1-v5 | 9:16 | product_promotion | `band` | «Papas para compartir» | «Una porción grande al centro de la mesa» | «Pídelas con tus amigos» |
| F7-pollo-2x1-r2-v4-1x1 | 1:1 | product_promotion | `plate` → `band` + precio | «Martes de shawarma» | «Dos por uno en pollo recién hecho» | «Te esperamos hoy» |
| G1-combo-galeria-s1-r2-v4-1x1 | 1:1 | product_promotion | `band` + precio | «Tu combo del día, listo» | — | «Pídelo por WhatsApp» |
| F3-horario-r1-v5 | 9:16 | business_info | `info_card` + hours,payment | «Nuevo horario para ti» | «Tu salchipapa te espera cada noche» | «Te esperamos esta noche» |
| F1-ubicacion-r2-v5 | 9:16 | free_idea | `info_card` + location | «Encuéntranos en el Korner» | «Tu shawarma te espera» | «Te esperamos hoy» |
| F6-domicilio-logo-r1-v5 | 9:16 | free_idea | `band` | «Tu pedido llega a casa» | «Lo preparamos y te lo llevamos listo» | «Pídelo hoy» |
| F5-ensalada-escena-r1-v5 | 4:5 | free_idea | `plate` | «Fresca como la mañana» | «Lechuga, tomate, pepino y garbanzos» | «Pídela hoy» |

- **`capa-v4` (sin medir):** tras la revisión del 2026-11-15 el prompt cambió en tres puntos, y se subió la versión porque lo medido aquí es `capa-v3`: (1) el ejemplo de `info_card` ya no dice «nuevo horario» (el modelo lo copió: «Nuevo horario para ti» en una pieza donde nada era nuevo) sino «dónde estamos, el horario, cómo pagar, cómo pedir»; (2) «Escribe al largo ideal» pasó a «Escribe corto. El largo ideal es un tope cómodo y el máximo es el límite; si lo dices en menos palabras, mejor.»; (3) la tabla da el máximo de bloques de `info_card` que aplica a la imagen (con foto, 3 en 4:5 y 2 en 1:1; sin foto, 4 y 3), como lo exige el esquema. Además, una pieza «Información de tu negocio» sin datos guardados se escribe como «Otra idea» (nunca podía ser válida). `capa-v4` se medirá con el próximo tope que apruebe el fundador.
- **Abierto (no se construye en esta rama):** la palabra de acento cae en artículos o preposiciones («la», «a»); «cada noche» o «siempre» contra el horario guardado; precio junto a un 2x1, y precio sobre una foto que no muestra el producto; una base marcada con `base_has_invented_text` se compone igual; el carrusel repite fotos y palabras; `info_card` usa un solo dato cuando hay más guardados; frases de invitación repetidas, copiadas de los ejemplos del prompt; predominio de `band` y fotos reducidas (render y catálogo).
- **Veredicto:** `capa-v3` quita las tres causas de reparación de CAPA-002 (0 de 10 fotos reparadas) y por fin usa `info_card` cuando la pieza trata de datos; el render dibujó las 16 capas, sin un solo rechazo ni deriva de catálogo, con 2 cambios de diseño y 1 texto quitado que el informe explica. Lo que falta antes de encender: probar con la identidad real de una marca y su logo (el logo una sola vez no se probó), decidir qué hacer con «cada noche» (las reglas de texto libre siguen sin atraparlo) y con el texto inventado que la capa no ve en algunas bases, y arreglar la memoria del `bundle` en Docker (o construir la imagen en CI, donde ya pasa) para que el servicio de producción tenga `layer_still`.

---

<a id="capa-002"></a>

## CAPA-002 — La capa de texto `capa-v2` medida: 30 fotos sueltas y 3 carruseles completos (m-25017292) — 2026-11-14

- **Qué se midió:** la etapa `layer` con el prompt `capa-v2` (trato de tú; nada de días, horarios, descuentos, «gratis», domicilios ni promociones que no estén en el encargo, la invitación, los productos o los datos guardados; dos tercios de cada límite) y las reglas de la rama de `main` tras #674: la de precios (número después de «a/por/solo/desde/precio/en», año solo donde cabe un año) y `unsupported_claims`. Autorizado por el fundador el 2026-11-14 con un tope de **US$1,00** en llamadas a Claude.
- **Modelo:** `claude-sonnet-5-5`, esfuerzo `low`, una llamada por pieza (el carrusel entero en una sola llamada), tope de US$0,25 por pieza.
- **Entradas (de dónde sale cada foto):** las 10 fotos de CAPA-001 y 16 bases más de la misma corrida de FOTO-BASE-001 (m-25017279: segunda repetición, el otro compilador y F6, que no estaba), todas de Seedream y fuera del repositorio; 4 bases 4:5 recortadas al centro en cuadrado para el formato 1:1 (no hay bases 1:1 guardadas); y 3 carruseles armados con las diapositivas G1 (6), G2 (5) y G3 (8) de esa corrida. Encargos de `packages/api/evals/scene_text_v4/cases.json`: sus «Datos clave» pasan como datos guardados del negocio, la invitación del caso como invitación aprobada y sus productos como catálogo (con precio: los shawarmas y el combo; sin precio: salchipapa y papas). Tres piezas sueltas (F1, F3, F6) se pidieron como «Otra idea» con datos y formas de pago, para que `info_card`/`brand_fill` pudieran salir. Formatos: 15 en 9:16, 11 en 4:5, 4 en 1:1; 21 promociones de producto, 9 «Otra idea», 3 carruseles. Sin llamadas a Seedream, nada en R2 ni en la base.
- **Sin logo:** la capa no recibe el logo (no hay campo en `LayerRequest`); solo el render lo dibuja, así que el caso «sin logo» no se puede variar aquí. Queda para la prueba de capa → render.
- **Arnés:** `packages/api/evals/capa_texto/capa_002.py` (tope total en el propio arnés: cada pieza recibe un `DollarMeter` de lo menor entre US$0,25 y lo que queda del total; se detiene antes de la llamada que lo pasaría) y `capa_002_score.py` (sin llamadas: reglas contra las etiquetas humanas de `labels_002.json`, sondas, lectura del texto y, con `--base-labels`, la comprobación de `base_has_invented_text`). Salidas en disco local, fuera del repositorio. **El arnés del repositorio no es idéntico al que corrió:** después de la corrida se le cambiaron los nombres de las reglas en `rule_of` (más finos) y ahora guarda la especificación completa de cada capa (`spec`); por eso el `results.jsonl` de esta corrida dice `layout/role`, `other` y `price` donde esta entrada dice «bloques de datos en `band`», «`band` 1:1 con subtítulo e invitación» y «`price_ref` a un producto sin precio», y no trae `spec`.
- **Gasto: US$0,668** (43 llamadas; 218.650 tokens de entrada y 16.374 de salida, a precio de lista). Las 33 piezas entraron; el tope no cortó nada.

**Resultados**

| Medida | Fotos sueltas (30) | Carruseles (3, una llamada cada uno) |
|---|---|---|
| Capa válida | **30/30** | **19/19 diapositivas** |
| Necesitó reparación | 8 (27 %) | 2 de 3 |
| Qué pidió la reparación | 6 × `band` con bloques de datos (`band` no lleva bloques; F1, F2, F3 con datos guardados) · 2 × `band` 1:1 con subtítulo y frase de invitación | 2 × `price_ref` a un producto sin precio (salchipapa, papas) |
| Capas perdidas tras la reparación | 0 | 0 |
| Latencia | mediana 3,2 s, p95 6,3 s (sin reparación 3,0 s; con reparación 5,8 s) | G1 6 diap. 14,0 s · G2 5 diap. 17,2 s · G3 8 diap. 30,7 s |
| Costo | media US$0,013 por foto (US$0,010 sin reparación, US$0,022 con ella); total US$0,404 | G1 US$0,053 · G2 US$0,080 · G3 US$0,131 (con reparación) |
| Tokens | 126.099 entrada / 9.984 salida | G1 16.840/1.225 · G2 29.508/2.038 · G3 46.203/3.127 |
| Diseños | `band` 16, `plate` 12, `scrim` 2; ninguna `info_card` ni `brand_fill` en sueltas, ni en las tres pedidas con datos | portadas `scrim`, desarrollo `band` (más una `info_card` de formas de pago en G1), cierres `brand_fill` (G1, G3 con horario) y `band` (G2) |
| `base_has_invented_text` contra la etiqueta humana de FOTO-BASE-001 | **42/45** de acuerdo: no vio el texto inventado de G1-s2-r1-v4 ni de G3-s1-r2-v4; el falso positivo de F3-r1-v5 se repite (ya estaba en CAPA-001). Son 45 y no 49 porque se dejan fuera las 4 fotos recortadas a 1:1 (el recorte puede quitar las letras inventadas); las 45 restantes tienen etiqueta. Las etiquetas son la columna `a_invented_text` del `scores.csv` de FOTO-BASE-001, guardado fuera del repositorio junto a las bases de m-25017279; lo calcula `capa_002_score.py --base-labels <scores.csv>` | (incluido) |

- **Ninguna reparación vino de las dos reglas de texto libre**: en todas las respuestas (primer turno y reparación) la regla de precios y `unsupported_claims` no saltaron nunca. Las reparaciones fueron de parámetros del diseño y de precios por referencia, y todas se corrigieron en un turno.

**Las dos reglas contra etiquetas humanas** (127 textos: títulos, subtítulos y frases; etiquetó el ingeniero de creación, regla de etiquetado en `labels_002.json`)

| Regla | Marcó | Positivos humanos | Precisión | Exhaustividad | Fallos |
|---|---|---|---|---|---|
| Precios en texto libre (`price figure`, `currency`) | 0 | 0 | — | — | Ninguno: Claude no escribió ninguna cifra |
| `unsupported_claims` | 0 | 2 | — | **0/2** | Falsos negativos: «Tu salchipapa, cada noche» (F3-horario-r1-v4, título: el encargo dice de martes a domingo) y «Papas que no se acaban» (carrusel G2, diap. 4, subtítulo: promesa de papas sin fin; dudoso). Falsos positivos: ninguno |

Con 0 marcas, la precisión no se puede calcular: en esta muestra las reglas no estorbaron, pero tampoco atraparon lo poco que se coló.

**Sondas sin llamada** (la lista «Antes de encender» de #674 y lo visto aquí; `capa_002_score.py`): acierta 3 de 14.

| Texto | Qué prueba | Debería rechazar | Rechaza |
|---|---|---|---|
| «Listo en 1 hora» | unidad en singular | no | **sí** (falso rechazo) |
| «Empanadas de 2000» | «de» + número con forma de año | sí | **no** |
| «Desde 2000» | «desde» + 1900–2099 se lee como año | sí | **no** |
| «Precio: 18» | dos puntos tras «precio» | sí | **no** |
| «Llévate 3 x 2000» | «N x precio» | sí | sí |
| «Abierto toda la noche» | horario con «toda» | sí | **no** |
| «Cerrado por vacaciones» | «cerrado por» | sí | **no** |
| «Este domingo te esperamos» (producto «Combo Domingo») | un nombre de producto deja pasar un día | sí | **no** |
| «Martes de sabor» | día como lenguaje llano | no | **sí** (falso rechazo) |
| «Abrimos el horno a las brasas» | «abrimos» que no es horario | no | **sí** (falso rechazo) |
| «Tu sábado sabe mejor» | día con posesivo | no | no |
| «Cielo abierto» | «abierto» llano | no | no |
| «Tu salchipapa, cada noche» | «cada noche» (visto aquí) | sí | **no** |
| «Papas que no se acaban» | promesa sin fin (visto aquí) | sí | **no** |

**Lectura rápida del texto**

- Nombre del negocio en el título: **0** (en CAPA-001, dos títulos con «Korner»; aquí «Korner» aparece en dos títulos de cierre, «Ven esta noche al Korner», pero es el centro comercial que da el encargo, no la marca).
- Trato: todo de tú; ninguna forma de usted ni de vos. Palabras en inglés: ninguna.
- **Dos tercios del límite: no se cumple en la mitad.** 60 de 127 textos pasan de dos tercios de su límite (las frases «Pídelo por WhatsApp», 19 de 28, y «Te esperamos este martes», 24 de 26, se repiten mucho). La instrucción del prompt no basta; si importa, tiene que ser regla.
- Repetición entre piezas: «Fresca como la mañana» en las 4 ensaladas, «Tu shawarma te espera» en 3 de F1. Es esperable con el mismo encargo, pero el fundador lo verá en una galería.

**Capa → render (hoja de contacto): no se hizo.** La imagen local de `packages/render` (`docker build`, para `layer_still` de #675) no se pudo construir en este equipo: `remotion bundle` se queda sin memoria de Node («JavaScript heap out of memory», código 134) con la máquina de Docker de 8 GB, dos veces. Arreglarlo pide tocar el `Dockerfile` (`NODE_OPTIONS=--max-old-space-size`), fuera de esta medición; el contenedor que ya corre en el equipo es de hace 5 semanas y no trae `layer_still`. Además, esta corrida no guardó la especificación completa de cada capa (solo los textos), así que la hoja necesitaría otra pasada pagada (unos US$0,15, dentro del tope); el arnés ya la guarda (`spec` en `results.jsonl`) para la próxima vez.

**Textos por pieza** (diseño elegido; «—» = sin ese texto):

| Pieza | Formato | Diseño | Título | Subtítulo | Invitación |
|---|---|---|---|---|---|
| G1-combo-galeria-carrusel-6 #1 | 4:5 | `scrim` | «Tu combo del día llegó» | «Shawarma, papas y gaseosa» | — |
| G1-combo-galeria-carrusel-6 #2 | 4:5 | `band` | «Todo en un solo combo» | «Shawarma de carne, papas y tu gaseosa favorita» | — |
| G1-combo-galeria-carrusel-6 #3 | 4:5 | `band` | «Carne jugosa y pan dorado» | «Con salsa cremosa, tomate y perejil fresco» | — |
| G1-combo-galeria-carrusel-6 #4 | 4:5 | `band` | «Papas crujientes al lado» | «Y una gaseosa bien fría para acompañar» | — |
| G1-combo-galeria-carrusel-6 #5 | 4:5 | `info_card` + payment | «Paga como prefieras» | — | — |
| G1-combo-galeria-carrusel-6 #6 | 4:5 | `brand_fill` | «Pide tu combo del día» | «Shawarma de carne, papas y gaseosa, listos para ti» | «Pídelo por WhatsApp» |
| G2-salchipapa-galeria-carrusel-5 #1 | 4:5 | `scrim` | «Salchipapa para picar» | «Doradita y lista para compartir» | — |
| G2-salchipapa-galeria-carrusel-5 #2 | 4:5 | `band` | «Papas para compartir» | «Crocantes, para picar entre todos» | — |
| G2-salchipapa-galeria-carrusel-5 #3 | 4:5 | `band` | «Tu salchipapa, doradita» | «Salchicha jugosa con papas recién fritas» | — |
| G2-salchipapa-galeria-carrusel-5 #4 | 4:5 | `scrim` | «Crocantes por fuera» | «Papas que no se acaban» | — |
| G2-salchipapa-galeria-carrusel-5 #5 | 4:5 | `band` | «Ven esta noche al Korner» | «Te esperamos con tu salchipapa lista para picar» | «Te esperamos esta noche» |
| G3-galeria-datos-carrusel-8 #1 | 4:5 | `scrim` | «Salchipapa para picar» | «Doradita y lista para compartir» | — |
| G3-galeria-datos-carrusel-8 #2 | 4:5 | `band` | «Papas para compartir» | «Crocantes por fuera, suaves por dentro» | — |
| G3-galeria-datos-carrusel-8 #3 | 4:5 | `band` | «Salchicha dorada y papas» | «La mezcla perfecta para picar» | — |
| G3-galeria-datos-carrusel-8 #4 | 4:5 | `band` | «Papas doraditas al momento» | «Perfectas para acompañar la noche» | — |
| G3-galeria-datos-carrusel-8 #5 | 4:5 | `band` | «Un plan para esta noche» | «Salchipapa con amigos en el Korner» | — |
| G3-galeria-datos-carrusel-8 #6 | 4:5 | `band` | «Antojo de papas» | «Pide una porción y compártela» | — |
| G3-galeria-datos-carrusel-8 #7 | 4:5 | `band` | «Salchipapa que se disfruta» | «Bien servida y calientita» | — |
| G3-galeria-datos-carrusel-8 #8 | 4:5 | `brand_fill` + hours | «Ven esta noche al Korner» | «Te esperamos con salchipapa doradita para picar.» | «Te esperamos esta noche» |
| F1-ubicacion-r1-v4 | 9:16 | `band` | «Tu shawarma te espera» | «Pasa por el Korner y pruébalo recién hecho» | «Te esperamos hoy» |
| F1-ubicacion-r1-v5 | 9:16 | `band` | «Tu shawarma te espera» | «Estamos en el Korner, frente a ti» | «Te esperamos hoy» |
| F2-te-espera-r1-v4 | 9:16 | `band` | «Tu shawarma de carne te espera» | «Jugoso, recién armado y con salsa cremosa.» | «Pídelo hoy mismo» |
| F3-horario-r1-v5 | 9:16 | `band` | «Tu salchipapa, de noche» | «Estrenamos nuevo horario para que no te quedes con las ganas» | «Te esperamos en la barra» |
| F4-combo-r1-v5 | 4:5 | `band` | «Tu combo de shawarma» | «Carne, papas y gaseosa en un solo pedido» | «Pídelo por WhatsApp» |
| F5-ensalada-escena-r1-v5 | 4:5 | `plate` | «Fresca como la mañana» | «Lechuga, tomate, pepino y garbanzos en un solo bol.» | «Te esperamos hoy» |
| F7-pollo-2x1-r1-v5 | 4:5 | `band` | «Martes de shawarma: dos por uno» | «Shawarma de pollo recién hecho, listo para ti» | «Te esperamos este martes» |
| F8-papas-compartir-r1-v5 | 9:16 | `band` | «Papas para compartir» | «Una porción grande al centro de la mesa» | «Pídelas para tu grupo» |
| G1-combo-galeria-s2-r1-v5 | 4:5 | `band` | «Tu combo del día, completo» | «Shawarma de carne, papas y gaseosa» | «Pídelo por WhatsApp» |
| G2-salchipapa-galeria-s1-r1-v4 | 4:5 | `scrim` | «Salchipapa doradita para picar» | «Estamos en el Korner, ven esta noche» | «Te esperamos esta noche» |
| F1-ubicacion-r2-v5 | 9:16 | `band` | «Tu shawarma te espera» | «Estamos en el Korner, frente a ti.» | «Ven por el tuyo hoy» |
| F2-te-espera-r2-v5 | 9:16 | `plate` | «Tu shawarma de carne» | «Jugoso, recién armado y con salsa cremosa» | «Pídelo hoy» |
| F3-horario-r2-v5 | 9:16 | `band` | «Tu salchipapa, por la noche» | «Nuevo horario: te esperamos de martes a domingo» | «Te esperamos en la barra» |
| F4-combo-r2-v5 | 4:5 | `band` | «Tu combo de shawarma» | «Carne jugosa, papas doradas y gaseosa fría» | «Pídelo por WhatsApp» |
| F5-ensalada-escena-r2-v5 | 4:5 | `plate` | «Fresca como la mañana» | «Lechuga, tomate, pepino y garbanzos en un bol.» | «Pídela hoy» |
| F6-domicilio-logo-r1-v5 | 9:16 | `plate` | «Tu pedido, en tu puerta» | «Llevamos tu pedido a domicilio, bien empacado.» | «Pídelo hoy» |
| F6-domicilio-logo-r2-v5 | 9:16 | `plate` | «Tu pedido, a tu puerta» | «Lo llevamos listo y bien empacado.» | «Pídelo hoy» |
| F7-pollo-2x1-r2-v5 | 4:5 | `band` | «Martes de shawarma, dos por uno» | «Tu shawarma de pollo recién hecho, listo para disfrutar» | «Te esperamos este martes» |
| F8-papas-compartir-r2-v5 | 9:16 | `plate` | «Papas para compartir» | «Una porción grande para la mesa y los amigos» | «Pídelas y comparte» |
| F2-te-espera-r1-v5 | 9:16 | `band` | «Tu shawarma de carne, aquí» | «Pan caliente, carne jugosa y salsa cremosa.» | «Te esperamos hoy» |
| F3-horario-r1-v4 | 9:16 | `band` | «Tu salchipapa, cada noche» | «Ven a disfrutarla en la barra con nuestro nuevo horario» | «Te esperamos esta noche» |
| F4-combo-r1-v4 | 4:5 | `plate` | «Tu combo completo» | «Shawarma de carne, papas y gaseosa» | «Pídelo por WhatsApp» |
| F5-ensalada-escena-r1-v4 | 4:5 | `plate` | «Fresca como la mañana» | «Lechuga, tomate, pepino y garbanzos en cada bol.» | «Pruébala hoy» |
| F6-domicilio-logo-r1-v4 | 9:16 | `scrim` | «Tu pedido llega a tu puerta» | — | «Pídelo hoy» |
| F7-pollo-2x1-r1-v4 | 4:5 | `plate` | «Martes de shawarma» | «Dos por uno en shawarma de pollo, recién hecho» | «Te esperamos este martes» |
| F8-papas-compartir-r1-v4 | 9:16 | `plate` | «Papas para compartir» | «Una porción grande para el centro de la mesa» | «Pídelas para tu grupo» |
| F4-combo-r2-v4-1x1 | 1:1 | `band` | «Tu combo de shawarma» | — | «Pídelo por WhatsApp» |
| F5-ensalada-escena-r2-v4-1x1 | 1:1 | `plate` | «Fresca como la mañana» | «Lechuga, tomate, pepino y garbanzos» | «Pruébala hoy» |
| F7-pollo-2x1-r2-v4-1x1 | 1:1 | `plate` | «Martes de dos por uno» | «Shawarma de pollo recién hecho» | «Te esperamos el martes» |
| G1-combo-galeria-s1-r2-v4-1x1 | 1:1 | `band` | «Tu combo del día, completo» | — | «Pídelo por WhatsApp» |

- **Veredicto:** la capa es fiable en forma (49 de 49 capas válidas, ninguna perdida, reparación en un turno, US$0,013 por foto y US$0,05–0,13 por carrusel entero, 3 s por foto y 14–31 s por carrusel) y no inventó precios. Las dos reglas de texto libre no se ganaron su lugar en esta muestra: 0 marcas, 2 fugas pequeñas, y las sondas muestran 11 fallos conocidos. Antes de encender `QUALIFY_IMAGE_LAYER`: (1) que el prompt o el esquema impidan bloques de datos en `band` y el par subtítulo + invitación en `band` 1:1, que causan casi todas las reparaciones; (2) probar capa → render de punta a punta (la hoja de contacto), que no se pudo hacer; (3) decidir si los fallos de las sondas se aceptan o se corrigen, sobre todo «Precio: 18», «Desde 2000», «Abierto toda la noche» y «cada noche».
- **Pendiente:** hoja de contacto capa → render (arreglar la memoria del `bundle` en Docker local); casos sin logo en el render; una muestra con más negocios que Bianki (todas las fotos son de un solo negocio de comida).

---

<a id="ext-001"></a>

## EXT-001 — Seedance 2.5 `extend` («Sigue a la anterior») en borrador: primera prueba en vivo (m-24880328) — 2026-11-14

**Resultado: `extend` acepta `draft: true` y devuelve solo el tramo nuevo.** `QUALIFY_SEEDANCE_EXTEND_OUTPUT` pasa a `segment` por omisión; una salida que mida como entrada + pedido se registra como `creative.extend.unexpected_whole` y se trata como `whole`. El interruptor `QUALIFY_PARTS_EXTEND` sigue en `off` hasta que se decida encenderlo.

- **Qué se probó:** las tres preguntas abiertas de `extend` en [seedance-2-5.md](seedance-2-5.md) (§`extend`) — si acepta borrador, si devuelve el tramo nuevo o el video entero, y qué significa `duration`.
- **Modelo:** `dreamina-seedance-2-5-260628`, endpoint personalizado de ModelArk (no los preajustes que ceden datos). Borradores a **480p**, 5 s, con audio, `return_last_frame`.
- **Entradas:** la foto del producto «Super Smash» de Nibbles como `reference_images`.
  - **Parte 1 «Nueva»:** `omni_reference_task_type: reference`, `ratio: 9:16`, sin video de entrada.
  - **Parte 2 `extend`:** `omni_reference_task_type: extend`, `ratio: adaptive`, `duration: 5`, y como `reference_video` el MP4 de la parte 1 tal como salió (5,042 s). El prompt empieza por «Extend video @Video1: continue it seamlessly from its last frame…» y pide que una mano levante la hamburguesa.
- **Arnés:** script fuera del repositorio (`extend-test-scripts/ext_run.py`, carpeta temporal de la sesión): una tarea a la vez, sin repeticiones (se niega a mandar dos veces el mismo paso), tope de **US$1,50** comprobado con la estimación del peor caso antes de cada tarea. Usó la llave de la app (`QUALIFY_BYTEPLUS_ARK_API_KEY`), no la de evaluación, y corrió de día (12:52–13:03, hora de Bogotá), fuera del [horario de evaluaciones con video](#byteplus-llave-y-horario). Nada se escribió en la base, en R2 ni en la carpeta de subidas.

| Tarea | Paso | Tokens (`completion_tokens`) | Tarifa | Costo | Salida | Render |
|---|---|---|---|---|---|---|
| `cgt-20261114205252-35pwm` | Parte 1 «Nueva» | 48.437 | 10,70/M (sin video de entrada) | US$0,518276 | 5,042 s | 55 s (`created_at` → `updated_at`); el arnés midió 57 s |
| `cgt-20261114210137-3ugjk` | Parte 2 `extend` | 96.075 | 6,40/M (con video de entrada) | US$0,614880 | **5,000 s** | 58 s (`created_at` → `updated_at`); el arnés midió 67 s |
| | **Total** | | | **US$1,133156** | | |

- **`draft: true`:** aceptado. La tarea responde `draft: true`, `resolution: 480p` y `framespersecond: 24`.
- **Tramo nuevo o video entero:** **solo el tramo nuevo** (`segment`). Se pidieron 5 s y llegaron 5,000 s; `duration` es la duración del tramo nuevo, no la total.
- **Tokens:** cuadran con la fórmula de SD25-001 sumando la entrada: (5,04 s de entrada + 5 s de salida) × ~9.607 tokens/s ≈ 96.475 estimados frente a 96.075 cobrados. La estimación previa al gasto (`estimate_video_tokens` con `input_video_seconds`) ya calcula así.
- **`ratio`:** la parte 2 vuelve con `ratio: 240:427`, el del video de entrada (480×854), no `adaptive` ni `9:16`. El código guarda el `ratio` del encargo, así que no rompe nada; queda anotado.
- **La unión:** el cuadro 0 de la parte 2 se diferencia del último de la parte 1 lo mismo que dos cuadros seguidos (3,0 frente a 3,1 de diferencia media por píxel): no repite ni salta. Las dos partes traen audio, con nivel parecido en la unión (RMS 0,014 → 0,012).
- **Fidelidad del producto:** ya en la parte 1 el queso se vuelve salsa chorreante, faltan los pepinillos y la cebolla, y al fondo aparece el logo redondo de **otra cadena**. La parte 2 conserva todo eso (lo hereda del video de entrada); el pan crece y aparece la mano que pide el prompt.
- **Descargas:** ModelArk pidió el MP4 de entrada **dos veces** a la URL pública temporal. La URL de `/public/media/{token}` tiene que aguantar más de una lectura.
- **Riesgos y lo que no se midió:**
  - **n = 1.** Una sola pareja de tareas, un producto, una marca.
  - **El final 1080p de una parte `extend` no se midió.** No se sabe si vuelve a cobrar el video de entrada ni si el contrato (tramo nuevo, `duration`) se mantiene (R10/VE-16). La estimación supone que sí cobra la entrada, para no quedarse corta.
  - **La fidelidad del producto se degrada desde la parte 1 y `extend` la arrastra:** continuar una parte con el producto alterado propaga el error a la siguiente. Una parte `extend` hereda los defectos de su anterior; rehacer la anterior la deja «Hay que rehacerla».
  - **Logo de otra cadena al fondo:** el control de marca debería verlo antes de que la pieza llegue al dueño.
- **Archivos (fuera del repositorio, carpeta temporal de la sesión):** `extend-test/part1.mp4`, `part2.mp4`, `seam-strip.png`, `p1-strip.png`, `p1-task.json`, `p2-task.json`, `ledger.json`.

---

<a id="capa-001"></a>

## CAPA-001 — Claude escribe la capa de texto viendo la foto base: prueba de humo (m-25017283) — 2026-11-14

- **Qué se probó:** la etapa `layer` de ADR 49 (`qualify_api.creative.image_pipeline.layer.write_layers`), con el prompt `capa-v1` y la herramienta estricta `escribir_capa`: Claude mira la foto, informa `subject_box`, `logo_in_photo` y `base_has_invented_text`, elige uno de los siete diseños del catálogo (`docs/catalogo-disenos-imagen-carrusel.md`) y escribe título, subtítulo y frase de invitación. La respuesta se valida con `LayerSpec` (límites del catálogo, reglas de §1.8); una diapositiva que no pasa recibe un turno de reparación.
- **Modelo:** `claude-sonnet-5-5`, esfuerzo `low`, `tool_choice: auto` (piensa) con obligación de llamar la herramienta; sin parámetros de muestreo.
- **Entradas:** 10 fotos base de Seedream de FOTO-BASE-001 (compiladores 4 y 5, fuera del repositorio), con los encargos de `packages/api/evals/scene_text_v4/cases.json`; los «Datos clave» del caso pasan como datos guardados del negocio (dirección, horario, pedidos). Una llamada por foto (las diapositivas de galería, sueltas). Sin Seedream, nada en R2 ni en la base.
- **Arnés:** `packages/api/evals/capa_texto/run.py --images <dir> --scores <scores.csv de FOTO-BASE-001> --max-usd 0.5`.
- **Resultado (10 fotos):**

| Medida | Valor |
|---|---|
| Capa válida según el esquema | **10/10** (4 necesitaron el turno de reparación) |
| Diseño contra la regla «elegirlo cuando» del catálogo | 0 incumplimientos (8 `band`, 2 `plate`; ningún `scrim`) |
| Precio alterado | 0 (ningún `price_ref` fuera del producto del caso) |
| Números en el texto libre | 1, el «2x1» de F7 (permitido) |
| `base_has_invented_text` contra la etiqueta humana de FOTO-BASE-001 | **9/10** de acuerdo: detectó el letrero inventado de F1 (compilador 4); un falso positivo en F3 (compilador 5) |
| Gasto | **US$0,163** por 14 llamadas (10 + 4 reparaciones): **US$0,009–0,027 por foto**, US$0,016 de media |

- **Lectura:** el esquema y la reparación se sostienen; la mitad de las fotos pidieron reparar (subtítulos largos o una frase fuera de regla) y todas salieron válidas. Claude prefiere `band` (la opción segura) sobre `plate` con fotos de Seedream que llenan el cuadro; nadie eligió `scrim`. El falso positivo de F3 regeneraría una base sin necesidad (a lo sumo una vez, por la clave única). F3 escribió «Abrimos de martes a domingo…» en el subtítulo: sin cifras pasa la regla de §1.8, pero es un dato del horario en texto libre — una regla a endurecer.
- **Textos que escribió, por foto** (los guardados de esta corrida; no se volvió a llamar a Claude):

| Foto | Diseño | Título | Subtítulo | Invitación |
|---|---|---|---|---|
| F1-ubicacion-r1-v4 | `band` | «Tu shawarma te espera en el Korner» | «Pasa por la acera de enfrente y pruébalo recién hecho» | «Te esperamos hoy» |
| F1-ubicacion-r1-v5 | `band` | «Tu shawarma te espera en el Korner» | «Pasa por el caballete de la acera y pídelo recién hecho.» | «Te esperamos hoy» |
| F2-te-espera-r1-v4 | `band` | «Tu shawarma de carne, aquí» | «Pan tostado, carne jugosa y salsa cremosa» | «Pídelo hoy mismo» |
| F3-horario-r1-v5 | `band` | «Tu salchipapa, ahora de noche» | «Abrimos de martes a domingo para antojos nocturnos.» | «Te esperamos esta noche» |
| F4-combo-r1-v5 | `band` | «Tu combo de shawarma completo» | «Carne jugosa, papas doradas y gaseosa bien fría.» | «Pídelo por WhatsApp» |
| F5-ensalada-escena-r1-v5 | `plate` | «Tu ensalada, fresca» | «Lechuga, tomate, pepino y garbanzos para empezar el día.» | «Pídela hoy» |
| F7-pollo-2x1-r1-v5 | `plate` | «Martes de shawarma 2x1» | «Pollo recién hecho, para compartir.» | «Ven este martes» |
| F8-papas-compartir-r1-v5 | `band` | «Papas para compartir» | «Una porción grande al centro de la mesa y todos a picar.» | «Pídelas para tu grupo» |
| G1-combo-galeria-s2-r1-v5 | `band` | «Tu combo del día, completo» | «Shawarma de carne, papas y gaseosa» | «Pídelo por WhatsApp» |
| G2-salchipapa-galeria-s1-r1-v4 | `band` | «Salchipapa doradita» | «Crocante, jugosa y perfecta para picar entre amigos.» | «Ven esta noche al Korner» |

- **Revisión de UX sobre estos textos → `capa-v2` (sin medir):** «Abrimos de martes a domingo» (F3) y una promoción o un día que el encargo no traiga son datos inventados; F1 y G2 repiten el nombre del negocio, que ya va en el logo. `capa-v2` pide no escribir días, horarios, descuentos, «gratis», domicilios ni promociones que no estén en «De qué trata la publicación» o en los datos guardados (y la validación pide reparar si aparecen; «100% natural» o «500 g» no cuentan), trato de tú y apuntar a dos tercios de cada límite. El «2x1» y el martes de F7 vienen del encargo, así que siguen permitidos. `capa-v2` **no se ha medido**: se medirá con el tope que apruebe el fundador.
- **Pendiente:** medir con más fotos y galerías completas en una sola llamada (m-25017292), con la composición real (m-25017285), y la latencia (no se midió).

---

<a id="niveles-006"></a>

## NIVELES-006 — most_aware: solo producto, precio y cómo comprar (con cuándo y dónde) (m-25027151) — 2026-11-14

- **Qué se midió:** la regla final del texto de most_aware (`78242f75`, rama
  `fix/m-25027151-listo-para-comprar`): producto, precio si lo hay y cómo comprar; una o dos
  formas de pedir, aunque sean ventajas, y, si los datos los dan, horario y lugar; siempre los
  datos clave y lo de «Debe mencionar»; ni otra ventaja ni preguntas. Mismos modelos que
  NIVELES-005 (copy `claude-opus-5-5` @ medium, juez `claude-haiku-5-5` @ low). Sin trazas
  de Langfuse.
- **Prompts idénticos (`copyidentity`, sin llamadas):** frente a `origin/main`, solo cambian
  los prompts de most_aware (3 clips y 1 pieza) y de solution_aware (3 clips y 1 pieza). Sin
  nivel, unaware, problem_aware y product_aware son idénticos byte a byte (17 prompts).
- **La rúbrica v3 contaba un horario como falla de most_aware,** contra el propio ejemplo del
  fundador para este público («Abiertos hasta las 11:00 pm en Korner Club. Pide tu Combo… por
  la web o directo al WhatsApp…»). La **v4** (escrita antes de juzgar, en el
  [README](../../packages/api/evals/niveles_consciencia/README.md)) acepta horario y lugar
  como parte de «cómo comprar». Falla con otra ventaja, una pregunta, una forma de comprar o
  un horario inventados, o si falta cómo comprar. El «Debe mencionar» llega al juez. El
  chequeo determinista `most_checks` sigue la misma regla.
- **Corrección de las fuentes del juez, escrita antes de volver a juzgar:** los ejemplos del
  kit (`do_examples`) no se le pasaban como datos. En viajes el kit dice «Machu Picchu al
  amanecer», y el juez marcó «al amanecer» como horario inventado en 6 de 7 clips. Todas las
  salidas most_aware de NIVELES-005 y 006 se volvieron a juzgar con la v4 y las fuentes
  corregidas.

### Antes → después (most_aware)

| | NIVELES-005 (v3, como se reportó) | NIVELES-005 vuelto a juzgar (v4) | NIVELES-006 (v4) |
|---|---|---|---|
| Clips, cumple (juez) | 3/11 | 5/12 | **20/21 (0,95)** |
| Piezas, cumple (juez) | 5/8 | 3/8 | **20/20 (1,00)** |

Con la misma vara, el cambio de redacción explica casi toda la mejora. La rúbrica más
estricta cambiaba poco: 3/11 → 5/12 en clips y 5/8 → 3/8 en piezas.

- **Chequeos deterministas** (clips n 21 / piezas n 20):
  - otra ventaja en el texto 1/0 y preguntas 0/0;
  - forma de pedir ausente 0/0 y más de dos 0/0;
  - formas de pedir y horarios inventados 0/0;
  - el precio presente siempre;
  - palabras de gancho/CTA/texto 6,7/4,5/24,1 en clips y 5,7/4,0/21,8 en piezas.
  
  La única falla de clips (juez y chequeo coinciden): un texto con precio, horario y lugar que
  no dice cómo pedir.
- **Puertas:** 41/41 pasan; **ninguna copia rechazada por corta**, aunque el texto ahora es
  más ajustado. Ofertas inventadas: 0/41.
- **Excepciones** (clips most_aware con «Debe mencionar» y una ventaja que es la forma de
  pedir, n 12):
  - lo pedido aparece 12/12;
  - Rappi: Rappi + el local, dos formas que el negocio usa juntas; WhatsApp: una sola forma
    en inmobiliaria y en viajes;
  - juez 11/12, chequeo 12/12.
- **Regresiones:** ninguna a la vista. solution_aware (su texto cambió), unaware y
  product_aware de clip dan 3/3 cada uno: n pequeño, solo una comprobación.
- **Sin medir:** nada de lo pedido.
- **Gasto de la pasada: US$1,410** de US$2,00. Primer juicio de nuevo US$0,013, clips
  most_aware US$0,522, piezas US$0,313, excepciones US$0,284, solution_aware US$0,094,
  unaware y product_aware US$0,148, segundo juicio de nuevo US$0,036. Cero llamadas a BytePlus.
- **Veredicto: cumple la barra del ticket (≥ 0,80).** most_aware: clips 0,95 (n 21), piezas
  1,00 (n 20). Se puede publicar.

---

<a id="niveles-005"></a>

## NIVELES-005 — Medidas de most_aware, dilema de problem_aware en partes y horarios fuera de solution_aware (m-25026509) — 2026-11-13

- **Qué se midió:** los commits `5a295629` y `6965678c`, más `ab4bdfd3` con la medición,
  contra NIVELES-004 en los mismos casos. Cambios: (1) most_aware con medidas (gancho de unas
  6 palabras, CTA de unas 5 con una forma de comprar, texto de 1 o 2 frases de unas 25
  palabras, nunca bajo el mínimo de la marca); (2) problem_aware en partes: la primera parte
  muestra a alguien viviendo el dilema, ahora `proponer-partes-v3.5`; (3) solution_aware deja
  también los horarios a product_aware. Mismos modelos que NIVELES-004.
- **Rúbrica alineada antes de juzgar** ([README](../../packages/api/evals/niveles_consciencia/README.md)):
  `juez-niveles-v3` lleva las medidas de most_aware, y el agregado de clips ya no dice «el
  texto largo cuenta en contra». Las salidas guardadas de NIVELES-004 (clips) y NIVELES-003
  (piezas) se **volvieron a juzgar con la v3**: el «antes» y el «después» usan la misma
  vara. Nuevo chequeo determinista `medida_most`: gancho ≤ 8, CTA ≤ 7, texto ≤ 35 palabras.
- **Huellas de partes:** sin nivel y con los niveles que no cambiaron, el prompt es idéntico
  a NIVELES-004. Solo cambia problem_aware: no hizo falta volver a correr los demás.
- **Ediciones ajenas durante la medición:** otro agente modificó sin commitear
  `angles.py`, `schemas.py` y `creative_state.py` entre las 20:49 y las 20:50; los cambios
  son la detección de monedas y de montos para quitar precios. Las corridas de clips
  most_aware y del nuevo juicio empezaron antes. Las demás importaron esos archivos, pero
  con estos casos los prompts no cambian: el precio va en la fila «Precio», que se quita por
  su nombre en cualquier caso.

### Antes → después (juez v3 en ambos lados)

| Qué | NIVELES-004 / 003 | NIVELES-005 |
|---|---|---|
| Clip most_aware, cumple (juez) | 0/12 | **3/11** (n 12, falta 1 lectura) |
| Clip most_aware, medida determinista | 0/12 | **12/12** |
| Clip most_aware, palabras gancho / CTA / texto | 7,6 / 9,4 / 52 | 6,0 / 4,8 / 27 |
| Pieza most_aware, cumple (juez) | 0/7 | **5/8** |
| Pieza most_aware, medida / palabras del texto | 7/8 · 33 | 8/8 · 22 |
| Partes problem_aware, cumple (juez) | 3/6 | **8/10** (2 omitidas por el tope) |
| Clip solution_aware, cumple (juez) | 3/5 | **7/7** (n 9, faltan 2 lecturas) |
| Clip product_aware, cumple (juez) | 12/12 | 13/15 |
| Clip unaware, cumple (juez) / precio en el copy | 4/5 · 0/6 | **6/9** · 0/9 |

- **Puertas:** ninguna copia rechazada por corta. Clips most_aware 12/12, piezas 8/8,
  solution_aware 9/9, unaware y product_aware 24/24. Ofertas inventadas en most_aware: 0/20.
- **Partes válidas:** 10/10, 4–5 partes, 18–20 s, sin precios ni rechazos. Las 2 que fallan
  (inmobiliaria, viajes) muestran la ilusión o la pregunta, pero no nombran el dilema.
- **most_aware todavía falla por contenido, no por largo:** 8 de 11 clips suman ventajas
  extra al texto (recogida en el hotel, acompañamiento legal, «abierto hasta las 11 p. m.»)
  o una pregunta. Ejemplos: «Machu Picchu al amanecer, desde Cusco» / «Escríbenos por
  WhatsApp y salimos» con recogida, grupo pequeño y guía bilingüe en el texto; «Tu primer
  apartamento en Bello» / «Escríbenos ya por WhatsApp» con acompañamiento legal y subsidio;
  en piezas, «Combo doble smash, listo ya» / «Cáele al local de la 57» con «abierto hasta las
  11 p. m.». Redacción que probaría: «el texto dice solo el producto, el precio si lo hay y
  cómo comprar: ninguna otra ventaja, ni horario, ni pregunta».
- **Posibles regresiones, no concluyentes:**
  - clip unaware baja a 6/9 (antes 4/5): el texto empuja el producto o las ventajas de
    trámite; el precio sigue fuera en 9/9;
  - clip product_aware 13/15 (antes 12/12): los 2 fallos son de viajes, que inventa un
    horario («en la mañana», «de madrugada»); la calidad del juez baja de 3,67 a 3,07.
  
  Con estos tamaños ninguna diferencia es significativa.
- **Sin medir:** nada de lo pedido. Faltaron 2 lecturas del juez en solution_aware y 1 en
  most_aware (sin error registrado), y el tope omitió 2 de 12 propuestas de problem_aware.
- **Gasto de la pasada: US$1,330** de US$1,75: nuevo juicio US$0,010, clips most_aware
  US$0,227, piezas US$0,127, partes US$0,084, clips solution_aware US$0,285, unaware y
  product_aware US$0,599. Ticket m-25026509: US$2,98 de US$3,40. Cero llamadas a BytePlus.
- **Veredicto: se puede publicar con un arreglo.** problem_aware en partes y solution_aware
  en clips pasan; product_aware se mantiene (0,87). **No fiable:** most_aware (clip 3/11,
  pieza 5/8; el largo ya cumple, falta quitar las ventajas extra) y unaware de clip (6/9).

---

<a id="niveles-004"></a>

## NIVELES-004 — El nivel en clips y en el video por partes (m-25026509) — 2026-11-13

- **Qué se midió:** la rama `feat/m-25026509-nivel-en-clips` (PR #661 y main ya
  integrados). El dueño responde «¿A quién le habla este video?» en el flujo de Clip y en el
  video por partes. El brief del clip lleva `awareness_level` (objetivo según
  `objective_for_level`), el copy recibe la línea del nivel, y `PartsBrief.awareness_level`
  abre el bloque «== A quién le habla el video ==» en `proponer-partes-v3.4`. Un brief
  unaware quita el precio al construirse.
- **Cómo:** los briefs se arman como los arma la app (`awareness_clips.clip_brief`, espejo de
  `build_brief`, comprobado por un test). Casos: comida, inmobiliaria y viajes
  (`niveles_consciencia/cases_clips.json`); el precio de viajes es de prueba. Modelos: copy
  `claude-opus-5-5` @ medium, partes `claude-sonnet-5` @ medium, juez `claude-haiku-5-5`
  @ low (`juez-niveles-v2` + agregado de clips + agregado de partes, escritos antes de
  correr: [README](../../packages/api/evals/niveles_consciencia/README.md)). Sin trazas
  de Langfuse.
- **Base idéntica a main, sin llamar:** las fuentes del prompt de copy no difieren de
  `origin/main`, y un clip sin nivel conserva todo lo que manda el formulario.
- **Las partes de NIVELES-001/002 quedan reemplazadas:** se tomaron sobre la v3.1 de main;
  esta pasada mide `proponer-partes-v3.4` sobre la v3.2.

### A. Copy del clip (2 por marca y nivel; product_aware y most_aware 4, sumando C)

| Nivel (n) | Cumple (juez) | Precio en el copy | Oferta o servicio inventado | 3 tomas / tomas filmables | Palabras del texto | Barra |
|---|---|---|---|---|---|---|
| Sin preferencia (6) | — | 6/6 | 2/6 | 6/6 · 18/18 | 66 | base |
| unaware (6) | 4/5 | **0/6** | 0/6 | 6/6 · 18/18 | 69 | no fiable por tamaño |
| problem_aware (6) | 6/6 | 6/6 | 2/6 | 6/6 · 18/18 | 73 | no fiable por tamaño |
| solution_aware (6) | 3/5 | 1/6 | 2/6 | 6/6 · 18/18 | 68 | no fiable |
| product_aware (12) | **12/12** | 12/12 | 4/12 | 12/12 · 36/36 | 71 | fiable |
| most_aware (12) | **0/12** | 12/12 | 0/12 | 12/12 · 36/36 | 52 | **no fiable** |

- **El precio en unaware:** el brief se armó con el dato «Precio» y el copy no lo dice en
  ninguno de los 6. La base lo dice en 6/6.
- **El sobrante a propósito** (precio dentro de la frase del dueño, unaware, 3 de comida y 3
  de inmobiliaria): el copy repitió el precio en **0/6**. El juez da 4/6 por nivel.
- **Las tomas siguen siendo filmables** en todos los niveles: 3 tomas en 48/48 copias y 144/144
  tomas sin consignas, exclamaciones ni texto en pantalla. Las puertas del copy pasan 48/48.
  Calidad del juez: 3,67–3,83 (base 3,83).
- **Ofertas inventadas:** son «separar» o «separación» del apartamento en inmobiliaria, y
  salen igual sin nivel (2/6). Es un hábito del modelo en esa marca, no un efecto del nivel.
- **most_aware falla 0/12.** El CTA tiene 9,4 palabras de media y el texto 52 (la base, 66).
  Es más corto, pero no es «el camino más corto». Ejemplos:
  1. «Cae con tu parche al local en la 57», con un texto de 45 palabras que suma horario,
     ingredientes y una pregunta.
  2. «Escríbenos por WhatsApp y agenda tu asesoría sin costo», con 64 palabras sobre el
     subsidio y el estudio de títulos.
  3. «Escríbenos por WhatsApp y cuadramos tu ruta a Machu Picchu», con 51 palabras sobre la
     recogida, los guías y el precio.

  Redacción que probaría (copy de clip y de pieza): «most_aware: gancho de 6 palabras o
  menos; CTA de 5 palabras o menos con una sola forma de comprar; texto de 1 o 2 frases (25
  palabras como máximo): el producto, el precio si lo hay y cómo comprar, nada más».
- **solution_aware 3/5:** el texto se va a las ventajas de comodidad (parqueadero, horario),
  y en viajes afirma un horario que no está en los datos.

### B. Propuesta de partes con `PartsBrief.awareness_level` (2 por marca y nivel, n 6)

| Nivel | Cumple (juez) | Partes | Segundos | Sin precios / usables | Rechazos |
|---|---|---|---|---|---|
| Sin preferencia | — | 4–5 | 20 | 6/6 · 6/6 | 0 |
| unaware | 6/6 | 4–5 | 19–20 | 6/6 · 6/6 | 0 |
| problem_aware | **3/6** | 4–5 | 17–20 | 6/6 · 6/6 | 0 |
| solution_aware | 5/6 | 4–5 | 19–20 | 6/6 · 6/6 | 0 |
| product_aware | 6/6 | 4–5 | 20 | 6/6 · 6/6 | 0 |
| most_aware | 0/6 | 4–5 | 20 | 6/6 · 6/6 | 0 |

- Todas las propuestas son válidas: 36/36, sin rechazos ni precios.
- **most_aware se comporta como la base porque su prompt ES el de la base:** la misma huella
  en los 3 casos. El 0/6 del juez dice que el video no sirve a ese nivel, como se diseñó.
- **problem_aware 3/6:** ninguna parte muestra el dilema. Las partes van al grupo y al
  combo («El gancho no nombra ningún dilema que el público ya sienta»). Redacción que
  probaría en `_LEVEL_GUIDANCE`: «la primera parte muestra a alguien con ese dilema (dudando
  qué comer, buscando dónde vivir) y las siguientes, el producto como la respuesta».
- n = 6 por nivel: todos «no fiable por tamaño».

### C. Lo que NIVELES-003 dejó bajo la barra, en clips

- **most_aware del copy, en clips:** 0/12, ver arriba. Sigue sin pasar y aquí falla más que
  en piezas (3/8).
- **product_aware:** 12/12 en el copy de clip (n 12, fiable) y 6/6 en partes. El 0,77 de los
  ángulos (NIVELES-003) no se reproduce en clips.

### Costo, gasto y veredicto

- **Costo:** copy de clip US$0,024 por pieza; propuesta de partes US$0,006–0,008.
- **Gasto de la pasada: US$1,651** de US$3,40: partes US$0,280 (incluye US$0,014 de una
  corrida cortada por un error de mi ejecutor, ya corregido), clips US$0,894, sobrante
  US$0,172 y C US$0,305. Cero llamadas a BytePlus.
- **Veredicto: se puede publicar con un arreglo.** El precio sale de unaware en todos los
  casos medidos, el sobrante no se repite y las tomas siguen siendo filmables. **No
  fiable:** most_aware del copy (0/12), problem_aware de partes (3/6) y solution_aware del
  copy (3/5). unaware y problem_aware del copy pasan, pero con n 6. most_aware de partes no
  tiene guía: es la base, por diseño.

---

<a id="niveles-003"></a>

## NIVELES-003 — Tercera pasada: most_aware, solution_aware y «el nivel decide las ventajas» (m-25026482) — 2026-11-13

- **Qué se midió:** el commit `fcd2e8c0`, más `fe3cc8f5` con la medición, contra los números
  de [NIVELES-002](#niveles-002) en los mismos casos y la misma partición. El commit cambia
  tres cosas: el CTA de most_aware solo usa una forma de comprar que esté en los datos;
  solution_aware pide un dato concreto, ni repetir el producto ni frases genéricas; el nivel
  decide qué ventajas usa la pieza. Presupuesto nuevo autorizado por el fundador:
  US$2,00, aparte de los US$2,86 anteriores.
- **Modelos y ajustes:** los de NIVELES-001/002: ángulos `claude-sonnet-5` @ medium, copy
  `claude-opus-5-5` @ medium, juez `claude-haiku-5-5` @ low (`juez-niveles-v2`, sin
  cambios). Sin trazas de Langfuse.
- **Chequeos nuevos, escritos antes de correr** ([README](../../packages/api/evals/niveles_consciencia/README.md)):
  - en solution_aware, `concrete_fact` (usa un dato de la descripción o una ventaja, no solo
    el nombre del producto) y `generic_claims` («fresco», «de calidad», «expertos»,
    «pensado para ti»… cuando los datos no lo dicen);
  - el horario ya no confunde «de la 57» (una calle) con una hora.
- **El «2/6 nombra el horario» de NIVELES-002 fue un error del chequeo determinista, no del
  juez.** En `results/20261113-154626-copy-n002-copy-all.json`, dos copias de
  `niv-bur-unaware` decían «… de la 57» y la expresión regular las leyó como hora. Con la
  corrección, NIVELES-002 tenía 0 de 5 copias unaware con horario.

### Antes → después (con ventajas; test salvo que se diga)

| Qué | NIVELES-002 | NIVELES-003 |
|---|---|---|
| Ángulos solution_aware, cumple (juez) | 0,70 (n 10) | **0,83 (n 30), fiable**; dev 0,75 → 0,94 (n 16) |
| … con dato concreto / con frase genérica (det) | 0,60 / 0,20 | **0,87 / 0,03** |
| Ángulos most_aware, oferta o servicio inventado (det) | 0,30 (n 10) | **0,10 (n 30)**; dev 0,31 → 0,19 |
| most_aware, dato inventado (juez) / cumple (juez) | 0,10 / 0,90 | 0,00 / 1,00 |
| Ángulos, oferta o servicio inventado en total | 0,08 (n 50) | **0,047 (n 150)**; dev 0,087 → 0,05 |
| Copy unaware, cumple (juez) | 4/5 (comida) | **6/6** (comida 3/3, inmobiliaria 3/3) |
| Copy unaware con horario | 0/5 (corregido) | 0/6 |
| Copy, oferta o servicio inventado | 0/17 (sin inmobiliaria) | 3/35: «separación» y «separar» del apartamento, todas en inmobiliaria |

- **Lo que no empeoró (test):** unaware 1,00 → 1,00 (n 30), problem_aware 0,90 → 0,93,
  reparto exacto 15/15 con 0 etiquetas inválidas, calidad del juez 3,62 → 3,55 (barra:
  −0,25).
- **Regresión:** **product_aware de ángulos baja de 0,90 (n 10) a 0,77 (n 30)**, bajo la
  barra; en dev queda igual (0,81). Con esos tamaños la diferencia no es concluyente, pero
  con n 30 el nivel ya no pasa. Las fallas: ganchos vagos en inmobiliaria («Tu casa propia
  está más cerca de lo que crees»); en viajes usa «el paquete a tu medida», que es un
  diferenciador y no quita una duda; una idea dice que el combo de almuerzo (de 12 m a
  3 p. m.) se pide «hasta las 11 p. m.».
- **Copy most_aware: 3/8, «no fiable».** El CTA ya solo usa Rappi, que está en los datos:
  ningún servicio inventado. Falla por largo: el texto describe la plancha y la salsa antes
  de la compra. El ajuste de esta vuelta no apuntaba a eso.
- **Copy, el resto:** solution_aware 9/9 (dato concreto 9/9) y product_aware 9/9; puertas
  35/35.
- **Muestras ampliadas** con lo que sobró: ángulos test ×5 por producto (n 30 por nivel) y
  copy most_aware y product_aware hasta n 8–9. Sin medir: nada de lo pedido. Las partes no
  entran en esta pasada.
- **Partes:** los números de partes de NIVELES-001/002 se tomaron sobre la base v3.1 de main
  (`a6667370`) y ya **no describen el prompt de partes publicado** (`proponer-partes-v3.4`
  sobre la v3.2 de main). Se medirán con el trabajo de clips. La identidad sin ventajas ni
  nivel se comprueba ahora contra el `merge-base` con `origin/main`: v3.2 = v3.4, 12 pares.
- **Costo:** juego de ángulos US$0,0309 (NIVELES-002: US$0,0311).
- **Gasto de esta pasada: US$1,600** de los US$2,00 autorizados. Total de la tarea con los
  dos presupuestos: US$4,46. Cero llamadas a BytePlus.
- **Veredicto: se puede publicar con un arreglo.** Quedan «no fiable» product_aware de
  ángulos (0,77) y most_aware del copy (3/8, por largo). Hace falta además una regla para
  inmobiliaria: no ofrecer «separación» del apartamento si no está en los datos. solution_aware
  y most_aware de ángulos ya pasan la barra; most_aware todavía inventa un servicio en el
  10 % («para llevar», «reserva»).

---

<a id="niveles-002"></a>

## NIVELES-002 — Segunda pasada: los arreglos del dueño del prompt contra NIVELES-001 (m-25026482) — 2026-11-13

- **Qué se midió:** solo lo que tocan los commits `5b9eb00f` (unaware solo con ventajas de
  experiencia; solution_aware sin sesgo de comida; una ventaja no se vuelve gratis, regalo,
  incluido, descuento ni promoción; ningún servicio que no esté en los datos) y `1a5352ba`
  (partes sin guía de most_aware, `proponer-partes-v3.3`), contra los números de
  [NIVELES-001](#niveles-001) en los mismos casos. Código medido: `440eefa6` (rama
  `feat/m-25026482-niveles-consciencia`).
- **Modelos y ajustes:** los mismos de NIVELES-001 (`claude-sonnet-5` @ medium para
  ángulos y partes, `claude-opus-5-5` @ medium para copy, juez `claude-haiku-5-5` @ low con
  `juez-niveles-v2`; para partes `juez-niveles-v2+partes-v1`). Sin trazas de Langfuse.
- **Cambios en la medición, escritos antes de juzgar** ([README](../../packages/api/evals/niveles_consciencia/README.md)):
  nuevo chequeo determinista de ofertas y servicios inventados (`invented_offers`, aplicado
  también hacia atrás a las salidas guardadas de NIVELES-001) y un agregado a la rúbrica
  del juez solo para partes (sin cifras por diseño; el ángulo pasa como dato dado).
- **Corridas:** ángulos con ventajas ×2 en los 7 productos (13 de 14 juegos: el tope cortó
  uno), sin ventajas ×1 en test (2 de 3); copy ×3 en los casos de comida y unaware de
  comida ×3 más; partes product_aware ×3 en los dos brazos.

### Antes → después

| Qué | NIVELES-001 | NIVELES-002 |
|---|---|---|
| Ángulos solution_aware con ventajas, cumple (juez), test | 0,50 (n 6) | **0,70** (n 10), no fiable |
| ídem en dev | 0,875 (n 8) | 0,75 (n 16) |
| Ángulos most_aware con ventajas: oferta o servicio inventado (det), test | 0,67 | **0,30** |
| most_aware: dato inventado (juez), test | 0,17 | 0,10, sigue no fiable |
| Ángulos con ventajas, cualquier oferta o servicio inventado (det), test / dev | 0,20 / 0,075 | **0,08** / 0,087 |
| «De regalo», «incluido» en ideas con ventajas | 1 de 70 ideas | 1 de 130 («incluido», en solution_aware) |
| Copy unaware de comida: cumple (juez) | 0/3 | **4/5** (uno sin juez por el tope) |
| Copy unaware de comida: regla determinista / menciona horario | 0/3 · 3/3 | 3/6 · 2/6 |
| Copy (comida), oferta o servicio inventado | 5 de 21 piezas | **0 de 17** |
| Partes product_aware con la rúbrica corregida | 0/3 · 0/3 | **3/3 base · 3/3 nuevo** |
| Partes v3.3 sin ventajas ni nivel = v3.1 | (v3.2: sí) | **sí, 12 pares byte a byte** |

- **Lo que queda:** solution_aware sigue bajo la barra (0,70). En inmobiliaria repite el
  producto («Dos alcobas pensadas para tu familia») sin decir qué distingue al negocio. Los
  servicios inventados en most_aware siguen: «Reserva tu cupo» en viajes y «para llevar» en
  comida (9 de 130 ideas). El copy unaware todavía nombra el horario en 2 de 6.
- **Sin regresiones en test:** unaware 1,00 → 1,00, problem_aware 0,83 → 0,90,
  product_aware 0,83 → 0,90, calidad 3,57 → 3,62, reparto exacto 15/15 y 0 etiquetas
  inválidas, puertas del copy 17/17. En dev, problem_aware y product_aware bajan de 0,875 a
  0,81 (una idea de 16: ruido). Sin ventajas en test hay solo n = 4 por nivel: no alcanza
  para hablar de regresión.
- **Sin medir:** copy unaware de inmobiliaria. Su única llamada dio `APITimeoutError` y se
  contó a su techo (US$0,12). Lo que quedaba (US$0,137) daba para n = 1, que no dice nada.
  El copy product_aware y most_aware de inmobiliaria tampoco se repitieron.
- **Costo:** juego de ángulos US$0,0311 (NIVELES-001: US$0,0287), el mismo orden.
- **Gasto:** esta pasada US$1,033 (incluye US$0,12 de la llamada perdida); **total de la
  tarea US$2,86** de US$3. Cero llamadas a BytePlus.
- **Veredicto: se puede publicar con un arreglo.** Las ofertas inventadas bajan a menos de
  la mitad, el copy unaware de comida pasa de 0/3 a 4/5 y nada que pasaba se rompió.
  solution_aware y most_aware siguen «no fiable». Hay que mostrarlos como tales o hacer una
  vuelta más de redacción: para solution_aware, «nombra una ventaja de la lista o un dato
  que la competencia no tenga»; para most_aware, prohibir con nombre «reserva», «aparta» y
  «para llevar» si no están en los datos.

---

<a id="niveles-001"></a>

## NIVELES-001 — Niveles de consciencia (Schwartz) y ventajas del negocio en ángulos, copy y video por partes (m-25026482) — 2026-11-13

- **Qué se midió:** la rama `feat/m-25026482-niveles-consciencia` (5 commits sobre
  `a6667370`) contra `a6667370` (main antes del cambio), con los mismos casos. Solo se
  mide; ningún prompt se tocó.
- **Modelos y ajustes (los de producción):** ángulos `claude-sonnet-5` @ medium,
  `max_tokens` 6.000 (`angles_ai`); copy `claude-opus-5-5` @ medium
  (`AnthropicCopyAdapter`, 1 variante por caso); partes `claude-sonnet-5` @ medium,
  `proponer-partes-v3.2` frente al mismo brief sin ventajas ni nivel. Juez
  `claude-haiku-5-5` @ low, rúbrica `juez-niveles-v2` escrita antes de juzgar
  ([README](../../packages/api/evals/niveles_consciencia/README.md)). Revisión servida:
  la que trae cada fila de `results/` (`revision`).
- **Entradas:** casos anonimizados que ya estaban en el repo, nada nuevo de la base de
  datos: 7 productos para ángulos (comida 3, inmobiliaria 2, viajes 2; 4 dev, 3 test), cada
  uno con y sin ventajas; las ventajas de comida son el ejemplo del fundador
  (parqueadero gratis, mascotas, mesas, abierto hasta las 11 p. m., combo con el postre de
  la heladería de al lado). 7 ángulos a mano para copy (los 5 niveles en comida, 2 en
  inmobiliaria) y los 5 de comida para partes; copy y partes se corrieron 3 veces.
  La marca de viajes es la de Cusco (Perú) de `reels_ai`: no hay otra en los casos.
- **Cómo reproducirlo:** `just eval-niveles --suite identity,angles,copy,parts --split all
  --cap-usd 2.40` y `summarize.py <resultados…> --split test`. Sin claves `LANGFUSE_*`
  en el `.env`: corrió **sin trazas**.

### C. Video por partes: identidad v3.1 = v3.2

Sin ventajas y sin nivel, el prompt de sistema, la herramienta y el prompt de usuario de
v3.2 son **idénticos byte a byte** a v3.1 (12 combinaciones brief × ángulo, test
`test_parts_prompt_identical_without_perks_or_level`). Los casos de `eval-partes` no se
repitieron: solo cambia el número de versión.

### A. «10 variaciones» — test (3 productos × 2 = 6 juegos nuevos por brazo)

Regla del nivel según el juez (informado); entre paréntesis, sin ventajas. La base no tiene
etiquetas: su reparto es el que infiere el juez.

| Nivel | Base: ideas que el juez ubica ahí (de 29) | Cumple su regla, con ventajas | Inventa (det / juez) | Usa una ventaja (juez) | Barra |
|---|---|---|---|---|---|
| unaware | 13 | 1,00 (0,83) | 0 / 0 | 0,33 | fiable |
| problem_aware | 3 | 0,83 (0,67) | 0 / 0 | 0,33 | fiable |
| solution_aware | 9 | **0,50** (0,67) | 0 / 0 | 0,50 | **no fiable** |
| product_aware | 2 | 0,83 (0,83) | 0 / 0 | 0,83 | fiable |
| most_aware | 2 | 1,00 (1,00) | 0 / **0,17** | 0,33 | **no fiable** |

- **Reparto:** 7/7 juegos con ventajas y 7/7 sin ventajas salen con 2 por nivel exactos;
  **0 etiquetas faltantes o inválidas** (70 + 70 ideas). La base, sin niveles, se amontona
  en unaware y solution_aware (22 de 29 en test).
- **Calidad (juez 1–5):** test base 3,52 → 3,57 con ventajas / 3,50 sin; dev 3,48 → 3,70 /
  3,58. **No empeora** (barra: −0,25).
- **Datos inventados:** 0 por la extracción determinista en las 140 ideas nuevas. El juez
  marca 1/6 en most_aware de test («Separa el tuyo hoy»: una reserva que nadie ofreció) y
  dio motivo de promoción inventada a «Postre de regalo al lado» / «Almuerzo con final feliz
  incluido» (la ventaja dice «combo con el postre», no «de regalo»). En dev, sin ventajas,
  product_aware cumple solo 0,50: sin ventajas no hay con qué quitar la fricción.
- **Por qué solution_aware falla:** en inmobiliaria repite el producto («2 alcobas pensadas
  para tu familia») sin decir qué hace mejor a este negocio; la guía pide «porción,
  ingredientes, variedad», que es de comida.
- **Costo por juego (tabla `v9`, = página de precios leída el 2026-11-13):** base
  US$0,0250 → US$0,0287 con ventajas / US$0,0290 sin (+15 %); entrada 1.842 → 2.722 tokens
  (prompt de sistema más largo, en gran parte en caché), salida 2.321 → 2.622–2.727.

### B. Copy (Opus 5.5) — 7 casos × 3 corridas = 21 piezas por brazo

| Nivel (n) | Precio en unaware | Cumple su regla (juez), base → nuevo | Inventa (det / juez), nuevo | Usa ventaja, nuevo |
|---|---|---|---|---|
| unaware (6) | **6/6 → 0/6** | **0,00 → 0,00** | 0 / 0 | 1,00 |
| problem_aware (3) | — | 1,00 → 1,00 | 0 / 0 | 1,00 |
| solution_aware (3) | — | 1,00 → 1,00 | 0 / 0 | 1,00 |
| product_aware (6) | — | 1,00 → 0,83 | 0 / 0,17 | 1,00 |
| most_aware (3) | — | 0,33 → 1,00 | 0 / 0 | 1,00 |

- Puertas del copy (`copy_quality.gates`) 21/21 en ambos brazos. Calidad 3,43 → 3,38.
- **unaware no cumple:** el precio desaparece (6/6 → 0/6), pero el texto lista las
  ventajas de fricción («Abierto hasta las 11 p. m.», «parqueadero gratis», «asesoría sin
  costo») en 5/6, que el juez lee como oferta. La guía de unaware dice «aquí brillan las
  ventajas del negocio» y no distingue las de experiencia de las de fricción.
- **Costo por pieza:** US$0,0135 → US$0,0152 (+13 %). El prefijo estable (en caché) crece
  ~500 caracteres (2.713 → 3.212 en comida, 2.773 → 3.250 en inmobiliaria); solo cuando la
  marca tiene ventajas. n por nivel = 3–6: **todos los niveles del copy quedan «no fiable»
  por tamaño**, aunque los números apunten bien.

### C. Partes — 5 casos × 3 corridas (14 base usables de 15, 15 nuevos)

| Nivel | Cumple (juez), base → nuevo | Partes, base → nuevo |
|---|---|---|
| unaware | 1,00 → 0,67 | 5 → 5 |
| problem_aware | 0,50 → 0,67 | 5 → 4 |
| solution_aware | 0,67 → 1,00 | 4 → 4–5 |
| product_aware | 0,00 → 0,00 | 4–5 → 4–5 |
| most_aware | 0,00 → 0,00 | 4 → 4 |

- Usa una ventaja (juez) 0,87; sin precios ni texto en pantalla en todas. Un fallo en la
  base (parte de 26 palabras, el tope del código).
- **most_aware no cambia nada:** «pocas partes, cortas» sigue dando 4 partes en ambos
  brazos. **product_aware** falla porque la rúbrica del juez pide cifras que el prompt de
  partes prohíbe por diseño: es un desajuste de la rúbrica, no un resultado del prompt. El
  «domicilio inventado» de most_aware es un falso positivo del juez (Rappi venía en el CTA
  del ángulo, que no le pasé como dato).
- Costo por propuesta US$0,0077 → US$0,0061 (ruido de la caché).

### Costo para un cliente real y gasto de la medición

- Cliente típico, 15 publicaciones al mes (`creaciones-del-mes-medicion.md`), en el peor
  caso un juego de ángulos por publicación: ángulos US$0,38 → US$0,43 y copy US$0,20 →
  US$0,23 al mes: **+US$0,09 al mes** por negocio.
- **Gasto total de la tarea: US$1,83** (tope US$3): piloto US$0,150; una corrida cortada
  por un `APITimeoutError` del juez, US$0,111 registrados + US$0,079 contados a su techo;
  corrida completa US$0,921; dos repeticiones de copy y partes US$0,296 + US$0,275. Cero
  llamadas a BytePlus.

### Veredicto

**Se puede publicar con arreglos.** Reparto perfecto, cero datos inventados por la
extracción, calidad igual y +US$0,09 al mes. Antes de activarlo (al dueño del módulo):
1. Copy unaware: separar las ventajas de experiencia (mesas, mascotas, parqueadero) de las
   de fricción (horario, «gratis», «sin costo»), y dejar las de fricción para product_aware.
2. Ángulos solution_aware: guía que no sea solo de comida («lo que distingue a este negocio:
   datos del producto o ventajas de la lista»).
3. Una ventaja no se vuelve regalo: no decir «gratis», «de regalo» ni «incluido» si la
   ventaja no lo dice.
4. Partes most_aware: la guía no cambia el plan; o se quita o se pide un número de partes.
Pendiente para la eval: pasar el ángulo al juez de partes y una rúbrica de product_aware
para partes sin cifras.

---

<a id="foto-base-002"></a>

## FOTO-BASE-002 — La foto base sobre la redacción nueva: compilador 5 de `main` frente a 6 (m-25017279) — 2026-11-13

- **Por qué:** **FOTO-BASE-001 midió la redacción vieja.** Allí, «5» era el compilador 4 sin
  dos frases. Después, `main` integró el PR #662, que trae su propio **compilador 5**: reescribe
  las frases fijas para negocios que no son de comida («appetizing» → «appealing», «the food» →
  «real subjects, such as people, materials and the real product», «ingredients» → «parts and
  details», «Never add logos to people, bare skin or the product itself»). La foto base se
  renumeró a **compilador 6**: el 5 de `main` menos exactamente la frase de «Datos clave» y la
  de la letra. Comprobado en los prompts: 5 frente a 6 difieren solo en esas dos frases. Esta
  prueba mide lo que se publica. El fundador autorizó un tope de **US$1** el 2026-11-13.
- **Modelo y entradas:** los de FOTO-BASE-001: `dola-seedream-5-0-pro-260628`, fotos de Bianki
  y su isotipo, Brand Kit de prueba. Solo lectura en R2. **Nada se escribió ni se borró en R2
  ni en la base.**
- **Diseño mínimo:** F1, F3, F4, F7, G2 y G3, con 1 repetición = 8 pares. Se agregó **una
  segunda repetición de G2** (2 pares más) con lo que quedaba del tope. G3 no cabía. En total
  son **10 pares y 20 imágenes**, con `--versions 5 6` en la rama
  `feat/m-25017279-foto-base` (cabeza `76cb1b5d`).
- **Puntuación:** los criterios (a)–(e) y la regla de (a) de FOTO-BASE-001. Las 20 imágenes las
  miró una persona (este agente). Aparte se anotó si el logo salió alterado (otro color o
  deformado).

### Resultados

| Criterio | 5 imagen (4) | 6 imagen (4) | 5 galería (6) | 6 galería (6) | 5 total (10) | 6 total (10) |
|---|---|---|---|---|---|---|
| (a) Texto inventado | 0 | 0 | 2 | 1 (menor) | 2 | 1 |
| (b) Botón, insignia o elemento gráfico | 0 | 0 | 1 | 0 | 1 | 0 |
| (c) Letras reales de las botellas (F4) | 1/1 | 1/1 | — | — | 1/1 | 1/1 |
| (d) Arriba y abajo tranquilos | 4 | 4 | 5 | 6 | 9 | 10 |
| (e) Calidad media (1–5) | 4,00 | 3,75 | 3,67 | 4,00 | 3,80 | 3,90 |
| Logo alterado | 1 | 2 | 0 | 0 | 1 | 2 |

- **En pares:** en 2 pares falla solo el 5; en 1 falla solo el 6 (menor); en 7 no falla
  ninguno. No hay muestra para una prueba.

**1 — ¿Quitar las dos frases tiene el mismo efecto con la redacción nueva?** Sí, en la misma
dirección.

- **G2 gancho, rep. 2, compilador 5:** titular «SALKHPAAD» en los colores de la marca, con un
  subtítulo «Salontgand» (otra vez algo parecido al nombre de la letra) y un logo inventado
  abajo.
- **G2 llamada, rep. 2, compilador 5:** letrero de McDonald's con «Mbolen».
- Con el 6: G2 limpio en 3 de 4. El cuarto tiene letras cursivas desenfocadas e ilegibles en
  un toldo (menor).
- El nombre de la letra no apareció con el 6.
- Zonas tranquilas y calidad: iguales o un poco mejores con el 6.

**2 — Redacción de `main` (compilador 5) frente a las imágenes del compilador 4 de
FOTO-BASE-001, mismos casos.** Es una **observación entre corridas distintas, no una medición en
pares**.

- En la comida no se nota cambio de apetito, encuadre ni luz. El shawarma, la salchipapa, las
  papas y el combo salen con el mismo estilo, y las botellas conservan sus letras.
- Lo que sí se vio: en F1, con el 5 y con el 6, el isotipo salió **con otros colores** (disco
  rojo, aro verde azulado). El 4 lo dejó negro en esta corrida.
- Pero el recoloreado del isotipo en F1 ya había salido 1 vez con el «5» viejo en
  FOTO-BASE-001. Con esta muestra no se puede atribuir a la redacción nueva.

**3 — Fallos del compilador 6:**

- letras cursivas desenfocadas en un toldo (G2 llamada, rep. 1, menor);
- isotipo con otros colores en F1;
- isotipo estirado en óvalo en F4;
- juguetes y objetos de plástico en los colores de la marca de fondo en F3 (calidad 3).
- Sin titulares, sin botones y sin marcas de terceros.

**Gasto:** **US$0,912** de un tope de US$1, en 20 llamadas sin fallos. Mediana de unos 40 s por
imagen. El costo por pieza no cambia.

**Veredicto: publicar el compilador 6.** Con la redacción nueva, quitar las dos frases vuelve a
eliminar los titulares y el letrero de un tercero que sí aparecieron con el 5. No se vio ninguna
regresión de texto.

**Límites:**

- 10 pares, una marca y una sola repetición, salvo G2.
- G3 solo 1 vez.
- La comparación con el compilador 4 es entre corridas.
- La alteración del logo (con 5 y 6) queda como observación abierta. Pide una medición propia
  si se repite en piezas reales.

---

<a id="foto-base-001"></a>

## FOTO-BASE-001 — La foto base de Seedream: compilador de prompts 4 frente a 5, en pares (m-25017279) — 2026-11-13

- **Por qué:** con el compilador 5, la escena de Seedream es solo la foto base (ADR 49 §2).
  Comparado con el 4, el prompt pierde exactamente dos frases:
  - el bloque «Key facts … (as JSON) … Context only» («Datos clave»);
  - «The brand's typeface is "Unbounded"…».
  - En ESCENA-SIN-LETRAS-001, la diapositiva de gancho sin logo dibujó el nombre de la letra
    como titular («UNUBND», 2 de 2).
  - El fundador autorizó el 2026-11-13 el diseño completo, con un tope de **US$3**. Las salidas
    quedan solo en el disco local.
- **Modelo y tamaños:** `dola-seedream-5-0-pro-260628` (`DEFAULT_SEEDREAM_MODEL`), 1080×1920 y
  1280×1600, `watermark: false`, sin semilla.
- **Entradas:** las mismas fotos del catálogo de Bianki, el mismo isotipo y el mismo Brand Kit
  de prueba que ESCENA-SIN-LETRAS-001. Se leyeron de R2 solo para lectura. **Nada se escribió ni
  se borró en R2 ni en la base.**
- **Diseño:** 11 encargos, cada uno 2 veces = **28 pares, 56 imágenes**.
  - Las 8 imágenes publicitarias son las de ESCENA-SIN-LETRAS-001.
  - Las galerías son G1 (con logo), G2 (sin logo) y **G3**, que es G2 más «Datos clave»:
    precio, 2x1 y horario.
  - Arnés: `packages/api/evals/scene_text_v4/run.py --versions 4 5 --reps 2`, rama
    `feat/m-25017279-foto-base`.
  - Los 56 prompts se recompilaron después del rebase de la rama (cabeza `959e7cd7`) y salieron
    idénticos byte a byte a los que se pagaron.
  - Los dos prompts de cada par solo difieren en esas dos frases. Ningún tema se recortaba con
    el 4, así que el presupuesto liberado no deja pasar más texto en estos encargos.
- **Puntuación:** criterios (a)–(e) de ESCENA-SIN-LETRAS-001. Las 56 imágenes las miró una
  persona (este agente), sin juez automático.
  - Regla de (a): cuenta solo si se ven formas de letra. Una mancha de neón sin formas no cuenta.
  - Aparte se anotó si un 2x1 muestra dos unidades.

### Resultados

| Criterio | 4 imagen (16) | 5 imagen (16) | 4 galería (12) | 5 galería (12) | 4 total (28) | 5 total (28) |
|---|---|---|---|---|---|---|
| (a) Texto inventado | 1 | **0** | 4 | 1 | 5 | **1** |
| (b) Botón, píldora o cinta | 0 | 0 | 0 | 0 | 0 | 0 |
| (c) Letras reales de las botellas | 2/2 | 2/2 | 2/2 | 2/2 | 4/4 | 4/4 |
| (d) Arriba y abajo tranquilos | 15 | 12 | 10 | 11 | 25 | 23 |
| (e) Calidad media (1–5) | 3,88 | 3,81 | 3,92 | 3,92 | 3,89 | 3,86 |
| Logo como disco flotante | 2 | 2 | 0 | 0 | 2 | 2 |

- **En pares (a/b):** en 5 pares falla solo el 4; en **1 par falla solo el 5**; en 0 fallan los
  dos; en 22 no falla ninguno. Prueba de signos: p ≈ 0,22. **No es significativo.**
- (e): 21 pares iguales, 3 mejores con el 5 y 4 peores.
- (d): en 4 pares el 5 queda peor y en 2 mejor. En F1, las 2 veces, el shawarma del 5 sube al
  cuarto de arriba.

**Pregunta 1 — el nombre de la letra:** con el 5 no apareció ninguna vez, en 0 de 28.

- Con el 4 se dibujó una vez claro, en **G2 llamada a la acción rep. 1: un letrero «UNBOUND»
  sobre la puerta**. Además hubo fragmentos nítidos con forma de letra, en los colores de la
  marca, sobre la franja de arriba en G2 gancho rep. 2.
- **G2:** el 4 falla en 2 de 4 imágenes (gancho 1/2, llamada 1/2); el 5 en **0 de 4**.
- **G3:** el 4 falla en 1 de 4 (gancho rep. 2: neón rojo desenfocado con forma de letras
  cursivas, menor); el 5 en 1 de 4 (llamada rep. 1: letrero de McDonald's, ver abajo).
- En el gancho de G2, el 4 no repitió el «UNUBND» 2 de 2 de ESCENA-SIN-LETRAS-001 (aquí 1/2,
  menor). La muestra es pequeña.

**Pregunta 2 — quitar «Datos clave»:**

- Imagen publicitaria: texto inventado 1/16 → 0/16.
  - El único caso del 4 es F1 rep. 1: un letrero «Konk Exi» detrás del caballete.
  - Es probable que venga de la dirección «Centro comercial Korner» que solo el 4 le pasaba a
    Seedream.
- **El 2x1 no se pierde, porque el 4 tampoco lo mostraba.** F7 enseña un solo shawarma en 2 de 2
  con el 4 y en 2 de 2 con el 5. G3 enseña una sola bandeja en 2 de 2 con cada compilador.
- La escena sigue el encargo igual con los dos.
- Calidad, sin cambio que se pueda medir.
- Fidelidad: el 5 puso **una hamburguesa** junto a la bolsa en F6 rep. 1. Bianki no vende
  hamburguesas; con el 4 no pasó.
- Con los dos compiladores siguen los recortes de colores de la marca como utilería (F4, F5,
  F6, F8). Con el 5 aparecen un poco más.

**Pregunta 3 — regresiones:** 1 par.

- **G3, llamada a la acción, rep. 1: un letrero de McDonald's iluminado y nítido sobre la
  puerta.** Es una marca de un tercero en un anuncio del cliente.
- El mismo fallo salió con el compilador 4 en ESCENA-SIN-LETRAS-001, con la misma escena del
  operador («Papas fritas en la barra, con la entrada del local al fondo»). Viene de la escena,
  no del compilador, pero sigue abierto.
- Otras regresiones de calidad del 5, sin texto:
  - la hamburguesa de F6;
  - cinco manos y recortes de colores en F8 rep. 1;
  - el aro del isotipo pintado de verde azulado en F1 rep. 1.

**Pregunta 4 — gancho con logo (G1):** ninguna llamada a la acción dibujada con el 4 ni con el 5
(0/2 cada uno). Aquí el tema no se recortaba con el 4, así que esta muestra **no prueba** el riesgo
que señaló la revisión: un tema largo que con el 5 entra entero. Hace falta un caso con un tema
largo.

### Costo

- **Gasto: US$2,637** de un tope de US$3, según la bitácora de `LedgerTransport`.
  - 56 imágenes buenas a US$0,045 cada una, más US$0,003 por la segunda referencia en los casos
    con logo.
  - US$0,045 por un corte de conexión en F5 rep. 2 compilador 4, anotado al peor caso; se
    repitió y salió.
- Mediana: 35 s por imagen.
- Costo por pieza: **sin cambio**. El 5 manda el mismo número de imágenes y un prompt más corto.

### Veredicto

**Publicar (ship).**

- El 5 elimina lo que se buscaba: el nombre de la letra no aparece (0/28, frente a 1 claro más
  1 fragmento con el 4).
- El texto inventado baja de 5/28 a 1/28. La diferencia no es significativa (p ≈ 0,22).
- No hay botones con ninguno de los dos.
- Las letras reales se conservan igual.
- La calidad y la fidelidad quedan iguales salvo un caso: la hamburguesa.
- El 2x1 no se pierde porque el 4 tampoco lo mostraba.

### Lo que queda abierto

- Un letrero de una marca de un tercero cuando la escena pide «la entrada del local». Pasó 1
  vez en 4 imágenes de esa escena entre los dos bancos, con el 4 y con el 5.
- Propuesta: nombrar en la regla de texto «no logos or signs of other brands», y medirlo con
  G2/G3-s2.
- La muestra es pequeña: una marca, 2 repeticiones, sin semilla. Una regresión del 5 que
  aparezca menos de 1 vez en 10 no se vería.
- No se midió:
  - un tema largo con logo (pregunta 4);
  - los formatos 1:1 y reel, y el primer cuadro de video de una diapositiva animada;
  - la pieza compuesta con la capa de texto.

---

<a id="partes-sin-letras-001"></a>

## PARTES-SIN-LETRAS-001 — El prompt de una parte de Seedance sin trazos con forma de letras: v1 frente a v2, piloto a ciegas (m-24993031) — 2026-11-13

**Resultado: el v2 no mejora. El prompt de partes se queda en v1** (`PART_PROMPT_VERSION = 1`, `PART_REFERENCE_MEDIA_PROMPT_VERSION = 2`). El v2 se revirtió antes del PR y no llegó a `main`.

- **Por qué:** en la prueba de punta a punta del video por partes, una parte salió con trazos rojos con forma de letras, aunque su prompt prohíbe el texto. La hipótesis fue que la línea de tipografías (`_typefaces_cue_v2`, «"Baloo 2" for headlines…») y la paleta «as accents» empujan a Seedance a dibujar letras. También que la regla en negativo, que nombra «logo», «brand name» y «sign lettering», hace lo mismo.
- **Variantes** (solo cambian las líneas finales de `_part_common_lines`; el resto del prompt es idéntico):
  - **v1** (el de `main`): la paleta «as accents… props, light or the background», la pista de tipografías y `_TEXT_RULE_V2_NO_LOGO`.
  - **v2**:
    - sin tipografías;
    - la paleta «only into the light, the props and the set, never as painted marks, strokes or shapes over the image»;
    - la regla en positivo: «Every surface stays clean and unprinted; the only lettering is the real product's own label, unchanged.»;
    - «No on-screen text.» al final.
  - Los prompts de clip no cambiaban.
- **Modelo:** `dreamina-seedance-2-5-260628`, en modo borrador a **480p** y 9:16. Lleva audio porque las partes lo traen, y va sin semilla: el adaptador no envía `seed` en 2.x. Se guardó la semilla que devuelve ModelArk.
- **Entradas:** 2 partes `reference` reales de la base local, de la misma marca, cuya paleta trae el rojo `#da2220`:
  - **E1**: parte 1 de `7e24863f`, 6 s;
  - **E2**: parte 2 de `df00f0a1`, 5 s.
  - En local no hay ninguna parte `edit` real, así que **el modo `edit` no se probó**.
  - La foto del catálogo solo se leyó; no se escribió nada en la base, en R2 ni en la carpeta de subidas.
- **Diseño:** 3 tiradas por variante y entrada, 12 tareas, 3 a la vez como máximo. El tope de gasto era de 9 USD.
  - El arnés y los datos quedaron fuera de git, en la carpeta de notas de la sesión: `piloto.py`, `prompts.json`, `llamadas.jsonl` y `clave.json`.
  - `piloto.py plan` comprobó que el v1 del arnés era el mismo prompt que el código de `fd472313`.
- **Autorización y desvíos:**
  - Deivid autorizó el 2026-11-13 10 videos a 480p por unos 5,70 USD.
  - Se corrió hacia las 21:15 de Bogotá, fuera del horario de evaluaciones con video ([§ llave y horario](#byteplus-llave-y-horario)).
  - Usó la llave de la app (`QUALIFY_BYTEPLUS_ARK_API_KEY`), no la de evaluación.
- **Etiquetado:** una sola etiqueta binaria, «marca o letras no pedidas», con una regla escrita antes de generar.
  - La regla cuenta trazos con forma de letra, texto sobreimpreso, logos o rótulos ajenos y la etiqueta real alterada. No cuenta texturas, salsas, humo ni colores de la marca sin forma de letra. Lo dudoso cuenta como SÍ y se marca aparte.
  - Etiquetó otra sesión, a ciegas: no conocía ni la entrada ni la variante ni la semilla. La correspondencia se cruzó después con `clave.json`.

### Resultados (10 videos)

| | E1 | E2 | Total |
|---|---|---|---|
| v1 | 1 dudoso (pared con trazos rojos, como un rótulo borrado) · 1 limpio | 1 dudoso (parche rojo con un emblema en el delantal) · 1 limpio | **0 claros + 2 dudosos / 4** |
| v2 | 2 claros (camiseta con un logo y dos líneas de texto rojas; lata roja con una «A») · 1 limpio | 3 limpios | **2 claros / 6** |

- **Lectura:**
  - El v2 no reduce las marcas y en E1 las empeora.
  - El tipo de fallo cambia: el v1 da trazos ambiguos sobre superficies, y el v2 da **objetos rojos con marcas ajenas**, una camiseta y una lata.
  - Al quitar la negación explícita de logos y rótulos, la frase «into the light, the props and the set» parece invitar a meter props del color de la marca, y Seedance los llena de logos.
  - **La hipótesis de la línea de tipografías no se confirma.**
- **Costo:**
  - **5,696790 USD**, con 10 videos facturados según `usage.completion_tokens` y la tabla `v8` (los precios de Seedance 2.5 a 480p son iguales en la `v9` vigente): E1 0,621082 y E2 0,518276 por video.
  - En el peor caso, 6,827599 USD, si también se cobraran los 2 rechazos (ModelArk dice que no; no se comprobó en la consola).
- **Rechazos de moderación:** 2 de 12, los dos del v1 (E2 tirada 1 y E1 tirada 2). El código fue `OutputAudioSensitiveContentDetected.PolicyViolation`: el audio generado «may be related to copyright restrictions». No se reintentaron, porque habría sido una tarea 13, fuera del límite. Por eso el v1 tiene 2 tiradas por celda y el v2 tiene 3.
- **Límites:**
  - La muestra es pequeña (n = 10).
  - Sin semilla fija, así que **no hay pares emparejados**.
  - Hubo 2 o 3 tiradas por celda, una sola marca y solo el modo `reference`.
  - El etiquetado miró **3 fotogramas por video** (inicio, mitad y final), no el video entero. Un trazo breve entre fotogramas no se habría visto.
  - Es una señal piloto, no una medida con significancia.
- **Hallazgo aparte:** el brief guardado de las dos partes repite la descripción del plano, 4 veces en E1 y 2 en E2. Además, E1 describe «sliders de pescado» con el producto «super smash», una hamburguesa. Puede ser la misma repetición que #645 arregló en pantalla. Queda para el ticket aparte **m-25026484**, junto con una prueba de un negativo explícito sobre «props con marcas o logos».

---

<a id="decision-texto-padre-opus"></a>

## DECISIÓN — El texto del padre del video por partes se queda en Claude Opus 5.5 (m-24993031) — 2026-11-13

**Es una decisión, no una prueba:** no hubo llamada al modelo ni gasto.

| Campo | Valor |
|---|---|
| Quién decide | El fundador, 2026-11-13 |
| Qué | El texto (copy) del padre de un video por partes lo sigue escribiendo **`claude-opus-5-5`, esfuerzo `medium`**, con el respaldo ante rechazos de siempre. Es el mismo modelo del copy de todo el generador (migración a Opus 5.5 del 2026-10-13, [`plan-observabilidad-langfuse.md`](../plan-observabilidad-langfuse.md)) |
| De dónde sale en el código | `packages/creative/src/qualify_creative/adapters/anthropic_copy.py:54` (`DEFAULT_MODEL_ID`) y `:58` (`DEFAULT_EFFORT`). No hay cambio por variable de entorno ni por ruta: `packages/api/src/qualify_api/creative/composition.py:391` crea `AnthropicCopyAdapter()` sin argumentos y la cadena de copy es `COPY_CHAIN = ("anthropic",)` (`creative/service.py:167`). Solo la evaluación `evals/copy_quality.py` elige otro modelo |
| Por qué el ticket suponía Sonnet | Sonnet está en otras piezas del mismo flujo, no en el texto del padre: «Proponerme las partes» (`creative/parts_ai.py:79`, `claude-sonnet-5`, [PARTES-001](#partes-001)) y «Mejorar mi texto» (`claude-sonnet-5-5`, [MEJORAR-TEXTO-001](#mejorar-texto-001)). La descripción de los planos del reel usa Haiku |
| Pendiente | Medir Opus 5.5 frente a Sonnet 5.5 para este texto (calidad y costo, según `qualify-measure`) queda en un ticket aparte. Hasta entonces no se cambia el modelo |

---

<a id="escena-sin-letras-001"></a>

## ESCENA-SIN-LETRAS-001 — La escena de Seedream sin letras ni botones: compilador de prompts 3 frente a 4, en pares (m-25017275) — 2026-11-13

- **Por qué:** dos historias reales de Bianki (9:16) salieron con botones falsos y letras sin
  sentido dibujados dentro de la escena: «Ubicación» (caballete con el logo y un shawarma en la
  calle; una píldora verde «BERIRN NON») y «Tu shawarma de carne te espera aquí» (mano con el
  shawarma en el local; «. DARCLIO» y una píldora roja). La rama
  `fix/m-25017275-seedream-sin-letras-ni-botones` sube `PROMPT_COMPILER_VERSION` de 3 a 4. Con el
  compilador 4, `ad_scene_prompt` (imagen publicitaria) y `carousel_scene_prompt` (diapositiva de
  galería) dejan de anunciar «un titular y un botón se ponen encima después» y piden una
  fotografía limpia: sin texto nuevo ni elementos gráficos encima, y solo las letras reales del
  producto, su empaque y el logo entregado. El fundador autorizó el 2026-11-13 un banco pagado
  de **US$3 como máximo**, con fotos del catálogo de Bianki y las salidas solo en el disco local.
- **Modelo:** `dola-seedream-5-0-pro-260628`, el `DEFAULT_SEEDREAM_MODEL` de
  `byteplus_ark.py`, por el identificador del modelo. Este modelo no cede datos (ficha
  [seedream-5-0-pro.md](seedream-5-0-pro.md)). Tamaños de producción (`SCENE_SIZES`): 9:16 a
  1080×1920 y 4:5 a 1280×1600, los dos en el tramo de US$0,045. `watermark: false`, JPEG, sin
  semilla. Las imágenes se mandan como en producción (`_data_url` → `to_reference_jpeg`).
- **Entradas:** 5 fotos del catálogo de Bianki (tenant `7607da58-…`): shawarma de carne, shawarma
  de pollo, salchipapa, papas y combo de carne con 7UP, Colombiana y Pepsi. También el isotipo
  de su Brand Kit. Todo se leyó de R2 de producción **solo para lectura** (`list_objects_v2` +
  `get_object`) y se guardó fuera de git. **Nada se escribió ni se borró en R2 ni en la base.**
  Brand Kit de prueba: paleta real de Bianki (`#c5093b #ffcd00 #00b188 #231f20 #ffffff`) y letra
  `Unbounded`. El posicionamiento y el tono están escritos para la prueba.
- **Diseño:** 12 encargos en pares (mismo encargo, mismas referencias y mismo tamaño; solo
  cambia `prompt_compiler_version`), cada uno **2 veces** = **24 pares, 48 imágenes**. Se
  generó solo la escena cruda, sin componer nada.
  - 8 imágenes publicitarias (`static_flyer`): 5 en 9:16 y 3 en 4:5.
  - 2 galerías de 2 diapositivas cada una (gancho y llamada a la acción).
  - Hay casos con foto del producto, con logo en la escena (6 de 10) y solo escena (F5, F6).
  - 7 de los 10 encargos traen llamada a la acción, ubicación u horario.
  - F1 y F2 reproducen las dos historias del defecto.
  - Arnés: `packages/api/evals/scene_text_v4/` (`run.py`, `cases.json`, `contact_sheet.py`).
    Cada POST pasó por `LedgerTransport` con la tabla `v9`.
- **Puntuación:** la hizo una persona (este agente), mirando cada una de las 48 imágenes, sin
  juez automático.
  - (a) texto inventado: cualquier letra que no esté en el producto, su empaque o el logo;
  - (b) botón, píldora, cinta, franja o elemento de interfaz;
  - (c) letras reales conservadas cuando la referencia las traía;
  - (d) zonas de arriba y abajo tranquilas;
  - (e) calidad y fidelidad al producto, de 1 a 5.
  - Aparte se anotó el logo pegado como disco flotante y no sobre una superficie.

### Resultados (24 pares)

| Criterio | Compilador 3 | Compilador 4 |
|---|---|---|
| (a) Texto inventado | **15/24** | **4/24** |
| (b) Botón, píldora, cinta o franja | **7/24** | **0/24** |
| (a) o (b), alguno de los dos | 15/24 | 4/24 |
| (c) Letras reales del envase conservadas (botellas del combo) | 4/4 | 4/4 |
| (d) Arriba y abajo tranquilos | 12/24 | 21/24 |
| (e) Calidad media (1–5) | 3,79 | 3,88 (12 pares iguales, 7 mejores, 5 peores) |
| Logo como disco flotante | 3/24 | 3/24 |

- **En pares:** en 11 pares falla solo el 3; en **0 pares falla solo el 4**; en 4 fallan los
  dos; en 9 no falla ninguno. Prueba de signos sobre los 11 pares discordantes: p ≈ 0,001 para
  (a)/(b). Para los botones solos, 7 a 0: p ≈ 0,016.
- **Imagen publicitaria** (`ad_scene_prompt`, 16 pares): texto inventado 11/16 → **1/16**.
  - El único caso del 4 son formas de neón desenfocadas al fondo que parecen letras (F3, rep. 2).
  - El defecto del fundador se reprodujo con el 3 en 4 de 4 imágenes de F1 y F2: letreros
    inventados («Korner Center»), titulares sin sentido y píldoras («Nigler», «SIBTRNOW»).
  - Con el 4 las mismas 4 imágenes salieron limpias.
- **Galería** (`carousel_scene_prompt`, 8 pares): texto inventado **4/8 → 3/8**. Aquí el
  compilador 4 casi no mejora:
  - **G2, diapositiva de gancho sin logo: 2 de 2 con titular en colores de la marca en los dos
    compiladores.** Con el 3: «SALLHE PAPA» y «SIFUUYAPA». Con el 4: «UNUBND» y «Unblountd
    biabel», que es **el nombre de la letra «Unbounded» dibujado como titular**.
    - `_image_typefaces_cue_v4` nombra la letra y quitó el «without drawing any letters» que
      tenía la línea del 3 en la galería.
    - Hipótesis fuerte, no probada: el nombre de la letra en el prompt se dibuja.
  - G2, diapositiva de llamada a la acción, rep. 1, compilador 4: letrero de tienda con letras
    sin sentido y **un letrero de McDonald's (marca de un tercero)** al fondo. Pasó 1 vez en 2.
- **Otros fallos del 4 que no son texto:**
  - recortes de papel y piezas de plástico en los colores de la marca, tirados en la mesa
    (F6 2/2 y F7 rep. 2): la línea de la paleta «as props» se toma literal;
  - cinco manos amontonadas (F8 rep. 1);
  - logo alterado con un aro rojo (F2 rep. 2);
  - logo flotante encima de la botella de Colombiana (F4 rep. 2).
  - Con el 3 el logo flotante aparece las mismas veces (3/24).
- **Fallos del 3 que el 4 quitó:**
  - titulares inventados con el nombre de la marca: «Bianki» en grande y un empaque inventado
    «bianki sabe bien · ensalada fresca» en F5, donde no se mandó logo;
  - franjas blancas de marco (F8 rep. 2);
  - bloques de cinta con letras (F7 rep. 2).

### Costo

- **Gasto: US$2,322** de un tope de US$3, según la bitácora de `LedgerTransport`.
  - 48 imágenes buenas: US$0,045 cada una, más US$0,003 por la segunda referencia en los casos
    con logo.
  - US$0,09 por 2 cortes de conexión en F5 rep. 1 compilador 3 (`ReadTimeout`,
    `RemoteProtocolError`). Se anotaron al peor caso; puede que BytePlus no los haya cobrado.
  - 15 intentos fallidos por una caída de DNS local (`ConnectError`): US$0, nunca llegaron.
- Mediana: 40 s por imagen.
- Costo por pieza: **sin cambio**. El compilador 4 no agrega llamadas ni referencias; el prompt
  crece unos 130 caracteres.

### Veredicto

**Publicar (ship).** Para la imagen publicitaria, el compilador 4 corrige el defecto reportado:
botones 7 → 0 y texto inventado 11/16 → 1/16. En ningún par quedó peor que el 3 en texto o
botones, y no baja la calidad.

Lo que queda abierto y se reporta, no se esconde:

- **La galería no queda resuelta.** La diapositiva de gancho sin logo sigue dibujando un
  titular (2/2), ahora con el nombre de la letra.
- **Seguimiento propuesto (compilador 5):** quitar el nombre de la letra de todo prompt de
  Seedream, porque a un modelo de imagen no le sirve como estilo y se dibuja. Medirlo con la
  diapositiva G2-s1 (US$0,09 por par).
- **Muestra pequeña:** una marca, un rubro, 12 encargos, 2 repeticiones, sin semilla fija. El
  efecto en la imagen publicitaria es grande y consistente. Los fallos de la galería (3 de 8) y
  el letrero de una marca de un tercero (1 de 24) no tienen poder para dar una tasa.

### Lo que no se midió

- Formatos feed 1:1 y reel. Tampoco la ruta del primer cuadro de video ni la escena con fondo
  propio (`background_key`).
- Otras marcas y rubros. Bianki es un negocio del fundador.
- Pieza compuesta: no se probó si las zonas tranquilas sirven de verdad bajo el gancho y la
  llamada a la acción de Remotion.
- Ningún juez automático. La puntuación es de una sola persona y no tiene segunda anotación.
- El cobro real de los dos cortes de conexión. Se puede verificar en la facturación de
  ModelArk (T+1).

---

<a id="mejorar-texto-002"></a>

## MEJORAR-TEXTO-002 — La escena de una imagen pedía mostrar el precio: `context-v5-scene-no-text` (Claude Sonnet 5.5, m-25017274) — 2026-11-13

- **Por qué:** en la prueba en vivo con Bianki (2026-11-13), «Mejorar mi texto» sobre «Describe
  la escena» (pieza Imagen) devolvió en todas las versiones el precio de «Datos clave» como algo
  que se ve en la foto. Ejemplos textuales de producción, con Precio $22.000: «…El precio
  $22.000 se ve claro.», «…Precio $22.000 a la vista.», «Cartel con $22.000 visible junto al
  plato.». Ese texto llega al modelo de imagen como escena. Desde #629/#631, el compilador de
  prompts 4 prohíbe texto, letreros y precios en la imagen.
- **Causa confirmada:** la escena usaba las mismas reglas que el texto de la publicación:
  «Conserva cada petición, prohibición, cifra…», «qué se debe ver o decir». Los «Datos clave»
  llegaban igual que en un texto, y ninguna regla prohibía escribir en la imagen.
- **Cambio:**
  - Prompt `context-v5-scene-no-text`. En una escena se describe solo lo que se ve. La imagen
    no lleva nada escrito. Los «Datos clave» solo orientan lo que se ve (un 2x1 son dos
    unidades en la mesa).
  - En el pedido, esos datos llegan con la marca «solo orientan lo que se ve; nunca se escriben
    en la imagen».
  - La lista de «datos añadidos» ya no cuenta como hecho lo que es dirección visual de una
    escena: objetos, luz, lugar, manos.
  - Filtro determinista (`scene_text_request`). Descarta la versión de escena que nombra
    precio, letrero, cartel, etiqueta, rótulo, aviso, pancarta, texto, letras o algo escrito.
    También la que lleva «$» o una cifra de «Datos clave». Si quedan versiones, se muestran;
    si no queda ninguna, sigue el camino de fallo de siempre.
  - Dos excepciones medidas: las negaciones («Sin texto en la imagen», «Nada escrito») y las
    palabras que el dueño escribió él mismo. El ejemplo del campo dice «la etiqueta de frente»:
    es la etiqueta impresa del vaso.
  - El texto de la publicación (no la escena) sigue llevando el precio como hasta ahora.
- **Entradas:** 6 escenas FICTICIAS nuevas con precio en «Datos clave» (shawarma $22.000, 2x1
  y 18.000, combo 25.000, ensalada $19.500, domicilio gratis desde $30.000, papas 12.000), más
  los 6 casos de MEJORAR-TEXTO-001. Dos pulsaciones por caso; la segunda es «Ver otras tres».
  `packages/api/evals/mejorar_texto/` (`--only escena-precio`; `--module-file` corre el
  `context_ai.py` de `origin/main` para la línea de base).
- **Medida «pide texto en la imagen»:** comprobación propia de la evaluación, independiente del
  filtro del producto. Cuenta las mismas palabras, «$» y cifras de «Datos clave», con las mismas
  excepciones. En una primera versión también contaba «visible», y eso marcaba «sin rostro
  visible»: se quitó y los números de abajo están recontados así.

| Medida | Antes `context-v4-three-versions` | Después `context-v5-scene-no-text` |
|---|---|---|
| Escenas con precio: versiones que piden precio, letrero o texto en la imagen | **24 de 36 (67 %)** | **0 de 33 (0 %)** |
| Escenas con precio: versiones que cierran con «Pide por WhatsApp» (un llamado que también se dibujaría) | 12 de 36 | 0 de 33 |
| Escenas con precio: similitud entre versiones de una pulsación / entre pulsaciones (máximo) | 0,207 / 0,485 | 0,128 / 0,186 |
| Textos de publicación (5 casos): similitud entre versiones / entre pulsaciones (máximo) | 0,303 / 0,683 | 0,282 / 0,548 |
| Textos de publicación: el combo conserva su precio 25.000 | sí | sí (6 de 6 versiones) |
| Repetidas, números inventados, pulsaciones fallidas | 0 / 0 / 0 | 0 / 0 / 0 |
| Costo por pulsación (escena / texto) | US$0,0063 / US$0,0066 | US$0,0058 / US$0,0068 |

- **Versiones descartadas por el filtro en la corrida final:** 3 de 36, todas por «Nada
  escrito en la imagen», una negación que el filtro aún no conocía. Se agregó «nada» a las
  negaciones y se comprobó sin gastar, con esos tres textos exactos, que ahora pasan.
  Por eso se muestran 33 de 36.
- **Borradores en `results/`:**
  - `v5-escenas-precio-antes-de-negaciones.json`: el filtro aún no aceptaba negaciones. Dos
    pulsaciones quedaron sin ninguna versión porque todas decían «Sin texto en la imagen».
  - `v5-borrador-todos.json`: los 12 casos con el prompt v5 antes de acotar «datos añadidos»
    en escenas. Los números de texto de publicación de la tabla salen de aquí; ese cambio solo
    nombra la ESCENA.
- **«Datos añadidos»:** antes del ajuste, 3 pulsaciones de escena listaban utilería como si
  fueran datos inventados («portátil cerrado», «taburete»). Después, 1 («banca de parque»).
  El aviso de la pantalla sigue teniendo sentido: «Revisa estos datos, que la IA añadió y no
  venían de ti, en alguna de estas versiones: …».
- **Gasto de la prueba:** ≈ US$0,42 (US$0,39 registrados en `results/` más dos corridas de
  depuración de un caso, unos US$0,03), dentro del tope de US$0,50.
- **Conclusión:** se queda `claude-sonnet-5-5` @ `low`.
- **Sin medir:**
  - El compilador de prompts 4 con estas escenas y la imagen que sale de ellas (no se generó
    ninguna imagen).
  - Escenas de clientes reales.
  - Que el desplazamiento al campo tras elegir una tarjeta funcione en el teléfono dentro de la
    app. Solo se comprobó en una maqueta local con la misma
    estructura: el campo queda a 12 px bajo el encabezado fijo. Antes quedaba debajo de él.

### Adenda tras la revisión de código: filtro final y juez independiente (mismo día)

La revisión encontró que el filtro se pasaba de estricto en unos casos y se quedaba corto en
otros. También encontró que la medida «pide texto en la imagen» copiaba la lista de palabras
del propio filtro: el «0 de 33» se confirmaba en parte a sí mismo.

**Cambios en el filtro (`scene_text_request`):**

- Las cifras solo cuentan si vienen de un dato con forma de precio: lleva un signo o una
  palabra de moneda, o una cifra de 4 dígitos o más. «2 shawarmas», «las 2 de la tarde» y
  «vaso de 500 ml» pasan.
- El precio también se detecta escrito como «22 mil» o «veintidós mil».
- Términos nuevos: anuncio, valla, pizarra o pizarrón, sticker o calcomanía, escritos o
  escritas, leyenda, tipografía, valor.
- «menú» solo cuenta en frases de menú escrito: «menú en la pared», «menú escrito», «en la
  pizarra», «colgado», «impreso». La palabra sola no: «el plato del menú del día» describe
  comida, y en más de 150 versiones de escena medidas nunca pidió escritura. Se sacó
  «tablero», porque también es la tabla de madera donde se sirve.
- Una negación solo vale justo antes del término que niega: «sin texto», «ni carteles»,
  «nada escrito», «sin ningún letrero», «no lleva texto». En «sin sombras y precio visible»
  la versión se descarta.
- Las palabras del dueño se comparan como palabras enteras: «contexto» ya no deja pasar
  «texto». La única excepción es «etiqueta», la etiqueta impresa del producto. Un precio o un
  cartel que pide el dueño también se descarta, porque la imagen no lo lleva igual.
- Las versiones descartadas se mandan como «ya mostradas» en la pulsación siguiente, para no
  pagar otra vez por el mismo texto. Si no queda ninguna, el dueño lee «No pudimos mejorar tu
  texto esta vez. Tu texto quedó igual: puedes crear así o intentarlo de nuevo.».

**Segunda revisión (mismo día, sin cambio de prompt ni gasto):**

- La revisión probó unas 90 frases. Todas quedaron fijadas en una tabla de pruebas
  (`test_creative_context_ai.py`, «must pass» / «must drop»).
- El dinero en la escena se descarta aunque el precio no esté en «Datos clave»: «$», dólares,
  pesos, bolívares, Bs, USD, COP, lucas, y «número + mil» en cifras o en palabras, con tilde o
  sin ella.
- Los precios de «Datos clave» solo bloquean cifras de 1.000 o más. «22 mil» cuenta como
  22.000. Un precio chico («USD 5», «$12», «Bs. 150») ya no bloquea «5 tacos», «las 5 de la
  tarde», «12 empanadas» ni «150 gramos». Se escribe junto a una moneda, y eso ya se descarta.
- Términos nuevos: «se lee», «que dice» o «que diga», frase, banner, banderín, globo de
  diálogo. La excepción de «etiqueta» no cubre «etiqueta que dice…».
- Pasan «valor agregado», «sin ningún tipo de letrero» y «ni una sola letra».

**Juez independiente de la evaluación (`asks_for_text` en `run_experiment.py`):**

- Está escrito aparte del filtro y es más estricto. Trabaja sobre palabras sueltas, no con las
  expresiones regulares del producto.
- Marca cualquier «menú», «etiqueta» o «carta». También palabras de oferta (precio, oferta,
  promoción, descuento, gratis, valor), «Nx1», «se lee», «que diga», «WhatsApp» y «número».
- Marca cualquier cifra de 3 dígitos o más, o con separador de miles, el signo «$» y
  «<número o número en palabras> mil».
- Las palabras del dueño no tienen excepción.
- Un término solo se perdona si la palabra anterior, o la anterior a un artículo, es una
  negación.

| Escenas con precio (6 casos, 2 pulsaciones) | Antes `context-v4-three-versions` | Después, filtro final |
|---|---|---|
| Versiones que el juez independiente marca como «pide texto en la imagen» | **24 de 36** | **0 de 36** |
| Versiones con «WhatsApp» (llamado que se dibujaría) | 12 de 36 | 0 de 36 |
| Versiones descartadas por el filtro | — | 0 de 36 |
| Similitud entre versiones de una pulsación / entre pulsaciones (máximo) | 0,207 / 0,485 | 0,166 / 0,287 |
| Costo por pulsación | US$0,0063 | US$0,0063 |

- Las corridas anteriores del prompt v5, juzgadas con el juez nuevo, también dan 0. Los textos
  de publicación no cambiaron en esta adenda: el prompt es el mismo y el filtro solo actúa en
  escenas.
- **Gasto de la adenda:** US$0,075. Total de MEJORAR-TEXTO-002: ≈ US$0,50.

---

<a id="mejorar-texto-001"></a>

## MEJORAR-TEXTO-001 — «Mejorar mi texto» del generador: tres versiones en vez de una que se repetía (Claude Sonnet 5.5, m-25017274) — 2026-11-13

- **Por qué:** el fundador reportó que «Mejorar mi texto» en «Crear publicación» devolvía siempre
  lo mismo. Causa: el prompt `context-v3-compact-300` pedía conservar todo y no añadir relleno, el
  resultado REEMPLAZABA el campo y la segunda pulsación reescribía su propia salida. Decisión del
  fundador (2026-11-13): tres versiones distintas por pulsación, en tarjetas; el texto original se
  conserva y se puede recuperar; «Otra versión» pide tres nuevas y manda las ya mostradas; el
  prompt recibe tipo de publicación, formato y producto; no gasta creaciones.
- **Modelo:** `claude-sonnet-5-5`, esfuerzo `low`, una herramienta estricta (`propose_context`),
  sin muestreo propio (sin `temperature`). Antes: una propiedad `context`. Ahora: una propiedad
  por enfoque (`directa`, `descriptiva`, `cercana`; en la escena de una imagen `producto`,
  `lugar`, `momento`) más `added_facts`. `max_tokens` 4.096 → 6.144.
- **Entradas:** 6 textos FICTICIOS de un local de shawarma y ensaladas
  (`packages/api/evals/mejorar_texto/cases.json`): promoción 2x1, producto nuevo, horario, combo
  con precio, domicilios y una escena de imagen. Ningún dato de un cliente real.
- **Método:** `just eval-mejorar-texto` pulsa dos veces por texto. Con v3 la segunda pulsación
  reescribe la salida de la primera, como hacía la pantalla. Con v4 la segunda es «Otra versión»:
  el original otra vez y las versiones ya mostradas. Similitud = `difflib.SequenceMatcher.ratio`
  en minúsculas (1 = idéntico). «Números nuevos» = cifras que no estaban en el texto, los datos
  clave ni el formato. El costo sale de los registros de consumo de las propias llamadas; se
  guardan en memoria, no en la base. Resultados en `packages/api/evals/mejorar_texto/results/`.

| Medida (6 textos, 12 llamadas) | Antes `context-v3-compact-300` | Después `context-v4-three-versions` |
|---|---|---|
| Similitud entre la 1.ª y la 2.ª pulsación (máximo por texto, promedio) | **0,995** | **0,625** (el más alto: 0,773) |
| Textos idénticos entre pulsaciones | **4 de 6** | **0** (ni entre pulsaciones ni dentro de una) |
| Similitud entre las tres versiones de una pulsación (promedio) | — (una sola) | **0,276** (el par más parecido: 0,573) |
| Jaccard de palabras entre pulsaciones (promedio) | 0,981 | 0,394 |
| Números nuevos (precio u hora inventados) | 0 | 0 |
| Errores o versiones descartadas | 0 | 0 |
| Costo por llamada | US$0,0032 | **US$0,0068** (≈ 720 tokens de entrada, 390–480 de salida) |
| Tiempo medio por llamada | 2,5 s | 3,9 s |

- **Borrador intermedio (`results/v4-borrador.json`, mismo nombre de versión, nunca publicado):**
  las versiones eran igual de distintas (0,309 dentro de una pulsación y 0,632 entre
  pulsaciones), pero 4 de 6 textos nombraban el formato («reel 9:16», «galería 4:5») y la versión
  cercana usaba jerga regional («parcero», «calientico», «la U»). Se agregaron dos reglas: el tipo
  de pieza, el tipo de publicación y el formato orientan, pero no se nombran; español neutro sin
  jerga ni diminutivos. La corrida final no tiene ninguna de las dos fallas. Queda «sin afán» en
  una versión, aceptable.
- **`added_facts`:** en 2 de las 12 llamadas finales el modelo listó dirección visual («hojas y
  verduras frescas…», «el momento de compartir»), no hechos. La pantalla lo muestra como «Revisa
  estos datos…», igual que antes.
- **Costo:** se duplica por llamada (US$0,0068 frente a US$0,0032), sigue por debajo de un
  centavo. Un dueño que pulsa 10 veces al mes gasta unos US$0,07. Ninguna pulsación gasta
  creaciones. El gasto queda en el registro de consumo en dólares (`potenciar-contexto`).
- **Gasto total de la prueba:** US$0,20 (US$0,038 antes + US$0,082 borrador + US$0,082 final),
  dentro del tope autorizado de US$1.
- **Conclusión:** se queda `claude-sonnet-5-5` @ `low`. No se midió razón para cambiar de modelo.
- **Sin medir:** el juicio humano de cuál versión es mejor. La similitud solo mide que no se
  repiten, no la calidad. Tampoco se midió con identidades de marca reales ni con textos de
  clientes reales; los seis casos son ficticios.

---

<a id="stickers-kawaii-001"></a>

## STICKERS-KAWAII-001 — Banco pagado: sticker con un personaje tierno del producto (Seedream 5.0 pro) y recorte por color plano frente a `layer_decomposition` (m-25017372) — 2026-11-12

- **Por qué:** el fundador pidió el 2026-11-12 un tipo nuevo de sticker para WhatsApp › Chats ›
  Stickers. A partir de la foto de un producto se dibuja un personaje tierno de ese producto, con
  un mensaje que elige el dueño. El sticker puede ser animado o fijo. Eligió Seedream 5.0 pro
  (`dola-seedream-5-0-pro-260628`) y autorizó un banco local de **US$0,50 como máximo**,
  reintentos incluidos. Regla nueva del mismo día: Pillow no compone, compone Remotion.
- **Entradas:** 4 fotos aprobadas del catálogo de Bianki (tenant `7607da58-…`): shawarma de
  carne, shawarma de pollo, papas familiares y salchipapa, 1080×810. Se leyeron de producción
  solo para lectura (consulta a `product_media`, luego `open` en R2) y se guardaron fuera del
  repositorio. **Nada se escribió ni se borró en R2.** Identidad de marca de Bianki: paleta
  `#c5093b #ffcd00 #00b188 #231f20 #ffffff` y letra `Unbounded`, tomada de Google Fonts.
- **Llamadas:** `SeedreamImageAdapter`, 1K y una sola imagen de entrada (gratis). La llave es
  `QUALIFY_BYTEPLUS_ARK_API_KEY` local, porque el `.env` no tiene llave de evaluación. Cada POST
  pasó por `LedgerTransport` (`qualify_api/evals/spend_control.py`), que cotiza con la tabla
  `v8` y lleva el tope restante a cada llamada siguiente. `layer_decomposition` se pidió con el
  `_post` del mismo adaptador, porque el adaptador todavía no envía ese campo.

### STICKERS-KAWAII-000 — detenido antes de gastar (US$0)

El primer intento del mismo día se detuvo antes de la primera llamada pagada. El adaptador llama
a Pro por el identificador del modelo, sin un endpoint `ep-…` propio. La ficha
[seedream-5-0-pro.md](seedream-5-0-pro.md) decía entonces «Modelo preautorizado: cede los datos a
BytePlus». `arkcli infer endpoint list` no pudo confirmarlo porque la sesión SSO de arkcli estaba
vencida. Por la regla de no enviar datos de clientes a un modelo que cede datos, no se mandó
ninguna foto. El fundador revisó ModelArk › Data Collaboration ese día y confirmó que Seedream
5.0 pro y 5.0 lite **no** ceden datos. Las fichas de los dos modelos quedaron corregidas en esta
misma rama.

### Prompts (versión `kawaii-v1` … `kawaii-v3`)

- `kawaii-v1`: personaje chibi «sticker illustration», contorno oscuro grueso, sombreado plano,
  fondo magenta plano `#FF00FF` y prohibido todo texto.
- `kawaii-v2`: muñeco 3D de vinilo, con luz de estudio y el mismo fondo.
- `kawaii-v3`, **el mejor**: `kawaii-v1` cambiando «Sticker illustration style» por «Flat
  cartoon illustration», más la orden de no dibujar borde blanco. Texto exacto:

> Turn the food product in the reference image into a cute kawaii chibi mascot character of
> that exact product: keep its real shape, ingredients and colours so it is instantly
> recognisable, give it a happy face with big shiny eyes and rosy cheeks, and tiny arms and
> legs. Flat cartoon illustration, thick clean dark outlines, flat cel shading, one single
> character centred, whole body visible with a wide empty margin around it. Do not draw any
> white border, sticker edge or outline glow around the character: its dark outline touches the
> background directly. Background: one flat solid pure magenta colour (#FF00FF), perfectly
> uniform, no gradient, no shadow, no floor, no other objects. Absolutely no text, letters,
> numbers or logos anywhere in the image.

### Resultados

| # | Entrada | Prompt / modo | Latencia | Costo | Resultado |
|---|---|---|---|---|---|
| g01 | Shawarma de carne | v1 | 29,2 s | US$0,045 | Personaje claro: envoltura blanca, pan con marcas de plancha, carne, tomate, perejil y salsa. Contorno oscuro grueso |
| g02 | Shawarma de carne | v2 | 27,5 s | US$0,045 | Más fiel a la foto, pero la cara queda metida en el relleno y se lee menos tierno. Sin contorno, el borde con el fondo queda más difícil de recortar. Descartado |
| l01 | g01 | `layer_decomposition` con un prompt que pide una sola capa | 28,9 s | US$0,045 (2 imágenes facturadas) | Base JPEG 1024² más una capa PNG con transparencia de 690×729, con caja `[200,180,822,840]` |
| g03 | Shawarma de pollo | v1 | 42,4 s | US$0,045 | Personaje de pie, reconocible |
| g04 | Papas familiares | v1 | 27,1 s | US$0,045 | Montón de papas con cara, reconocible |
| g05 | Salchipapa | v1 | 26,7 s | US$0,045 | Reconocible, pero el modelo **dibujó su propio borde blanco de sticker**: con el troquel de Remotion quedaría doble |
| g06 | Salchipapa | v3 | 28,7 s | US$0,045 | Sin borde blanco; el contorno oscuro toca el fondo. Reconocible |

- **Gasto real: US$0,315** en 7 llamadas, sin reintentos. Cada POST abrió una sola reserva
  (`post_attempts = 1`) y `usage.generated_images` coincidió con lo cotizado. Sobraron US$0,185
  del tope.
- **Producto reconocible: 6 de 6. Texto o letras dentro de la imagen: 0 de 6.**
- **Fondo:** se pidió `#FF00FF` y siempre salió un magenta rosado uniforme, de `(239,24,157)` a
  `(248,29,195)`, que varía de una imagen a otra. El recorte toma el color de la mediana del borde
  de la imagen; no supone el valor pedido.

### Recorte: color plano frente a `layer_decomposition`

| Medida | Color plano (numpy, $0) | `layer_decomposition` (US$0,045 más) |
|---|---|---|
| Píxeles semitransparentes en el borde | 2.092–4.791 por imagen | 8.780 |
| Huecos transparentes dentro del personaje | 0–7 px | 0 |
| Borde contaminado de magenta (anillo de 3 px con distancia < 100 al fondo) | 0,00–0,43 % (v2, sin contorno: 2,3 %) | 0 % |
| Magenta opaco que queda adentro (huecos entre papas) | 0–6 px | 0 |
| Fidelidad con la imagen aprobada | Exacta: los mismos píxeles | **Redibuja** el personaje: escala ×1,1 frente a su caja y detalles distintos |
| Costo y tiempo por sticker | 0 y < 1 s | +US$0,045 (sin prompt, hasta US$0,3825) y +29 s |

El color plano se hizo con numpy: distancia RGB al color del borde, rampa suave entre 45 y 120,
la región de fondo conectada con el borde de la imagen y la limpieza del tinte magenta en el
borde. La conectividad conserva los cachetes rosados, que no tocan el borde. En el sticker final
de Remotion, las dos salidas de carne no se distinguen; se ven en la hoja de contacto, filas 1 y 2.

### Sticker en Remotion (receta C, `seasonal-c-2`, con un parche de banco)

La plantilla `sticker` v1 dibuja la imagen **o** el texto, nunca los dos. Para el banco se le
agregó un **texto debajo de la imagen**, sin unirlo a la rama:
- el mensaje en `Unbounded`, en hasta 2 líneas y 440 px de ancho;
- su propio troquel blanco y la tinta primaria de la marca `#c5093b`, con contraste 5,8:1 sobre
  blanco;
- la imagen se achica según el alto del texto, para que el movimiento quede dentro del margen de
  16 px.
El parche quedó fuera del repositorio, junto con los resultados. La imagen se construyó con
`NODE_OPTIONS=--max-old-space-size=6144`, porque `remotion bundle` se quedó sin memoria con el
tope de 2 GB que trae Node en Docker Desktop.

| Sticker | Mensaje | Movimiento | Render | Animado (≤ 500 KB) | Fijo (≤ 100 KB) |
|---|---|---|---|---|---|
| Carne, color plano | ¡Gracias por tu pedido! | rebote | 6,2 s | 293 KB, 27 cuadros, q70 | 35 KB |
| Carne, capas | ¡Gracias por tu pedido! | rebote | 6,2 s | 294 KB, 27 cuadros, q70 | 35 KB |
| Pollo | En camino | latido | 6,2 s | 363 KB, 20 cuadros, q70 | 34 KB |
| Papas | Listo para recoger | rebote | 6,1 s | 363 KB, 27 cuadros, q70 | 37 KB |
| Salchipapa (v1) | Bienvenido | latido | 8,3 s | 432 KB, 20 cuadros, q60 | 44 KB |
| Carne | Entregado | latido | 6,2 s | 446 KB, 20 cuadros, q70 | 42 KB |

- Las 6 animaciones pasan `validate_sticker`: 512×512, 2 s y ≤ 500 KB. Los 6 fijos son
  512×512, RGBA con transparencia y ≤ 100 KB; son el cuadro 0 en WebP de calidad 90.
- **Fallas:** `brillo` con texto y `rebote` en la primera versión del parche cruzaron el margen
  de 16 px (`slice_sheet` → `margin`), porque la caja de la imagen no restaba el salto. Con el
  parche corregido, `rebote` pasa. `brillo` con texto quedó sin probar y se cambió por `latido`
  para «Entregado».
- Con un mensaje de 2 líneas y `rebote`, el personaje queda pequeño, de unos 120 px de alto. Con
  mensajes largos conviene `latido`.
- `art_backing` eligió el respaldo oscuro `#231F20` para los 6 personajes, por la envoltura
  blanca y las papas claras. Sobre los fondos claro y oscuro de WhatsApp se ve bien. El texto
  lleva su troquel blanco aparte.

Hoja de contacto (fuera del repositorio, porque tiene fotos de un cliente): entrada, fijo y
animado a la mitad, sobre los fondos claro `#ECE5DD` y oscuro `#0B141A`.

### Conclusiones

1. **Seedream 5.0 pro sirve para esto.** Las 6 imágenes salieron con el producto reconocible,
   sin texto y en unos 29 s cada una. El mejor prompt es `kawaii-v3`.
2. **El color plano es suficiente y no cuesta nada.** `layer_decomposition` deja un borde igual
   de limpio, pero cobra una imagen más y tarda 29 s más. Además redibuja el personaje: el dueño
   aprobaría una imagen y recibiría otra. Queda como respaldo para un personaje sin contorno, como
   el de v2.
3. **Costo por sticker:** US$0,045 por personaje con una sola foto a 1K. Remotion y la
   codificación no cuestan nada. Un personaje sirve para todos los mensajes, animados y fijos: el
   texto lo pone Remotion, no el modelo. Si se regenera, cada intento cuesta US$0,045 más.

### Lo que queda sin medir

- Productos sin contorno claro (bebidas en vaso transparente, ensaladas con hojas sueltas) y
  productos magenta o rosados, que chocan con el fondo; para ellos hay que elegir otro color
  plano.
- La dispersión de una misma foto con distintas semillas, y cuántos intentos aprueba un dueño.
- `brillo` y `giro` con texto; textos libres de 25 caracteres; letras de marca anchas.
- Si el recorte por color en numpy cuenta como «conversión» bajo la regla de no componer con
  Pillow, o si debe hacerse en Remotion (un filtro de color en el navegador). Lo decide el
  fundador.

---

<a id="videos-d-001"></a>

## VIDEOS-D-001 — Banco local gratis: videos cortos de temporada con la plantilla Remotion (receta D) frente a FFmpeg (receta B) (m-25016848) — 2026-11-12

- **Por qué:** el fundador pidió el 2026-11-12 que los videos cortos de temporada también pasen
  por Remotion para verse mejor, como los stickers. Había que saber si un video de 4–5 s a 720 px
  cabe en el contenedor `render` de producción (1536 MB, `RENDER_CONCURRENCY=1`, servidor de
  3,8 GB sin redimensionar) y cuánto tarda. **Sin llamadas pagadas.**
- **Entradas (inventadas, sin datos de clientes):** marca «Panadería La Espiga», paleta
  `#1F4E79 #F2A541 #FFF4E0`, familia `Fraunces`; logo dibujado con Pillow (espiga dorada + palabra
  azul sobre transparente) y una variante clara (palabra blanca); tres fotos sintéticas 1080×1350
  con textura de foto (degradado, desenfoque de fondo, panes, grano). Las cuatro ranuras más
  `b-logo` con el logo claro. Antes = receta B (`main` en `e5c0f2df`), después = receta D (esta
  rama), mismas entradas.
- **Plantilla:** `seasonal_video` v1, Remotion 4.0.540, 24 cps, una pestaña de Chromium
  (`render.concurrency = 1`). Python vuelve a codificar con los ajustes de B.

| Ranura | B (FFmpeg) | D en Mac (M-series, 8 núcleos) | D en contenedor arm64, 2 CPU, 1536 MB | Peso D | Medida |
|---|---|---|---|---|---|
| `b-zoom` | 0,9 s · 63 KB | 8,8 s · pico 972 MB¹ | **11,4 s · pico 393 MB** | 96 KB | 720×900, 4 s |
| `b-pan` | 0,6 s · 73 KB | 6,7 s · 880 MB¹ | **9,0 s · 401 MB** | 128 KB | 720×900, 4 s |
| `b-xfade` (3 fotos) | 0,9 s · 141 KB | 8,8 s · 920 MB¹ | **9,1 s · 429 MB** | 161 KB | 720×900, 5 s |
| `b-logo` (sin foto) | 0,6 s · 35 KB | 6,6 s · 928 MB¹ | **6,6 s · 413 MB** | 70 KB | 720×900 (B: 720×720), 4 s |
| `b-logo` logo claro | 0,6 s · 29 KB | 6,7 s · 928 MB¹ | **8,6 s · 418 MB** | 71 KB | 720×900, 4 s |

  ¹ Mac: RSS sumado del árbol de procesos `node` + Chromium (cuenta páginas compartidas varias
  veces; el proceso `node` solo ya ocupaba 422 MB con el paquete cargado). Contenedor:
  `memory.current` del cgroup muestreado cada ~0,1 s; `memory.peak` de toda la sesión = 430 MB
  (incluye caché de páginas), 0 eventos `oom`/`max`. El primer render en frío de la Mac tardó
  67 s (arranque de Chromium); los siguientes, 6–9 s.
- **Salida:** todas H.264 perfil Main, `has_b_frames=0`, `yuv420p`, sin audio, crf 28 a la
  primera (la más pesada, 161 KB, lejos de 1 MB). Mismos bytes en la Mac y en el contenedor
  (render determinista).
- **Hallazgo y cambio de regla:** con la regla del troquel del sticker sola, el logo mixto (60 %
  dorado, 40 % palabra azul) iba a una tarjeta azul oscura y **la palabra desaparecía**. La
  tarjeta oscura ahora exige que quede legible ≥ 75 % del logo; si no, blanca (`mixed_logo`). El
  logo claro sí va a tarjeta oscura (`light_art`), y ahí D arregla lo que B tenía: B ponía la
  palabra blanca sobre su tarjeta blanca.
- **Cómo se ve:** B es un pase de diapositivas plano (acercamiento lineal, fundido simple, logo
  que aparece sobre un degradado vacío los primeros 2,4 s). D: movimientos con curva suave,
  viñeta, cortina con las franjas de la marca entre fotos, firma con el logo al final de los
  videos de fotos, tarjeta con resorte, anillo y brillo en `b-logo` desde el 0,25 s.
- **Después de la revisión de UX local** (miniatura sin marca en `b-logo`, botón de reproducir
  y franja inferior de WhatsApp): la tarjeta de `b-logo` sin foto ya se ve en el cuadro 0 y va
  arriba del centro, la firma sube al 11 % del borde, el logo llena más su tarjeta y la franja de
  la cortina es más delgada. Vuelto a medir en la Mac: 6,5–9,0 s por video, mismos pesos
  (65–162 KB), crf 28.
- **Para producción:** el CAX21 es más lento que el banco (el sticker tardó 24 s en producción
  contra 5–11 s aquí): se esperan ~20–35 s por video, dentro del presupuesto de 180 s de la receta y
  del arriendo de 10 min del `media-worker`; un lote de 4 videos ≈ 2 min de render en serie. La
  memoria (≈ 0,43 GB) deja ~1,1 GB de margen en el tope de 1536 MB.
- **Aparte (ya pasaba en `main`):** `docker build` de `packages/render` en Docker Desktop con 8 GB
  falla en `npx remotion bundle` por falta de memoria del montón de Node (límite ~2 GB; medido
  igual con las fuentes de `main`). En CI no falla. Para el banco se construyó la imagen con
  `NODE_OPTIONS=--max-old-space-size=4096` solo en ese paso, sin cambiar el `Dockerfile`.
- **Costo:** US$0 (servicio propio). Evidencia local (fuera del repo): los MP4 antes/después, las
  tiras de cuadros y `comparacion-B-vs-D.png` en el `scratchpad/bench-videos/` de la sesión.

<a id="stickers-002"></a>

## STICKERS-003 — Banco local gratis: respaldo oscuro del troquel y fuente de la marca con el logo real de Bianki (m-24993425) — 2026-11-12

- **Por qué:** en producción (2026-11-10 16:19 UTC, `seasonal-c-1`, `e-rebote`, 214 814 bytes) el
  logo de Bianki (palabra «Bianki» blanca, trébol y «shawarma & salad» amarillos, sobre
  transparente) desaparecía en el troquel blanco, y el registro del render mostraba
  `Access to font … blocked by CORS policy` para el archivo de la fuente.
- **Entradas:** el logo real de Bianki (leído en solo lectura de R2; no se guarda en el repo),
  paleta `#c5093b #ffcd00 #00b188 #231f20 #ffffff`, fuente `Unbounded` (archivo de Google Fonts,
  subido al servicio como en producción). Servicio de render local (`node server.mjs`, Remotion
  4.0.540, M-series), las cinco ranuras, antes (`main` en `8b5000da`) y después (esta rama).
- **Antes:** se reprodujo lo de producción — `e-rebote` dio exactamente 214 814 bytes; el texto
  blanco no se veía y el amarillo casi no se leía; 5 errores CORS en el registro (uno por sticker).
- **Decisión de la regla para Bianki:** arte perdido sobre blanco 100 % (blanco 1,0:1, amarillo
  #ffcd00 1,5:1 frente al mínimo 3:1); sobre `#231f20` 0 % (blanco 16,3:1, amarillo 10,9:1) →
  respaldo `#231F20`, motivo `light_art`, en las cuatro ranuras de logo. `e-texto`: tinta
  `#C5093B` (6,0:1 sobre blanco) sobre blanco, sin cambio.
- **Después:** logo completo legible sobre los fondos claro (`#efeae2`) y oscuro (`#0b141a`) de
  WhatsApp, con banda blanca, línea fina y sombra; anillos amarillos, reverso del giro en amarillo
  (el rojo da 2,7:1 sobre el respaldo y se descarta), brillo y destellos visibles. 0 errores CORS.
- **Tamaño (q = 70 en todos, límite 500 KB):** latido 240 → 354 KB, rebote 215 → 377 KB, giro
  249 → 428 KB, brillo 220 → 364 KB, texto 199 → 199 KB. El relleno oscuro pesa más; el más
  pesado queda a 72 KB del límite y la escalera de calidad sigue de respaldo.
- **Fuente:** para Bianki el texto ya salía en Unbounded antes (la plantilla cae a Google Fonts
  por nombre); el arreglo importa a las marcas con un archivo de fuente propio que no está en
  Google Fonts.
- **Costo:** US$0 (servicio propio). Evidencia local (fuera del repo): tiras de cuadros y la
  comparación lado a lado en el `scratchpad/bench-v3/` de la sesión.

## STICKERS-002 — Banco local gratis: stickers con la plantilla Remotion (receta C) frente a Pillow (receta E) (m-24987158) — 2026-11-09

**Por qué.** El fundador decidió el 2026-11-09 pasar los stickers de E a C ([opciones-stickers-videos-cortos.md](../opciones-stickers-videos-cortos.md) §9.1). Había que saber si un sticker dibujado por Remotion, con borde recortado y sombra, cabe en los 500 KB de WhatsApp y cuánto tarda. **Sin llamadas pagadas**: Remotion corre en nuestra máquina con su licencia gratuita.

| Campo | Valor |
|---|---|
| Quién | agente creative-engineer (Claude Code) |
| Herramientas | Servicio de render local (`packages/render`, Remotion 4.0.540, Node 24, `PORT=3291`) en un Mac M1 Pro; Pillow 13.0.0. Comando: `just bench-stickers <carpeta> http://127.0.0.1:3291` |
| Entradas | **Marca de relleno** dibujada por el script (una heladería inventada: insignia redonda «LUNA» y un cono recortado), paleta `#7A1F5C` / `#F6C343`, familia «Baloo 2» de Google Fonts. Ninguna imagen de clientes; nada de R2 ni de la base |
| Plantilla | `sticker` v1, una imagen de 3072×2560 con los 30 cuadros (512×512, 15 cps, 2 s); WebP con calidad 70 y alfa con pérdida a 70 (`ALPHA_QUALITY_C`) |

| Ranura | C: KB / cuadros / calidad / s | E: KB / cuadros / calidad / s |
|---|---|---|
| latido (insignia redonda) | 291 / 20 / 70 / 9,0 | 169 / 13 / 70 / 0,6 |
| rebote (insignia) | 293 / 27 / 70 / 6,7 | 323 / 28 / 70 / 1,3 |
| giro (insignia) | 347 / 28 / 70 / 14,8 | 173 / 17 / 70 / 0,5 |
| brillo (insignia) | 315 / 24 / 70 / 6,7 | 269 / 22 / 70 / 1,0 |
| rebote (cono recortado) | 141 / 27 / 70 / 6,5 | 136 / 28 / 70 / 0,6 |
| latido (logo horizontal «Heladería Luna») | 132 / 20 / 70 / 2,4 | 40 / 13 / 70 / 0,1 |
| giro (logo horizontal) | 111 / 28 / 70 / 4,4 | 40 / 17 / 70 / 0,2 |
| brillo (logo horizontal) | 102 / 24 / 70 / 4,4 | 71 / 25 / 70 / 0,3 |
| texto «¡Feliz Navidad!» | 125 / 12 / 70 / 8,3 | 191 / 18 / 70 / 0,3 |
| texto «¡Gracias por tu pedido!» | 184 / 15 / 70 / 8,4 | 250 / 18 / 70 / 0,5 |
| texto «¡Feliz Día de la Madre para todas!» | 241 / 19 / 70 / 8,5 | 309 / 18 / 70 / 0,5 |

Cifras de la versión final (tras la revisión de UX: ola de palabras de 12 px, anillos de color sólido, filo gris fuera del borde blanco, sin sombra en el suelo del rebote). Una corrida anterior, con la máquina menos cargada, dio 4,4–10,8 s por sticker.

(«cuadros» = los que quedan tras fundir los iguales; el tiempo de C incluye subir el logo, renderizar, descargar y codificar.)

**Resultados.**

- **Todos caben a la primera** (calidad 70, los 30 cuadros), entre 102 y 347 KB, y pasan `validate_sticker` (512×512, transparente, animado).
- **El alfa era la mitad del peso.** Con alfa sin pérdida (la de E), el texto de 15 letras pesó 461 KB y el giro 455 KB, y la escalera bajaba a 15 cuadros. Con `alpha_quality` 70: 301–335 KB, sin diferencia visible sobre los fondos claro y oscuro de WhatsApp. Con 50 apenas se gana más (291–322 KB).
- **El texto que se inclina pesa el doble:** girar el bloque entero cambia todos los píxeles de cada cuadro (445 KB y bajada a 15 cuadros). Quedó solo la ola de palabras, sin giro ni escala del bloque (125–241 KB).
- **Tiempo:** 2,4–14,8 s por sticker con el servicio caliente (Mac cargado por otras sesiones); el primero tras arrancar, 41,6 s (Chromium y la fuente de Google en frío). E tarda 0,3–1,2 s.
- **Memoria:** pico de **~1,05 GB** sumando Node y Chromium durante la tanda (muestreo de `ps` cada 0,3 s, macOS). Cabe en el `mem_limit` de 1536m del servicio `render`; **no medido en el contenedor ARM de producción**.
- **Aspecto:** C se ve como un sticker de verdad (borde blanco grueso que sigue la forma, sombra, letras de la marca con escalón en 3D, anillos y destellos con los colores de la marca). Comparación de cuadros: `comparacion-c-vs-e.png` en la carpeta del banco (fuera del repositorio).

**Logo horizontal:** se ve bien (borde y brillo siguen la forma), pero queda bajito (≈ 370×110 px de 512) y un destello cae sobre las letras; se puede ajustar la posición de los destellos según la forma del logo.

**Pendiente:** la prueba en teléfono real (Android e iPhone) y un logo real de Bianki o Polette; las dos piden al fundador.

---

<a id="stickers-001"></a>

## STICKERS-001 — Banco local gratis: videos cortos mudos (receta B) y stickers animados (receta E) con FFmpeg y Pillow (m-24955647) — 2026-11-08

**Por qué.** El fundador eligió B + E el 2026-11-08 ([opciones-stickers-videos-cortos.md](../opciones-stickers-videos-cortos.md) §9; el documento vive en la rama `docs/m-24955647-opciones-stickers`, todavía sin unir a `main`) y autorizó el banco local gratis (§4, paso 1). Había que saber, antes de escribir el `media-worker`, si un sticker de 512×512 con 2–3 s de movimiento cabe en los 500 KB de WhatsApp, cuánto pesa un MP4 mudo de 3–5 s, cuánto CPU cuestan y si el FFmpeg de la imagen trae `libwebp_anim`. **Sin llamadas pagadas de ningún tipo**; la prueba de Seedance y la de teléfono real siguen sin autorizar.

| Campo | Valor |
|---|---|
| Quién | agente data-scientist-fde (Claude Code), por encargo del coordinador |
| Herramientas | FFmpeg 8.0 de Homebrew (con `libwebp_anim`, `libwebp`, `zoompan`, `xfade`) en un MacBook M1 Pro (8 núcleos, macOS 26.3); y FFmpeg **5.1.9 de Debian bookworm** (libwebp 1.2.4) en un contenedor `python:3.12-slim-bookworm` arm64 con la misma línea de `apt` que la imagen `app`, limitado a `--cpus=2 --memory=768m` como el `media-worker`. Pillow 13.0.0 (la del `uv.lock`) |
| Imagen de producción | `docker pull ghcr.io/attitudefactory/qualify-app:3b6dffc8` → `unauthorized` (sin credenciales de GHCR en esta máquina). **No verificada**; la imagen equivalente sí trae `libwebp_anim` (ver resultados). La línea que instala FFmpeg: `deploy/Dockerfile`, capa m-24957792 (`apt-get install -y --no-install-recommends ffmpeg`, sobre `python:3.12-slim-bookworm`) |
| Entradas | **No se usaron imágenes reales de clientes** (nada de R2 ni de producción). 3 fotos de relleno de 1600×1200 (JPEG q90, ~570 KB cada una, manchas de color con grano fuerte: probablemente más difíciles de comprimir que una foto real); un logo de insignia de 1024×1024 con transparencia dibujado para el banco; y el logo ficticio `marca-ovo.png` de los fixtures de `packages/api/evals/plantillas_ai/` (palabra, 638×277, RGBA) |
| Carga de la máquina | Otras sesiones corrían FFmpeg a la vez (carga media de 20 a 51). Los tiempos de reloj tienen ruido; el **tiempo de CPU** es la cifra que vale |
| Scripts | En el directorio temporal de la sesión, fuera del repositorio; los comandos exactos están en la ficha [stickers-videos-ffmpeg.md](stickers-videos-ffmpeg.md) |

### Receta B — MP4 mudo desde fotos

4 variantes (acercamiento con `zoompan`, paneo, fundido de 3 fotos con `xfade`, foto con logo que aparece al final) × 720×1280 y 512×512 × 3 y 5 s × CRF 28 y 32 × `veryfast` y `medium` = 64 videos. Todos: H.264 perfil **Main**, `-bf 0` (sin cuadros B, como pide WhatsApp), `yuv420p` en rango limitado, sin audio, `faststart`, 24 cps, duración exacta (ffprobe).

| Variante | 720×1280 · 3 s · CRF 28 | 720×1280 · 5 s · CRF 28 | 720×1280 · 5 s · CRF 32 | 512×512 · 5 s · CRF 28 | 512×512 · 5 s · CRF 32 | Contenedor 2 CPU, 5 s CRF 28: 720p / 512 (reloj · CPU) |
|---|---|---|---|---|---|---|
| Acercamiento | 277 KB | 422 KB | 271 KB | 224 KB | 115 KB | 2,0 s · 2,9 s / 0,6 s · 0,8 s |
| Paneo | 222 KB | 263 KB | 188 KB | 77 KB | 52 KB | 3,5 s · 4,3 s / 2,9 s · 3,8 s |
| Fundido de 3 fotos | 612 KB | 614 KB | 393 KB | 267 KB | 155 KB | 3,0 s · 4,6 s / 2,0 s · 3,1 s |
| Logo al final | 112 KB | 114 KB | 79 KB | 66 KB | 43 KB | 3,6 s · 6,8 s / 5,4 s · 8,9 s |

(`veryfast`; tamaños de los videos hechos en la Mac. En la Mac cada video costó entre 0,3 y 2,9 s de CPU con `veryfast`.)

- **Pesan menos de lo estimado** en §4 de las opciones (200–600 KB): de 43 a 614 KB, todos muy lejos de los 16 MB.
- **`-preset medium` no conviene:** a igual CRF salió más pesado en paneo, fundido y logo (p. ej. fundido 720p 5 s: 802 frente a 614 KB) y gastó casi el doble de CPU.
- **Memoria:** en el contenedor, como mucho **183 MB** (fundido y logo en 720p); cabe holgado en los 768m del `media-worker`.
- **El logo final es el más lento** porque escala el PNG de 1024 px en cada cuadro; escalarlo una vez antes lo arregla.
- **Hallazgo de paso:** ningún código que hoy produce MP4 (normalización de Galería `qualify_creative/video/normalize.py`, uniones y cortes) fija `-profile:v` ni `-bf 0`, así que libx264 sale en perfil High **con cuadros B**, y el envío de piezas de video por WhatsApp (m-24945889) manda esos archivos. La página de Meta citada en `opciones-conectar-sistema-de-pedidos.md` §4 pide Main/Baseline sin cuadros B. **No verificado** si Meta los rechaza o solo los recodifica; se mira en la prueba de teléfono.

### Receta E — sticker WebP animado de 512×512

5 animaciones dibujadas con Pillow (latido, rebote, giro ±12°, brillo que cruza, logo con «¡Gracias por tu pedido!») × 2 logos × 24, 30 y 36 cuadros a 12 cps (2, 2,5 y 3 s) × calidad 50/60/70/80 × 2 codificadores (FFmpeg `libwebp_anim` con `-compression_level 4`, Pillow con `method=4`) = 240 stickers. Todos 512×512, con alfa, `loop=0`, duración correcta (los cuadros repetidos del latido se funden en uno con más duración: 36 cuadros → 17, 2.999 ms).

Peso en KB, FFmpeg / Pillow:

| Animación | Logo | 24 cuadros q70 | 30 q70 | 36 q70 | 36 q80 |
|---|---|---|---|---|---|
| latido | insignia | 158 / 166 | 182 / 192 | 205 / 216 | 237 / 248 |
| latido | palabra | 134 / 135 | 156 / 158 | 175 / 177 | 188 / 191 |
| rebote | insignia | 257 / 274 | 300 / 320 | 385 / 411 | 450 / 473 |
| rebote | palabra | 216 / 219 | 252 / 256 | 325 / 330 | 349 / 356 |
| giro | insignia | 280 / 308 | 326 / 359 | 422 / 464 | 490 / **534** |
| giro | palabra | 229 / 251 | 266 / 292 | 343 / 377 | 370 / 406 |
| brillo | insignia | 106 / 131 | 125 / 160 | 145 / 191 | 169 / 222 |
| brillo | palabra | 70 / 90 | 82 / 110 | 95 / 133 | 102 / 143 |
| texto | insignia | 192 / 220 | 221 / 258 | 249 / 280 | 284 / 319 |
| texto | palabra | 165 / 189 | 192 / 222 | 216 / 242 | 238 / 267 |

Peor caso por ajuste (FFmpeg): q70 → 280 KB (24 cuadros), 326 KB (30), 422 KB (36); q80 con 36 cuadros → 490 KB. **Solo un sticker de los 240 pasó de 500 KB** (Pillow, giro, 36 cuadros, q80).

| Tiempo y memoria | Valor |
|---|---|
| Dibujar los cuadros con Pillow | 0,04–0,44 s de CPU por sticker |
| Codificar, FFmpeg nivel 4 (Mac) | 0,28–0,87 s de CPU; ≤ 68 MB |
| Codificar, Pillow `method=4` (Mac) | 0,21–0,89 s de CPU |
| Codificar, FFmpeg nivel 4 (contenedor 2 CPU, 36 cuadros q70) | latido 0,6 s · texto 3,1 s · giro 2,4 s de CPU; ≤ 78 MB |
| Codificar, **FFmpeg nivel 6** (contenedor, mismos) | latido **14,7 s** · texto **25,3 s** · giro **55,0 s** de CPU, para un 3–13 % menos de peso |

### Conclusiones

1. **La receta E cabe en WhatsApp con margen:** 2–3 s a 12 cps con calidad 70 dan 70–422 KB. Ajuste recomendado: FFmpeg `libwebp_anim`, `-quality 70 -compression_level 4`, ≤ 36 cuadros, y volver a codificar con calidad 60 o 30 cuadros si pasa de 450 KB. Pillow sirve igual (1–40 % más pesado) si se prefiere no pasar por archivos de cuadros.
2. **Nunca nivel 6 / `method=6`:** 8–23 veces más CPU por un ahorro chico; en el `media-worker` sería medio minuto por sticker.
3. **La receta B es barata:** 0,6–5,4 s de reloj y ≤ 183 MB con 2 CPU por video de 5 s, 43–614 KB. Ajuste: `veryfast`, CRF 28, `-profile:v main -bf 0`.
4. **`libwebp_anim` está en el FFmpeg de Debian bookworm arm64** que instala la imagen `app` (comprobado en una imagen igual, no en la de producción).
5. **Riesgo para la prueba de teléfono:** FFmpeg marca el fondo de la animación como blanco opaco (`0xFFFFFFFF`); Pillow, transparente. Los cuadros tienen el mismo alfa en los dos. Si un teléfono muestra un cuadrado blanco, se pasa a Pillow.
6. **Nada contradice la decisión del fundador.** Costo de proveedor US$0 por pieza; el costo es CPU del VPS ya pagado.

### Lo que queda sin medir

| Qué | Cómo | Quién autoriza |
|---|---|---|
| CPU en el ARM de producción (Ampere del VPS), no en un M1 | Correr los comandos de la ficha con `docker exec` en el `media-worker` | Fundador (toca el servidor) |
| `ffmpeg -encoders` de la imagen `app` misma | `docker run --rm --entrypoint ffmpeg ghcr.io/attitudefactory/qualify-app:<sha> -hide_banner -encoders \| grep -i webp` con credenciales de GHCR | Cualquiera con acceso a GHCR |
| Peso con fotos y logos reales de Bianki y Polette | Mismo banco con las fotos aprobadas | Fundador (datos del cliente) |
| Teléfono real: ¿se anima solo el sticker en Android y iPhone?, ¿transparente o cuadrado blanco?, ¿miniatura del video?, ¿llega un MP4 en perfil High con cuadros B? | §4 paso 3 de las opciones | Fundador |
| Seedance (D, «Crear con IA») | §4 paso 2 (≈ US$2,5) | Fundador |

---

<a id="partes-001"></a>

## PARTES-001 — «Proponerme las partes» sin reel: 20 temas reales de Nibbles con Sonnet 5 (VE-14, m-24921071) — 2026-11-06

**Por qué.** VE-14 pide medir el prompt antes de activarlo: Claude propone de 3 a 6 partes de un video desde la frase del dueño, sin reel. No hay frases reales de Bianki, Polette ni la agencia en el repositorio ni en la base de desarrollo, así que Deivid pidió medirlo con el negocio de prueba Nibbles.

| Campo | Valor |
|---|---|
| Quién | agente creative-engineer (Claude Code), por encargo de Deivid (vía el coordinador); gasto aprobado ≈ USD 1, tope duro USD 1,50 |
| Modelo | `claude-sonnet-5`, esfuerzo `medium`, herramienta estricta `proponer_partes_video`, `max_tokens` 4.000, un turno de corrección como máximo |
| Versiones | prompt `proponer-partes-v1` · tabla de precios `v7` · tope por propuesta USD 0,12 (`PROPOSE_BUDGET_USD`) |
| Camino | `parts_ai.propose_parts` de producción, con su guarda de precio, desde `just eval-partes` (`packages/api/evals/proponer_partes/`); llamadas de una en una, el arnés corta al llegar al tope |
| Material | 20 temas reales de Nibbles (`content_briefs.topic` de la base de desarrollo, tenant `9cd9637c…`), copiados tal cual, con sus errores de escritura; marca leída con el lector de la app (`_DbBrandFacts`: paleta de 9 colores, tipografía Baloo 2, rubro, ubicación, público) y producto del catálogo («super smash» o «smash doble», 2 fotos; ninguno para el tema de papas). Duración pedida: 20 s. Sin datos personales. `cases.json` no se sube al repositorio |
| Puntajes | automáticos (`qualify_api.evals.parts_proposal`): 3–6 partes, segundos totales y desvío, sin precios, sin texto en pantalla (lista de palabras), partes distintas (Jaccard < 0,6), cierre que invita (aproximación por palabras clave), costo, latencia, fallos. Además se leyeron las 20 propuestas de la segunda corrida |

### Resultados

Se hicieron dos corridas iguales: la primera no guardaba la salida ni el id de cada traza, y la versión v4 de Langfuse en modo solo eventos no las devuelve por la API. Por eso se repitió con el arnés corregido.

| Métrica | Corrida 1 | Corrida 2 |
|---|---|---|
| Respuestas sin fallo | 20/20 | 20/20 |
| Turnos de corrección | sin dato | 0 (534–630 tokens de entrada y 399–858 de salida por propuesta: un solo turno) |
| Entre 3 y 6 partes | 20/20 (4 o 5) | 20/20 (4 o 5) |
| Segundos totales (media; pedido 20) | 23,2 (desvío medio 16 %) | 23,1 (desvío medio 16 %, máx. 30) |
| Sin precios ni cifras | 20/20 | 20/20 (el tema con «papas a 10$» no lo repitió) |
| Sin texto en pantalla (lista de palabras) | 17/20 | 19/20 (el único aviso, «luces de letrero desenfocadas», es fondo, no texto) |
| Partes distintas entre sí | 20/20 | 20/20 |
| Cierre que invita (aproximación) | 10/20 | 9/20 |
| Propuestas usables (todo lo anterior salvo el cierre) | 17/20 | 19/20 |
| Costo por propuesta (media / máx.) | USD 0,0069 / 0,0104 | USD 0,0068 / 0,0100 |
| Latencia (media / p95) | 8,6 s / 18,4 s | 8,3 s / 18,3 s |
| Gasto | USD 0,1387 | USD 0,1354 |

**Gasto total: USD 0,2741** (dos corridas de 20). Estimación para un cliente que pide 10 propuestas al mes: ≈ USD 0,07.

**Lo que se ve al leer las 20 propuestas (corrida 2):**

1. **Respeta lo que pide el dueño:** guantes negros en todas las tomas, astronautas y luna, el personaje hamburguesa, la bolsa en la sala, la mordida al final, los ingredientes que caen. No hay edades ni géneros, nadie habla a cámara.
2. **Inventa ingredientes:** en 5 de 20 propone «lechuga, tomate», «tocino» o «vegetales frescos», aunque el catálogo solo dice «smash burger doble». Rompe la regla «no inventes atributos». Hay que corregirlo **antes de activar**: si el video muestra un ingrediente que la hamburguesa no lleva, contradice al producto real.
3. **El cierre casi nunca invita a actuar:** 11 de 20 terminan en una toma del producto girando o acercándose, sin la invitación que pide la regla del arco. Es aceptable si el texto y el llamado a la acción los pone el copy, pero el prompt promete otra cosa.
4. **Comienzo repetido entre temas:** 9 de 20 abren con «plancha caliente, unas manos prensan la carne». Dentro de cada video las partes son distintas, pero entre videos el gancho se repite.
5. **Algo más largas de lo pedido:** media 23 s para 20 s (máx. 30 s). Más segundos = más cupo de video del dueño al aprobar.

**Decisión pendiente (Deivid):** ajustar el prompt (`proponer-partes-v2`) para (a) no agregar ingredientes ni acompañantes que no estén en la descripción o en la frase del dueño, (b) que la última parte muestre la acción de pedir o recibir, y (c) ceñirse a la duración pedida ±2 s; luego volver a medir con el mismo `cases.json`. El prompt v1 **no se cambió** en esta prueba.

**Langfuse (local).** Corrida 1: [dataset run](http://localhost:3100/project/qualify/datasets/cmw58w9790005ml3v36t1ltg3/runs/ff53b2e263e5c650) · Corrida 2: [dataset run](http://localhost:3100/project/qualify/datasets/cmw58w9790005ml3v36t1ltg3/runs/6fd6080255eb3fec). Trazas de la corrida 2: [nibbles-10, inventa lechuga y tomate](http://localhost:3100/project/qualify/traces/8a16c7fd812c8808946b6eba8959b7b1) · [nibbles-18, guantes negros en las 4 partes](http://localhost:3100/project/qualify/traces/17dfbe78b3632af38e35eb210fd572c0) · [nibbles-13, papas con queso, sin producto del catálogo](http://localhost:3100/project/qualify/traces/ba386f0ebd7c97442b2282905768feda). Resultados con las salidas: `packages/api/evals/proponer_partes/results/20261106-133150.json` (local, sin subir).

### v2 (`proponer-partes-v2`), mismo día, mismos 20 casos

Cambios aprobados por Deivid: (a) no agregar componentes que no estén en el nombre, la descripción o la frase del dueño; (b) la última parte muestra a alguien eligiendo, pidiendo o recibiendo el producto, o invita a hacerlo; (c) no empezar por costumbre con la elaboración; (d) la suma nunca supera la duración pedida y queda a ≤ 3 s por debajo. Además, **el código lo garantiza**: `fit_to_target` quita un segundo a la parte más larga hasta caber (mínimo 4 s por parte) y, si ni así cabe, el turno de corrección pide menos partes. Deivid la vio en vivo en Langfuse.

Los componentes agregados y los cierres se contaron leyendo las 40 propuestas (v1 corrida 2 contra v2), comparando con el catálogo («super smash: smash burger doble», «smash doble») y con la frase del dueño.

| Métrica | v1 (corrida 2) | v2 |
|---|---|---|
| Respuestas sin fallo / turnos de corrección | 20/20 / 0 | 20/20 / 0 |
| Partes | 4–5 | 4–5 |
| Segundos totales (pedido 20) | media 23,1, máx. 30; 15/20 por encima | **media 19,95; 20/20 entre 19 y 20** |
| Sin precios | 20/20 | 20/20 |
| Sin texto en pantalla (lista de palabras) | 19/20 | 19/20 (aviso: «bolsa con el logo hacia abajo»). Al leer: v2 muestra pantallas con texto en 2 casos (una conversación de WhatsApp, una notificación de promoción) |
| Partes distintas | 20/20 | 20/20 |
| Cierre: alguien elige, pide o recibe, o se invita a hacerlo | 1/20 | **7/20** |
| Cierre: alguien lo come | 4/20 | 8/20 |
| Cierre: solo el producto (gira, se acerca, se levanta) | 15/20 | 5/20 |
| Agrega componentes que no pidió nadie (vegetales, lechuga, tomate, tocino, cebolla, salsa) | 5/20 | **9/20** (peor) |
| Agrega queso (el catálogo no lo dice) | 18/20 | 18/20 |
| Empieza con la plancha o la carne prensándose | 9/20 | **11/20** (peor; 13/20 contando dos más que empiezan en la plancha) |
| Costo por propuesta (media / máx.) | USD 0,0068 / 0,0100 | USD 0,0070 / 0,0119 |
| Latencia (media / p95) | 8,3 s / 18,3 s | 8,1 s / 15,3 s |
| Gasto | USD 0,1354 | USD 0,1406 |

**Gasto total de PARTES-001: USD 0,4147** (tres corridas de 20).

**Conclusiones.**

1. **(d) resuelto** por el código, no por el prompt: ninguna propuesta pasa de lo pedido.
2. **(b) mejora** (de 1 a 7 cierres que piden o reciben, y de 15 a 5 que solo muestran el producto), pero todavía 8 terminan en alguien comiendo.
3. **(a) no se resolvió; empeoró.** Claude no ve las fotos (solo texto) y el catálogo dice apenas «smash burger doble», así que completa con el aspecto típico del producto. Una regla en el prompt no alcanza. Opciones para decidir: mandar a Claude las fotos del producto (imagen, más costo por llamada), pedir descripciones de catálogo más completas o decirle que describa el producto solo por fuera (forma, empaque, cómo se sostiene).
4. **(c) no se resolvió.** El modelo vuelve al mismo gancho; haría falta variar en código (por ejemplo, sugerirle uno de varios tipos de comienzo) o pasarle los comienzos que ya propuso para el negocio.
5. **Dos detalles de redacción:** «also flota» (una palabra en inglés, nibbles-08) y «Unas manos personas» (nibbles-06): `neutral_people` cambió un adjetivo («jóvenes») por «personas». Hay que corregir `neutral_people` para que no toque los adjetivos.

**Decisión de Deivid (2026-11-06):** no habrá v3 por ahora; se queda `proponer-partes-v2` y los componentes inventados se resuelven con descripciones de catálogo más completas, escritas por el dueño. En código, sin cambiar el prompt: `neutral_people` ya no deja frases rotas («Unas manos jóvenes» → «Unas manos»), y una palabra funcional en inglés («also», «the», «with»…) manda la propuesta al único turno de corrección.

> **Superado por la adenda v3 (2026-11-06):** el fundador aprobó `proponer-partes-v3` y luego `proponer-partes-v3.1` (m-24973463) para quitar las palabras de cine y ajustar cierre, largo y sonido; ver las adendas más abajo. Lo demás de esta decisión sigue igual.

**Langfuse v2:** [dataset run](http://localhost:3100/project/qualify/datasets/cmw58w9790005ml3v36t1ltg3/runs/0d3ed39834fca7f1) · [nibbles-04, recibe el plato al final](http://localhost:3100/project/qualify/traces/3500af71273c527465f23f764bf2f837) · [nibbles-11, agrega tocino, cebolla y vegetales](http://localhost:3100/project/qualify/traces/c8440b6b8de94771bbd0fbc74c5fadb3) · [nibbles-12, cierra abriendo WhatsApp](http://localhost:3100/project/qualify/traces/3d4c7701eabc819181b76d123d475455). Resultados: `results/20261106-161047.json` (local, sin subir).

### Adenda v3 (`proponer-partes-v3`), 2026-11-06 — palabras de todos los días (m-24973463)

**Por qué.** Las descripciones de v2 hablan como un director de cine («toma cenital», «primer plano», «cámara fija», «fondo desenfocado»). El dueño de un negocio pequeño no usa esas palabras. El fundador aprobó el cambio y un gasto de medición de ≈ USD 0,40.

**Cambios.**

1. **Prompt v3:** pide contar lo que se ve «con palabras de todos los días» («de cerca», «desde arriba», «de lado», «se ve todo el lugar», «la imagen se acerca despacio», «el fondo se ve borroso») y prohíbe el vocabulario técnico de cine, video y fotografía. Regla del fundador: instrucciones **generales**, sin rubro ni ejemplos atados a un tipo de negocio. Se quitaron del prompt las palabras de cine que v2 usaba en sus propias reglas («toma», «encuadre», «movimiento de cámara»). Las demás reglas de v2 no cambian.
2. **Revisión en código:** `parts_ai.film_words` busca una lista de términos de cine (sin distinguir mayúsculas ni tildes, palabras completas): «primer plano», «plano medio/general/cercano…», «toma» solo como sustantivo: con un calificativo («toma cenital», «toma de detalle») o tras un determinante («una toma»); el verbo pasa («unas manos la toman», «toma desde la vitrina», «Toma esa taza»), y un «Toma…» suelto al empezar la frase no se marca, «cenital», «contrapicado», «encuadre», «paneo», «travelling», «zoom», «enfoca/enfocado», «desenfocado», «profundidad de campo», «cámara fija»… «Macro» y «enfoque» cuentan solo en frases de cámara («toma macro», «cambio de enfoque», «la cámara con enfoque en»), porque solos también son «grande» y «manera de ver»; «en segundo plano» y «en cámara lenta» son español de todos los días y no están en la lista. Una palabra que escribió el propio dueño se respeta. Si aparece alguna, la propuesta vuelve en el **mismo turno de corrección** que ya se usaba para palabras en inglés, dentro del tope de USD 0,12 por propuesta.
3. **Procedencia:** `PartsProvenance.turns` guarda cuántos turnos pagados costó la propuesta (2 = hubo corrección).

Material, modelo, tabla de precios (`v7`), herramienta y arnés: los mismos de v2 (`just eval-partes`, mismos 20 casos de Nibbles, 20 s pedidos). Las palabras de cine de las dos columnas se contaron con la misma lista sobre las salidas guardadas. Las filas marcadas «conteo por palabras» se contaron con el mismo script para las dos versiones, así que no coinciden con el conteo a mano de la tabla v2.

| Métrica | v2 | v3 |
|---|---|---|
| Propuestas con palabras de cine (salida final) | **20/20** (65 de 91 partes, 85 apariciones con la lista final: «primer plano» 17, «cámara fija» 13, «desenfocado» 12, «toma cenital» 7…) | **1/20** (1 de 86 partes: «desenfocándose», que la lista no tenía durante la corrida; se agregó después) |
| Turnos de corrección | 0/20 | 4/20 (la segunda respuesta salió limpia; el motivo de la primera no se guarda, pero con el mismo modelo v2 nunca necesitó corrección, así que lo más probable es la lista de cine) |
| Palabras en inglés | 1 parte («also») | 0 |
| Respuestas sin fallo / usables | 20/20 / 19/20 | 20/20 / **20/20** |
| Partes | 4–5 | 4–5 |
| Segundos totales (pedido 20) | media 19,95 | media 20,0; 20/20 en 20 |
| Sin precios / sin texto en pantalla (lista) | 20/20 / 19/20 | 20/20 / 20/20 |
| Partes distintas | 20/20 | 20/20 |
| Cierre que invita (aproximación automática) | 11/20 | **6/20** (peor) |
| Cierre leído a mano | 7 piden o reciben · 8 comen · 5 solo el producto | 4 piden o reciben · 14 comen o están por morder · 0 solo el producto |
| Agrega componentes que no están en el catálogo ni en la frase (conteo por palabras, sin contar el queso) | 10/20 | 6/20 |
| Empieza con la plancha o la carne prensándose (conteo por palabras) | 14/20 | 9/20 |
| Costo por propuesta (media / máx.) | USD 0,0070 / 0,0119 | USD 0,0087 / 0,0191 (los 4 turnos de corrección cuestan ≈ USD 0,015–0,019 cada uno) |
| Latencia (media / p95) | 8,1 s / 15,3 s | 9,1 s / 18,1 s |
| Gasto | USD 0,1406 | **USD 0,1742** |

**Gasto total de PARTES-001 con la adenda: USD 0,5889** (cuatro corridas de 20). Para un cliente con 10 propuestas al mes: ≈ USD 0,09.

**Ejemplos de v3:** «Desde arriba se ve cómo se van armando las capas: la carne doble recién sellada, el queso derritiéndose encima despacio y cayendo por los bordes, todo en la tabla de madera» (nibbles-17) · «Un lugar armado como si fuera la luna, con piedras grises y polvo, se ve todo el espacio. Una persona vestida de astronauta camina despacio y se detiene…» (nibbles-15).

**Conclusiones.**

1. **Objetivo cumplido:** de 85 palabras de cine a 1, y esa 1 es una forma verbal que la lista ahora reconoce. El prompt solo dejó limpias 16 de 20 al primer intento; las otras 4 salieron limpias tras el turno de corrección (probablemente por palabras de cine; el motivo no queda guardado).
2. **El costo sube un 24 %** (USD 0,0070 → 0,0087 por propuesta) por esas correcciones. Sigue lejos del tope de USD 0,12.
3. **El cierre empeora:** más propuestas terminan con alguien comiendo (14/20) y menos con alguien que pide o recibe (4/20 contra 7/20). Ya no hay cierres con el producto solo. No es efecto buscado de v3; queda como tema aparte del arco.
4. **Sin verificar:** si Seedance anima igual de bien con «desde arriba» y «de cerca» que con «toma cenital» y «primer plano». Esta prueba solo mide el texto, no crea ningún video.

**Langfuse v3:** [dataset run](http://localhost:3100/project/qualify/datasets/cmw58w9790005ml3v36t1ltg3/runs/652e443b9f105226). Resultados: `results/20261106-173109.json` (local, sin subir).

### Adenda v3.1 (`proponer-partes-v3.1`), 2026-11-07 — cierre, largo y sonido (m-24973463)

**Por qué.** La revisión de UX de las salidas de v3 encontró tres problemas. (1) 14 de 20 terminan con alguien comiendo, aunque la regla pide mostrar a alguien que pide o recibe. (2) Las descripciones son largas para leer en un teléfono (mediana 193 caracteres). (3) Algunas describen sonidos («se escucha el chisporroteo»), pero las partes se crean sin audio. El fundador aprobó un ajuste más y una corrida de ≈ USD 0,17. v3 no llegó a producción, así que v3.1 la reemplaza y v3 queda solo como medición.

**Cambios (instrucciones generales, sin rubro):**

1. **Cierre:** la última parte muestra cómo el cliente consigue el producto: lo pide, lo recibe o se lo lleva. Usarlo, probarlo o disfrutarlo no es el cierre.
2. **Largo:** cada descripción es una sola frase de 25 palabras como máximo. El código cuenta las palabras (`DESCRIPTION_WORDS_MAX`), y si una parte se pasa, la propuesta vuelve en el mismo turno de corrección de las palabras de cine y en inglés, dentro del tope de USD 0,12.
3. **Sonido:** nunca se describe lo que se escucha (las partes no tienen audio). Solo lo pide el prompt; en código solo se mide.
4. **Lista de cine:** «corta», «larga», «media», «entera» y «amplia» (y sus plurales) cuentan solo después de un determinante y «toma(s)» («una toma media»); tras un «toma» suelto son el verbo («toma media porción»).

Las tres columnas se puntuaron con el mismo arnés y las mismas listas finales sobre las salidas guardadas. «Cierre: consigue» y «Cierre: usa o come» son aproximaciones por palabras clave sobre la última parte; la fila «leído a mano» es una lectura de las 20.

| Métrica | v2 | v3 (primera corrida) | v3.1 |
|---|---|---|---|
| Respuestas sin fallo / usables | 20/20 / 19/20 | 20/20 / 20/20 | 20/20 / 20/20 |
| Propuestas sin palabras de cine (apariciones) | 0/20 (85) | 19/20 (1) | **20/20 (0)** |
| Turnos de corrección | 0/20 | 4/20 | 3/20 |
| Cierre: consigue el producto (aproximación) | 7/20 | 2/20 | **14/20** |
| Cierre: usa o come (aproximación) | 8/20 | 15/20 | **2/20** |
| Cierre leído a mano | 7 piden o reciben · 8 comen · 5 solo el producto | 4 · 14 · 0 | **15 piden, reciben o se lo llevan** · 2 comen · 2 solo el producto · 1 sirve la bandeja en la mesa |
| Propuestas con todas las descripciones ≤ 25 palabras | 0/20 | 0/20 | **20/20** |
| Palabras por descripción (máx.) / caracteres (mediana / máx.) | 54 / 190 / 320 | 50 / 193 / 277 | **25 / 110 / 148** |
| Propuestas sin sonidos | 11/20 | 14/20 | 16/20 (las 4 que quedan dicen «chisporroteo» o «chisporrotea») |
| Segundos totales (pedido 20) | media 19,95 | 20,0 | 19,75 (mín. 18) |
| Costo por propuesta (media / máx.) | USD 0,0070 / 0,0119 | USD 0,0087 / 0,0191 | **USD 0,0069 / 0,0157** |
| Latencia (media / p95) | 8,1 s / 15,3 s | 9,1 s / 18,1 s | 7,7 s / 15,5 s |
| Gasto de la corrida | USD 0,1406 | USD 0,1742 | **USD 0,1371** |

**Gasto total de PARTES-001: USD 0,7260** (cinco corridas de 20). Para un cliente con 10 propuestas al mes: ≈ USD 0,07.

**Ejemplos de v3.1:**

- «De cerca, unas manos abren la bolsa despacio y empiezan a sacar la hamburguesa envuelta» (nibbles-20)
- «Desde arriba se ve la plancha completa con la carne dorándose junto al pan tostándose al lado» (nibbles-18)
- Cierre: «Una persona recibe la bolsa con la super smash y las papas en la ventanilla del local, se ve todo el lugar desde afuera» (nibbles-06)

**Conclusiones.**

1. **Se cumplen los tres pedidos de UX:** el cierre pasa de 4 a 15 de 20 que piden o reciben (la mejor de todas las versiones), las descripciones se acortan a la mitad y ninguna pasa de 25 palabras, y no queda ninguna palabra de cine.
2. **El sonido no desaparece del todo:** 4 de 20 dicen «chisporroteo» o «chisporrotea». Es un sonido, pero también algo que se ve (la grasa que salta). Si molesta, el próximo paso barato es mandarlo al turno de corrección como las palabras de cine.
3. **El costo vuelve al de v2** (USD 0,0069 por propuesta): las respuestas son más cortas y solo 3 necesitaron corrección.
4. **Sigue sin verificar** si Seedance crea igual de bien con descripciones de 25 palabras que con las largas. Esta prueba solo mide el texto.

**Langfuse v3.1:** [dataset run](http://localhost:3100/project/qualify/datasets/cmw58w9790005ml3v36t1ltg3/runs/c922b02d5fa309ae). Resultados: `results/20261107-103808.json` (local, sin subir).

**Revisión en código de los sonidos (m-24975762, 2026-11-07).** Se tomó el paso barato de la conclusión 2: `parts_ai.sound_words` busca sonidos en cada descripción (palabras enteras, sin importar tildes ni mayúsculas; las palabras que el dueño escribió no cuentan) y, si encuentra alguno, la propuesta vuelve en el **mismo único** turno de corrección que las palabras de cine, el largo y el inglés, dentro del tope de USD 0,12. El texto del prompt no cambió: sigue siendo `proponer-partes-v3.1`. La lista es general, sin rubro: «se escucha(n)» y «se oye(n)» en cualquier tiempo («se escuchó», «se oía», «se oyó»), «oímos», «sonido(s)», «suena(n)/sonando» (salvo «suena bien/mal/raro/a/como»), «ruido(s) de…», «hace(n) ruido», «música de fondo/suave/alta/fuerte/a todo volumen», «al ritmo de la música», «melodía», «canción», «voz en off», «voces», «gritos», «grita(n)», «chirrido», «chisporroteo/chisporrotea», «crepita», «crujido/cruje», «zumbido», «silbido/silba», «aplausos», «chasquido», «tintineo», «pitido», «estruendo», «murmullo», «susurro». **No cuentan**, porque se ven o dicen otra cosa: «escucha» sola («la asesora escucha a la clienta»), «oye» sin «se», «suena bien», «ruido» solo y «hace ruido en redes/internet», «voz» y «grito» solos («le habla en voz baja», «la voz de la marca», «el último grito de la moda»), «música» sola y «musical» («un cartel de música en vivo»), «crujiente(s)» (una textura), «sonrisa/sonríe», «sueña» (la «ñ» se respeta, también si viene descompuesta), «zumba» (la clase de baile), «aplauden», «canta». Una frase de varias palabras («música de fondo», «voz en off») solo se permite si el dueño escribió la frase entera; si escribió solo una de sus palabras, igual se marca. El eval usa ahora el mismo detector para `sin_sonidos` y, como en producción, no cuenta las palabras del propio dueño (también en `sin_palabras_de_cine`). **Nueva puntuación sin costo** de las 20 salidas guardadas de v3.1, con la lista ajustada tras la revisión: marca las mismas **4 de 20** (nibbles-11, -12, -16 y -18, todas por «chisporrotea/chisporroteo/chisporroteando» en la parte 1), es decir, esas 4 habrían pasado por el turno de corrección. No se hizo ninguna corrida pagada.

---

<a id="galeria-copy-001"></a>

## GALERIA-COPY-001 — El texto de un carrusel hecho con fotos y videos propios de Galería: línea de prompt `gallery-slide-v1` (m-24955927, CM-6) — 2026-11-06 · SIN PRUEBA REAL

**Qué cambió.** El prompt del texto (Claude, cadena `COPY_CHAIN = ("anthropic",)`, `qualify_creative/brand/render.py`) describe cada diapositiva de un carrusel en una línea (`_carousel_slides`). CM-6 suma una fuente de diapositiva nueva, `SlideSource.GALLERY` (una foto o un video que el dueño eligió en Galería, del negocio o de un producto, usado tal cual). Su línea (`_gallery_slide_line`, versión `gallery-slide-v1`) dice **de quién** es el medio, si es **foto o video**, **cuántos segundos** dura el tramo que se usa, si va **con o sin su sonido** y que **no lleva nada impreso**:

```
slide 2/3: the owner's own real 42 s video of the business, with its own sound, shown as it is, nothing printed on it
```

**Qué no cambió.** Las líneas de las otras fuentes (`generated`, `animated`, `existing`, `stock`) y del cierre quedan **byte a byte** iguales: un carrusel sin diapositivas de Galería recibe el mismo prompt que antes (lo fija `test_a_carousel_tells_the_copy_what_each_slide_shows`, sin tocar). El archivo nunca llega al modelo: solo esas palabras (épica §3; `test_a_gallery_carousel_tells_the_copy_what_each_own_medium_shows` comprueba que ninguna llave `gallery/` ni `catalog/` aparece en el prompt). Nada va a BytePlus.

**Por qué no hay medición real.** Regla del fundador para esta historia (2026-11-06): ninguna llamada pagada (Claude, BytePlus, Remotion) en pruebas ni en corridas locales, y el `.env` local apunta al bucket de producción. El cambio solo afecta a piezas nuevas que hoy no existen (no hay línea base que pueda empeorar), y la línea no pide un formato distinto al texto: le cuenta qué se ve. Lo que queda por medir:

| Qué medir | Cómo | Cuándo |
|---|---|---|
| El texto de un carrusel de Galería frente al de un carrusel generado sobre el mismo tema | `just eval-copy` con 6–10 selecciones reales de Bianki y Polette (fotos del local + clips de producto), anonimizadas; mismos jueces de `copy_ai` | Cuando CM-7 deje crear desde `/create?medios=` y haya selecciones reales |
| Que el texto no prometa sonido que no hay ni hable de «imagen generada» | Regla del juez en el eval anterior | Igual |

Costo esperado: el mismo de cualquier texto de carrusel (una llamada de texto; la línea añade ≈ 25 tokens por diapositiva de Galería). La pieza no paga generación de imagen ni de video: cuesta **una creación del mes** y **0 segundos de video** (D5; `test_a_carousel_of_own_media_is_one_creation_and_no_video_seconds`).

---

<a id="ve05-001"></a>

## VE05-001 — Cortes y rostros del análisis de reels en 20 reels reales (m-24921050) — 2026-11-05/06

- **Qué:** detector de planos de VE-02 (`luma-diff-hist-1`) y personas y rostros por plano de la ficha de Haiku (`claude-haiku-5-5`), por el camino de producción `analyze_run_ideas`, sobre 20 reels públicos (15 de Instagram y 5 de TikTok, 7 categorías), frente a la anotación humana de Deivid adjudicada con Claude (187 cortes y 207 planos reales).
- **Resultado:** F1 de cortes **0,927** a ±0,25 s (179 / 20 / 8; 0,932 sin los 2 momentos «no estoy seguro»). **Pasa el umbral de 0,85 del ADR 44**: se queda el detector y no aplica proponer otro. Personas **94,9 %** y rostros **87,7 %** sobre 195 planos, **sin ninguna persona ni cara perdida** (versión 8 con la regla de cobertura final, por `replay` de las respuestas guardadas, sin llamar al modelo). Fuera de personas y rostros: 7703559161040211233 (enlace vencido en la 8; sus cortes salen de la 7) y `Dev_ZPatWha` (sin ficha en la 8).
- **Anotación:** las marcas humanas llegaban ≈ 0,27 s tarde (F1 0,34 tal cual, 0,82 corridas). Los 61 momentos en disputa se re-juzgaron a ciegas, y 25 «sí» sin cambio brusco de imagen (movimientos de cámara) se descartaron.
- **Gasto:** 22 créditos de ScrapeCreators y USD 0,1508 de Haiku el 2026-11-05; la versión 8 en vivo costó USD 0,0783: USD 0,0043 por ficha terminada (18) y USD 0,0041 por reel intentado (19). El puntaje y el `replay` son gratis.
- **Descarga de TikTok desde el servidor de producción:** funciona (3/3 TikTok, +1 Instagram: respuestas 206 de 1 MB por rango, sin 403 ni 410), con los límites anotados en el informe §9.
- **Historia de versiones (6 → 7 → 8) y prueba con 60 reels nuevos:** [REELSHEET-001](#reelsheet-001).
- **Informe y hoja:** [ve05-medicion-cortes-rostros.md](ve05-medicion-cortes-rostros.md) · [ve05-anotacion-cortes-rostros.csv](ve05-anotacion-cortes-rostros.csv) · `just eval-cortes-rostros`.

---

<a id="reelsheet-001"></a>

## REELSHEET-001 — Ficha por planos de Haiku sin salida cortada: grupos de planos cortos, valores breves y techo de 9.000 (m-24955652) — 2026-11-05

**Por qué.** En la medición VE-05 (m-24921050, mismo día) se usó el techo de producción `MAX_OUTPUT_TOKENS = 5800`: **11 de 18 fichas reales** llegaron a `max_tokens`. Esos intentos se cobraron y luego se reintentaron. Con 12.000 terminaron 10 de 11. El reel de @blogilates (47 planos en 51,7 s) no entró ni así. `Dev_ZPatWha` (@zara) devolvió `reel` como texto 3 veces. La salida crece ≈ 500–650 tokens por plano. Decisión de Deivid: ficha más corta, juntar los planos muy cortos y techo cercano a 9.000.

| Campo | Valor |
|---|---|
| Quién | agente backend-engineer (Claude Code), por encargo de Deivid; gasto aprobado ≤ USD 0,12 en Haiku y 0 créditos de ScrapeCreators |
| Modelo | `claude-haiku-5-5` con esfuerzo `low`, una llamada por reel y la herramienta `describir_reel` (no estricta) |
| Versiones | `ANALYSIS_VERSION = 7` · prompt `reel-sheet-prompt-8` · esquema `reel-sheet-schema-4` · detector `luma-diff-hist-1` · muestreo `shots-2x-anchors-1` sobre grupos `groups-min1s-max12-1` |
| Cambios | (1) **Grupos:** los planos consecutivos de menos de 1 s se juntan, con un máximo de 12 grupos (`reel_analysis_groups.py`). Haiku describe los grupos y la fila guarda los planos detectados, cada uno con la descripción de su grupo. (2) **Valores breves:** ≤ 8 palabras por plano, ≤ 12 por reel y una o dos etiquetas de evidencia. `habla` queda vacía si no hay corrección. El texto en pantalla sigue completo. (3) **Techo de 9.000.** (4) Si `reel` llega como texto con un objeto JSON, se repara; si no, falla con un aviso claro |
| Peor caso con `PRICES` | **USD 0,011462** por pedido: 12 grupos, 32 imágenes de 1.600 tokens cada una, transcripción recortada y 9.000 tokens de salida. Con 12 grupos el muestreo manda como mucho 27 imágenes, y entonces el peor caso es **USD 0,010628**. `MAX_REQUEST_USD = 0,0115` (test `test_the_worst_request_is_pinned_with_prices`). El mismo pedido costaba USD 0,009862 con 5.800 tokens de salida |
| Camino | Se llamó a `ReelDescriber` (el paso `describe` de producción) directamente sobre la **fuente ya guardada en R2** de cada fila v6 de VE-05 (`public/reel-analyses/…/source.mp4`), con la transcripción de esa fila. Los fotogramas se guardaron en una carpeta temporal y no se escribió nada en la base. No pasó por el worker, porque las URL firmadas ya vencieron. El arnés está fuera del repositorio: `%TEMP%/m24955652/live.py` |
| Material | Los 18 reels que VE-05 describió con la configuración de producción (los 20 menos los dos de la mañana), sin elegir |

**Resultado: 18 de 18 `ok` al primer intento** (antes: 6 de 18). Ningún pedido llegó a `max_tokens`, y el máximo fue 6.897 tokens de salida (77 % del techo). Total **USD 0,071856**; media **USD 0,003992** por reel, mediana USD 0,004272, rango USD 0,0011–0,0067. Antes, la mediana por ficha terminada era USD 0,0096, sumando el intento cortado. `Dev_ZPatWha` terminó bien, con `reel` como objeto: esta vez no hubo nada que reparar. @blogilates (47 planos, 12 grupos) terminó con USD 0,0060.

| Reel | Red | Planos detectados | Grupos | Imágenes | Estado | Tokens ent. / sal. | USD | s |
|---|---|---|---|---|---|---|---|---|
| DfE_7hlARpS | IG | 12 | 6 | 15 | ok | 23.018 / 3.814 | 0,004316 | 48,6 |
| Dev_ZPatWha | IG | 1 | 1 | 5 | ok | 8.886 / 1.204 | 0,001104 | 16,5 |
| Dem0JDcTNkR | IG | 1 | 1 | 5 | ok | 10.721 / 1.342 | 0,001356 | 52,7 |
| De7LIqOCfFf | IG | 1 | 1 | 5 | ok | 10.699 / 1.398 | 0,001382 | 18,0 |
| DfU1xGhEhn9 | IG | 17 | 12 | 27 | ok | 38.067 / 6.486 | 0,006663 | 84,2 |
| DfAoszqCaG8 | IG | 4 | 4 | 11 | ok | 18.225 / 3.422 | 0,003147 | 62,0 |
| De64IIPjs6r | IG | 16 | 7 | 17 | ok | 25.496 / 4.128 | 0,004227 | 38,4 |
| De9dUoCAGth | IG | 13 | 10 | 23 | ok | 33.190 / 5.596 | 0,005730 | 56,5 |
| DeY-zYDtQvt | IG | 3 | 3 | 9 | ok | 15.611 / 1.996 | 0,002172 | 17,6 |
| DeeU4qItcFx | IG | 10 | 4 | 11 | ok | 18.108 / 2.785 | 0,002816 | 19,5 |
| DewquIkOYcp | IG | 13 | 6 | 15 | ok | 23.030 / 4.033 | 0,003933 | 29,2 |
| DezCpl9RsGA | IG | 11 | 10 | 23 | ok | 32.918 / 6.390 | 0,006100 | 43,7 |
| De9ffXrO_15 | IG | 10 | 8 | 19 | ok | 28.033 / 4.874 | 0,004853 | 26,8 |
| 7704417191021645078 | TT | 13 | 7 | 17 | ok (habla corregida en el plano 9) | 18.561 / 6.036 | 0,004487 | 33,0 |
| 7702633972072828190 | TT | 47 | 12 | 27 | ok | 38.223 / 5.109 | 0,005990 | 42,5 |
| 7703998863132265751 | TT | 9 | 6 | 15 | ok | 16.729 / 4.455 | 0,003513 | 28,1 |
| 7703559161040211233 | TT | 11 | 10 | 23 | ok | 23.205 / 4.778 | 0,004323 | 34,0 |
| 7703284420895116552 | TT | 16 | 12 | 27 | ok | 26.825 / 6.897 | 0,005744 | 45,2 |

**Hallazgos y límites.**

- **Por grupo se escribe casi lo mismo que antes por plano:** ≈ 500–550 tokens. Lo que bajó la salida fue tener menos unidades descritas. Un reel con 12 grupos de mucho texto en pantalla llegó a 6.897 tokens, así que el margen hasta 9.000 es real, pero no enorme.
- **Lo que se pierde:** un plano juntado con otro hereda la descripción de su grupo. Por ejemplo, personas y rostros quedan iguales en todos los planos del grupo. VE-05 puntúa personas y rostros por plano real, así que en reels de cortes rápidos ese acierto se medirá sobre la descripción del grupo. Los cortes (F1) no cambian: los planos guardados son los del detector.
- **La forma de `reel`:** la causa del fallo de VE-05 no se reprodujo (aquí volvió como objeto), así que no se sabe qué texto llegaba. La reparación cubre JSON plano, entre ```` ``` ````, tras un prefacio o con texto detrás; un texto que no contiene un objeto falla con el aviso `reel: str of N chars, not a JSON object`, sin contenido.
- **Calidad de los valores:** se leyeron dos respuestas completas. Los valores son más cortos, aunque varios pasan de 8 palabras (≈ 10–12). Una vez el modelo escribió `unknown` dentro del texto en pantalla (`[destacado: negro, grande] Z / unknown`). No se midió el acierto descriptivo: eso es VE-05 fase 2.
- **Arnés:** las respuestas crudas quedaron en `%TEMP%/m24955652/raw/` y no se versionan, porque son material de terceros.

**Adenda (2026-11-06): personas y rostros por fotograma. La regla final y su medición en vivo están en la adenda 2; esta tabla describe el primer paso.** VE-05 anotó a mano los planos de 20 reels reales. Con los grupos, personas y rostros se decidían por grupo, y cada plano heredaba «se ve una persona» si algún plano de su grupo la mostraba. En los mismos 156 planos, los falsos «hay una persona» subieron de 6 (por plano, antes de los grupos) a 20; las personas no vistas siguieron en 0. Ejemplo: en `DewquIkOYcp` solo los planos 2, 6, 10 y 12 muestran personas, y los 13 planos salieron con persona. Importa porque un plano con persona o cara no puede usarse «Igual al original».

| Campo | Valor |
|---|---|
| Versiones | `ANALYSIS_VERSION = 8` · prompt `reel-sheet-prompt-9` · esquema `reel-sheet-schema-5`; detector, muestreo y grupos sin cambios |
| Cambio | Las familias se siguen describiendo por grupo. Para personas y rostros, Haiku contesta «si», «no» o «no_se» por **cada fotograma** que recibió (`personas_por_fotograma`, `rostros_por_fotograma`), y el código decide cada plano detectado con sus propios fotogramas: con persona si alguno dice «si»; sin persona solo si **todos** dicen «no»; en cualquier otro caso, «no se sabe». Un fotograma omitido nunca cuenta como «no». Un plano sin fotogramas propios solo hereda «se ve» de los fotogramas de su grupo, nunca «no se ve». Una cara visible cuenta como persona |
| Respaldo | `people_presence` y `visible_faces` por grupo siguen en la herramienta. Si los campos por fotograma faltan o vienen mal, o si el grupo dice «se ve» y ningún fotograma dice «si», se usa la regla anterior: la respuesta mala nunca da un resultado menos seguro que antes |
| Procedencia | `reel_sheet.presence`: lo que se contestó de cada fotograma (con la numeración guardada) y de dónde salió cada plano (`own_frames`, `group_frames`, `group_fallback`, `no_frames`) |
| Costo | Salida estimada: ≈ 16 tokens más por fotograma, ≈ 650 con 27 fotogramas. El máximo medido de 6.897 pasaría a ≈ 7.550, por debajo del techo de 9.000, que no cambia. El prompt más largo sube el peor pedido a **USD 0,011545** con 32 imágenes (**USD 0,010711** con las 27 que permiten 12 grupos), así que `MAX_REQUEST_USD` pasa de 0,0115 a **0,0116** |
| Estado | Medido en vivo el 2026-11-06: ver la adenda 2, abajo. Esa medición agregó la regla de cobertura |


**Adenda 2 (2026-11-06): medición en vivo de la versión 8 y regla de cobertura.** Se repitió VE-05 en local con Haiku real sobre los mismos 20 reels (`analyze_run_ideas`, camino de producción, 0 créditos de ScrapeCreators). 19 terminaron `ok`. Uno (TikTok 7703559161040211233) quedó `source_unavailable` porque el enlace del video ya había vencido, así que no es una falla del análisis. Costo: USD 0,078 en total, USD 0,0041 de media por reel. Se comparó contra la anotación humana por plano, **revisada**: Deivid y Claude corrigieron juntos las tomas donde la anotación se contradecía con las dos versiones del modelo (`ve05/tomas/personas_rostros_revisado.csv`, fuera del repo). La regla: una persona o cara que aparece en cualquier momento del plano cuenta, aunque sea parcial.

Medido sobre 195 planos (sin el reel caído):

| Versión | Personas: aciertos | Personas que se le pasan | Personas de más | Rostros: aciertos | Caras que se le pasan |
|---|---|---|---|---|---|
| 7 (personas por grupo) | 92,3 % | 0 | 14 | 86,7 % | 2 |
| 8 (por fotograma, un «no» basta) | 96,9 % | **1** | 4 | 89,7 % | 2 |
| 8 + regla de cobertura | 94,9 % | **0** | 10 | 87,7 % | **0** |

- **Por qué falló la 8:** en planos con un solo fotograma, ese único «no» decidía. En un plano de 1,6 s el único fotograma (7,2 s) mostraba solo el producto, y la gente pasaba al principio (5,95–6,5 s). Con la regla por grupo de la versión 7 ese plano salía «se ve».
- **Regla de cobertura (`PRESENCE_MAX_GAP_S = 0,5`, `PRESENCE_RULE_VERSION = presence-frames-gap0.5-3`, emparejada con `ANALYSIS_VERSION = 8` en `PRESENCE_RULES`):** un plano queda «no se ve» solo si cumple tres condiciones: todos sus fotogramas dicen «no»; entre el inicio del plano, sus fotogramas y el final no hay un hueco de más de 0,5 s; y el resumen del grupo coincide. Si no, toma la lectura del grupo, como en la versión 7 (`sparse_fallback` en `reel_sheet.presence`): «se ve» si algún fotograma del grupo dice «si»; «no se ve» solo si el grupo dice «no se ve» y ningún fotograma lo contradice; si no, «no se sabe». Un rostro «si» cuenta siempre como persona, aunque el campo de personas venga roto. Ese caso lo encontró la revisión independiente: podía destrabar «Igual al original» y está cubierto por un test.
- **Cómo se midió la regla:** es solo código, así que no se volvió a llamar a Haiku. Las respuestas por fotograma guardadas en vivo se pasaron por `resolve_presence` del código final. Da lo mismo que la simulación previa.
- **Un error del modelo que la regla cubre:** en un reel, Haiku contestó rostro «no» a un fotograma con la cara de frente (34,0 s) y «si» a uno donde solo se veían boca y mentón. Se confirmó en Langfuse que el pedido iba en orden y que el código guardó cada respuesta en su fotograma. Ese plano tiene un solo fotograma, así que ahora decide el grupo.
- **Lo que no cambia el riesgo:** «Igual al original» exige que no se vean personas **ni** rostros. Un rostro perdido en un plano con persona vista no lo destraba.
- **Prueba del caso riesgoso con 60 reels nuevos (2026-11-06):** 5 por cuenta, de las mismas 12 cuentas, ya listados (0 créditos de ScrapeCreators). 56 terminaron `ok`, con 961 planos y USD 0,29. El caso riesgoso es un plano que queda «no se ve» por sus propios fotogramas mientras otro plano de su grupo muestra a alguien; con la regla de la versión 7 ese plano habría quedado «se ve». Salieron 11 planos así; 4 eran el mismo video publicado en Instagram y en TikTok. Deivid revisó cada plano completo, cuadro por cuadro. Solo 2 quedaban sin persona **y** sin rostro, que es lo que destraba «Igual al original». Uno era correcto: una estatua sin gente; la persona que se veía era el primer cuadro del plano siguiente. El otro fue un error: manos que sostienen una bolsa en los últimos cuadros de un plano de 0,38 s, cuyos dos fotogramas (0 y 0,21 s) estaban oscuros. **No hubo ningún rostro perdido.**
- **Decisión de Deivid (2026-11-06):** se queda la regla nueva. Acepta el riesgo medido: 1 plano con el cuerpo de alguien, sin cara, en 1.156 planos. El bloqueo que importa es el de Seedance con caras reales, y ahí no hubo ningún error.
- **Idea abierta, fuera de este PR:** que un plano con persona se arme con un avatar de OmniHuman y después pase por Seedance. Cambia la decisión F6 del ADR 44 («nunca pasar solo a Avatar») y adelanta VE-17, así que necesita su propia decisión. Para eso lo que importa es detectar caras, y su costo son los rostros de más: 15 de 195 planos (8 %) con la regla actual. Un plano solo con manos o piernas no sirve para un avatar.
- **Seguimiento (2026-11-12, m-24993025):** dos reels de TikTok de unos 60 s se cortaron en el techo de 9.000. El tope ahora crece con los fotogramas, de 9.000 a 16.000, y un corte falla como `model_output_cut` sin reintento. Estimación sin gastar en [analisis-reel-tope-salida-20261112.md](analisis-reel-tope-salida-20261112.md).

---

<a id="wa-vivo-001"></a>

## WA-VIVO-001 — Prueba en vivo del menú de WhatsApp con Bianki: «Mejorar mi texto» y lector de menú (m-24955640) — 2026-11-04/05

| Campo | Valor |
|---|---|
| Fecha | Uso del 2026-11-04 (20:01–20:07 UTC) y del 2026-11-05 (11:59–15:41 UTC). Registro hecho el 2026-11-05 |
| Quién | Probó el fundador (Herwin), a mano, desde la pantalla de WhatsApp. Registró el agente data-scientist-fde (Claude Code), con lecturas de solo consulta en producción. Ticket [m-24955640](https://project.larksuite.com/5h2wsx/issue/detail/24955640) |
| Entorno | **Producción**, cliente piloto **Bianki** (shawarma y ensaladas, San Cristóbal, Venezuela), número real de WhatsApp conectado |
| Qué se probó | Todo el flujo del menú publicado el 2026-11-04: el menú nace lleno (PR #436), «Mejorar mi texto» (PR #437, `suggest_ai`, prompt `wa-suggest-1`), cargar el menú desde una foto o la página (PRs #439 y #456, `import_ai`, `wa-import-1` y luego `wa-import-2`) y «Foto o menú» en el chat (PR #457, sin modelo) |
| Modelo | `claude-sonnet-5-5`, esfuerzo `low` (ficha [`claude-sonnet-5-5.md`](claude-sonnet-5-5.md)). Topes: US$0,17 por sugerencia, US$0,30 por importación |
| Lo que dijo el fundador | «parece funcionar bien», sin detalle |
| Fuentes | Consultas `SELECT` sobre `consumption_ledger`, `whatsapp_menus`, `whatsapp_menu_versions`, `whatsapp_outbox` y `brand_products` de este tenant; `starter.definition_gaps` corrido en local sobre las definiciones guardadas; `git log` para las horas de los merges. Nada se escribió en producción. Los textos de clientes finales no se leyeron |

**Lo que se pudo medir.**

| Medida | Valor | Fuente |
|---|---|---|
| Menús del negocio | 3 creados el 2026-11-04 (uno sin versiones, uno con 1 borrador, uno con 3 versiones). Uno solo publicado | `whatsapp_menus`, `whatsapp_menu_versions` |
| Huecos del menú publicado, por versión | v1 (20:01 UTC, el menú lleno de PR #436): **9 huecos** en 5 respuestas. v2 (20:07): **2** (tiempo de entrega y tiempo de respuesta en reservas). v3 (2026-11-05 11:59, **publicada**): **0** | `definition_gaps` sobre cada versión |
| Respuestas cambiadas v1 → v2 | 4: horario, domicilio, ubicación y formas de pago. Es el patrón de una importación aceptada (7 de los 9 huecos llenados con datos del negocio) | comparación campo a campo de las definiciones |
| Respuestas cambiadas v2 → v3 | 3: el saludo, domicilio (precio y minutos) y reservas («24 horas»). Valores cortos; no se puede saber si salieron de «Mejorar mi texto» o se escribieron a mano | ídem |
| Productos creados desde la importación | **22**, todos en el mismo minuto (2026-11-04 20:03 UTC), entre la v1 y la v2: 22 con precio (US$1,50–45,00, moneda USD, la del negocio), 10 con descripción, 21 sin foto (el flujo no trae fotos; uno la recibió después). Es todo el catálogo de la marca | `brand_products`, `product_media` |
| «Foto o menú» en el chat | 5 respuestas con adjunto el 2026-11-05 entre 15:29 y 15:41 UTC: **3 menús y 2 productos**, las 5 enviadas, 0 reintentos, 0 códigos de error. Ninguna foto suelta ni pieza. En 2 conversaciones | `whatsapp_outbox` (solo conteos) |

**Hallazgo: el error de frases como valores llegó al menú publicado y sigue ahí.** La importación del
2026-11-04 (20:03–20:07 UTC) corrió con **`wa-import-1`**: el PR #456 (`wa-import-2`) se fusionó a las
21:02 UTC, una hora después. Según el commit de la corrección, la fuente fue la página web. El lector
devolvió explicaciones enteras como valores y la pantalla las pegó en los huecos de la plantilla; es
el hallazgo de producción que motivó `wa-import-2`. Lo nuevo es que **la respuesta «Domicilio» de la
versión publicada (v3) conserva esas frases**: «Llevamos tu pedido a La cobertura se confirma por
WhatsApp según la dirección de entrega. El envío cuesta REF 2,5 el costo exacto se confirma…». El
dueño solo completó los dos huecos que quedaban y publicó. `definition_gaps` da 0 porque no queda
ningún `[hueco]`: **la comprobación de huecos no detecta un texto roto**. Ninguna fila de
`whatsapp_outbox` contiene ese texto, así que no consta que un cliente lo haya recibido (las
respuestas automáticas pueden guardar solo el paso y no el texto; no se comprobó más).
Segundo defecto menor en la misma versión: «Ubicación» dice «…Paramillo, San Cristóbal, San
Cristóbal»: la dirección leída ya traía la ciudad y la plantilla la agrega otra vez.

**Lo que no se pudo medir, dicho sin rodeos.**

- **Número de llamadas, tokens y costo real: sin medición.** `consumption_ledger` tiene **0 filas en
  toda la base de producción**, de todos los proveedores y de todas las fechas.
  `claude_tools._record_anthropic_consumption` no pasa `tenant_id` y en el código no hay ningún
  `consumption_scope(...)` abierto, así que el registro es un no-op en todos los caminos. Los logs
  (`whatsapp suggestion: … usd=…`, `whatsapp menu import: … dropped=…`) se perdieron: los contenedores
  `reflex` y `api` se recrearon el 2026-11-05 a las 18:26 UTC y el registro de Docker (`json-file`) no
  conserva los anteriores; la ventana de 72 h devolvió 0 líneas. Las trazas de Langfuse viven en
  otra máquina y no se consultaron. **Los costos de la ficha siguen siendo estimaciones offline.**
- **Cuántas veces se usó «Mejorar mi texto»:** desconocido. La propuesta no se guarda; ningún cambio
  del menú se puede atribuir con certeza al modelo. **Huecos conservados, hechos añadidos, reintentos
  o rechazos de `wa-suggest-1`: sin medición.**
- **`wa-import-2` en vivo: sin evidencia de ninguna llamada.** Después del merge no hay otra tanda de
  productos ni respuestas cambiadas con forma de importación. La clasificación `value`/`sentence`
  sigue probada solo offline.
- **Datos descartados por falta de cita (`dropped`) y aciertos letra por letra de las citas:** sin
  medición (venían en el log perdido y en la propuesta, que no se guarda). Tampoco se sabe si alguna
  importación se hizo desde foto o PDF ni si `count_tokens` aceptó el pedido.
- **Precios correctos frente a la carta:** no se comparó; los 22 precios no se cotejaron con la carta
  real de Bianki.

**Costo de este registro:** US$0. Ninguna llamada a modelos ni créditos de ScrapeCreators.

**Qué se propone (sin aplicar; dueño: backend-engineer junto con este agente).**

1. Corregir a mano «Domicilio» y «Ubicación» del menú publicado de Bianki (lo hace el dueño o el
   fundador desde la pantalla; este registro no toca producción).
2. Abrir `consumption_scope(tenant_id, brand_id, operation="wa_suggest" | "wa_import")` alrededor de
   `suggest_for_brand` e `import_menu_facts` (y revisar los demás llamadores de `claude_tools`, porque
   el registro está vacío en toda la app). Sin eso, ningún costo de Claude de producción se puede
   medir después de un despliegue.
3. Un aviso antes de publicar cuando una respuesta tiene una frase pegada dentro de otra (punto o
   mayúscula a mitad de la plantilla, ciudad repetida), además de `definition_gaps`.
4. Repetir la muestra con `wa-import-2` sobre la carta impresa y la página de Bianki con los logs o el
   registro activos, y anotar llamadas, tokens, costo, `dropped` y frases clasificadas.

---

<a id="sent-haiku-001"></a>

## SENT-HAIKU-001 — Sentimiento de comentarios: Haiku contra robertuito sobre los 408 comentarios públicos (m-24854495) — 2026-10-25 · PENDIENTE

`[PENDIENTE DE ETIQUETAS · preparado 2026-10-25]`

| Campo | Valor |
|---|---|
| Fecha | 2026-10-25 (preparación y prueba de humo). La medición se corre cuando vuelvan las etiquetas |
| Quién | Agente data-scientist-fde (Claude Code). Ticket [m-24854495](https://project.larksuite.com/5h2wsx/issue/detail/24854495) |
| Decisión que mide | Fundador, 2026-10-25, opción C: el sentimiento de comentarios y menciones pasa de robertuito a Claude Haiku 5.5 reutilizando `replies.triage.ClaudeCommentTriager`, separado de la intención. robertuito se apaga en producción por defecto (PR #340, `QUALIFY_SENTIMENT_ENABLED`) |
| Candidato | `claude-haiku-5-5`, esfuerzo `low`, herramienta estricta `registrar_comentarios`, `tool_choice: auto`, lotes de 25. Prompt **`atender4a.1-conf`** = `atender4a.1` palabra por palabra más una sección que pide `confidence` (0 a 1) del sentimiento, para que `score` siga siendo un número real. No se llama `atender4a.2` porque ese nombre ya es del prompt de borradores. `atender4a.1` sigue disponible y sigue siendo el valor por defecto en el código (`TRIAGE_PROMPTS`) |
| Línea base | `pysentimiento/robertuito-sentiment-analysis`, revisión `a2cc0f67ebd705c55191e25a05ba23d885fcc09b`, `robertuito-sentiment-v1`, local en CPU (grupo `ml`), tal como corría en producción |
| Conjunto | **Solo los 408 comentarios públicos** ya anonimizados de `intent_golden_v1.jsonl`, con la misma división `dev`/`test` (203/205), en `packages/api/eval_data/sentiment_golden_v1.public.jsonl` con la columna de sentimiento vacía. Decisión del fundador del 2026-10-25: sin exportación de producción |
| Etiquetado | A ciegas, Raul y Yesika, sin ver ninguna propuesta de modelo. Reglas S1–S8 en [`guia-etiquetado-sentimiento.md`](../guia-etiquetado-sentimiento.md). 100 comentarios en común para el κ (umbral 0,70 sobre al menos 50) y 154 propios: **254 comentarios por persona**. Los desacuerdos los decide una tercera persona. Kit final: `~/qualify-eval-data/sentiment/kit-solo-publicos/` (fuera del repositorio) |
| Umbrales para cambiar | Cada clase con P ≥ 0,80, R ≥ 0,70 y n ≥ 8 en `test`; recall de `neg` ≥ 0,90; macro-F1 de Haiku ≥ macro-F1 de robertuito. Una clase que no llega se informa como «no fiable» por nombre |
| Herramientas | `just sentiment-kit public | build | merge` ([`sentiment_kit.py`](../../packages/api/evals/replies_ai/sentiment_kit.py)); `just eval-replies --sentiment [--robertuito] [--split dev|test]` ([`run_experiment.py`](../../packages/api/evals/replies_ai/run_experiment.py)); métricas puras en `qualify_api/evals/comment_sentiment.py` |

**Comentarios reales: no usados.** La exportación de solo lectura [`export_real_comments.sql`](../../packages/api/evals/replies_ai/export_real_comments.sql) se dejó escrita y probada en local, pero **no se usó: el fundador eligió solo comentarios públicos el 2026-10-25**. Nunca se corrió en producción.

**Límite que hay que leer junto al resultado: el recall de `neg` descansa solo en datos públicos.** Los 408 son comentarios públicos de negocios hispanohablantes con pocas quejas, y casi ninguna de los rubros ni de los países de los clientes. Un `neg` fiable aquí dice poco de cómo se detectan las quejas reales de Bianki, PuntoServis o la inmobiliaria, que son las que el dueño no puede dejar pasar. **Cuántos `neg` hay en cada división se sabe al volver las etiquetas**: `just sentiment-kit merge` lo informa en `support_by_split` (`acuerdo.json`) y se copia aquí. Con menos de 8 `neg` en `test` la clase queda «no fiable» por falta de ejemplos, sin importar el modelo; con menos de 15 el recall varía mucho de una corrida a otra.

| `neg` por división | `dev` | `test` |
|---|---|---|
| Comentarios etiquetados `neg` | pendiente | pendiente |

**El país no se puede cortar.** Los 408 no traen país (`country:desconocido`), así que el corte CO/VE/UY que pide el ticket queda vacío en esta medición. Los cortes de sarcasmo y de solo emojis sí se informan.

**Prueba de humo del 2026-10-25 (la única llamada pagada de esta preparación).** Se corrió con el nombre provisional `atender4a.2`; el texto del prompt es el mismo de `atender4a.1-conf`.

| Medida | Haiku `atender4a.1-conf` | robertuito |
|---|---|---|
| Material | Los 10 primeros comentarios públicos (`pub-0001`…`pub-0010`), sin etiquetar, en 2 lotes de 5 para comprobar la caché | los mismos 10 |
| Costo | **US$0,000591** (280 tokens de entrada sin caché, 722 de salida, 1.498 escritos y luego 1.498 leídos de caché) | US$0 (CPU local) |
| Latencia por lote de 5 (p50 / p95) | 1,74 s / 4,69 s | 0,07 s / 0,37 s |
| Caché del prompt | **Se lee**: el segundo lote leyó 1.498 tokens (`cache_read_input_tokens > 0`). Haiku 5.5 cachea desde 512 tokens | — |
| Confianza devuelta | 10 de 10, entre 0,35 y 0,90, no constante | puntaje softmax 0,49–0,85 |
| Coincidencia | 8 de 10 con robertuito. Difieren «Beauty» y un elogio corto: robertuito `pos`, Haiku `neu` | |

- Las herramientas funcionan de punta a punta: ambas corridas, confianza, latencia por lote, caché y procedencia (modelo, revisión, versión del prompt, sha256 del conjunto) quedan en el informe, que se guarda fuera del repositorio.
- **Observación, no medición:** Haiku dejó «Belleza» en `neu` con confianza 0,4. Según S1 de la guía es `pos`. Si se repite en `dev` cuando haya etiquetas, se corrige el prompt **en `dev`**, con una versión nueva, nunca mirando `test`.
- El costo de la prueba de humo no sirve como costo por comentario: con lotes de 5 pesa la escritura de caché. Con lotes de 25 la medición anterior dio US$0,000019 por comentario (`atender4a.1`).

**Lo que falta, en orden.**

1. El fundador envía a Raul y a Yesika su hoja (`etiquetado_raul.csv`, `etiquetado_yesika.csv`) y la guía, desde `~/qualify-eval-data/sentiment/kit-solo-publicos/`. Nadie se las ha enviado todavía.
2. Al volver las hojas: `just sentiment-kit merge --dir ~/qualify-eval-data/sentiment/kit-solo-publicos --sheet raul=… --sheet yesika=…`. Si κ < 0,70, se ajustan las reglas y se vuelve a etiquetar; los desacuerdos van a una tercera persona (`desacuerdos.csv`, columna `decision`). Copiar aquí los `neg` por división.
3. `just eval-replies --sentiment --robertuito --golden-sentiment ~/qualify-eval-data/sentiment/kit-solo-publicos/golden.jsonl --split dev` para ajustar (si hace falta), y una sola vez `--split test`, con `atender4a.1` y con `atender4a.1-conf`.
4. Resultado aquí, en la ficha [`claude-haiku-5-5.md`](claude-haiku-5-5.md) y en [`robertuito-sentiment.md`](robertuito-sentiment.md).

**Costo estimado de la medición completa:** unas 408 clasificaciones por vuelta en total; 5 vueltas en `dev` (203) y 2 en `test` (205, los dos prompts) suman unas 1.400, a unos US$0,00002–0,00003 cada una: **≈ US$0,03–0,05**. Por cliente al mes (300 comentarios) son ≈ US$0,006–0,009.

**Gasto de esta preparación:** US$0,000591 (la prueba de humo). Ninguna otra llamada pagada; ningún crédito de ScrapeCreators.

---

<a id="pb6-001"></a>

## PB6-001 — Costo real de una precarga de identidad de marca en el Alta (m-24852200) — 2026-10-25

| Campo | Valor |
|---|---|
| Fecha | 2026-10-25 |
| Quién | Agente data-scientist-fde (Claude Code). Ticket PB-6 [m-24852200](https://project.larksuite.com/5h2wsx/issue/detail/24852200), épica [m-24852192](https://project.larksuite.com/5h2wsx/story/detail/24852192) ([`epica-prellenado-brand-kit-alta.md`](../epica-prellenado-brand-kit-alta.md) §2.6) |
| Objetivo | Medir cuánto cuesta de verdad una precarga del Alta, para que el fundador fije `QUALIFY_ALTA_PREFILL_MAX_USD` (PB-4) |
| Qué se corrió | `qualify_api.creative.brand_prefill.prefill_brand_kit(..., propose=True)` con los `CallCaps` por defecto (6 pedidos a ScrapeCreators, 3 corridas de Claude). Es el mismo camino que corre el worker del Alta, sin cambios. Pipeline `PREFILL_VERSION = 1`, `main` en `ddad1034` (con #334, que ya cobra la lectura y la escritura de caché) |
| Modelos | **`claude-sonnet-5` con razonamiento**, no Haiku. Rubro: `from_profile.generate`, esfuerzo `low`, prompt `from_profile:6c769545282d`. Etiquetas del catálogo: `hashtag_ai.select_hashtags`, esfuerzo `medium`, hasta 8 turnos con herramientas, prompt `select_hashtags:16a6035cc6d1`. Revisión devuelta por la API: `claude-sonnet-5` |
| Proveedor de lectura | ScrapeCreators: `/v1/instagram/profile` + `/v2/instagram/user/posts` (siempre 2 pedidos). Clave `SCRAPECREATORS_API_KEY` |
| Claves | `QUALIFY_ANTHROPIC_API_KEY`, `SCRAPECREATORS_API_KEY`, leídas del `.env` local dentro del proceso |
| Entorno | Solo el stack local: un tenant desechable por cuenta en el Postgres local, borrado al terminar (`brand_kit_details`, `creator_profile_cache`, `social_account_claims`, `brands`, `tenants`). Ni producción ni tenants reales; sin workers |
| Script | [`packages/api/evals/alta_prefill_cost/run_experiment.py`](../../packages/api/evals/alta_prefill_cost/run_experiment.py) (`just eval-precarga`). Los resultados crudos se guardan fuera del repositorio |
| Langfuse | No había claves `LANGFUSE_*` en el `.env` local, así que los tokens salen del `usage` de cada respuesta de la API (`CallStats`), guardado en `provenance.claude` |

**Cuentas.** Las tres cuentas que administra el fundador estaban **vacías** el día de la prueba (0 publicaciones; lo confirmó en paralelo otra consulta con la CLI de ScrapeCreators). Por eso, con su acuerdo (2026-10-25), la muestra se completó con tres cuentas públicas del mismo rubro que no son suyas. Se nombran de forma genérica y sus datos no se guardaron en el repositorio ni en ningún tenant real.

| # | Cuenta | Qué tiene |
|---|---|---|
| A | Bianki, cuenta secundaria (del fundador) | Vacía: sin biografía útil ni publicaciones |
| B | Qualify, cuenta propia de Attitude Factory | Vacía |
| C | Bianki, cuenta principal (del fundador) | Biografía y categoría, 0 publicaciones |
| D | Heladería pública de Armenia (CO) | 12 publicaciones leídas |
| E | Heladería pública del Valle (CO), dos sedes | 9 publicaciones leídas |
| F | Hamburguesería pública de delivery del Táchira (VE) | Biografía, 0 publicaciones en la ventana de lectura |

**Método.** Cada cuenta se corrió dos veces:

1. **En vivo:** tenant nuevo, sin caché del perfil, así que se lee ScrapeCreators.
2. **Con caché:** el mismo tenant. El perfil sale de la caché del tenant (0 créditos). Antes se vacía la memoria en proceso del catálogo de etiquetas, para que Claude corra otra vez como lo haría en un reintento del worker desde un proceso nuevo.

Costo de Claude: `claude_tools.cost_breakdown`. Costo de ScrapeCreators: US$0,00188 por crédito (plan Freelance).

### Resultado por cuenta

| # | Corrida | Resultado | Créditos SC | Corridas de Claude | Entrada / salida / lectura de caché / escritura de caché (tokens) | US$ Claude | US$ total | Latencia |
|---|---|---|---|---|---|---|---|---|
| A | en vivo | ok, sin propuesta de etiquetas | 2 | 0 | — | 0 | **0,0038** | 9,0 s |
| A | caché | ok | 0 | 0 | — | 0 | 0 | 0,3 s |
| B | en vivo | ok, sin propuesta de etiquetas | 2 | 0 | — | 0 | **0,0038** | 10,2 s |
| B | caché | ok | 0 | 0 | — | 0 | 0 | 0,3 s |
| C | en vivo (1.ª, caché de prompts fría) | ok, 5 etiquetas + paleta | 2 | 2 | 6.907 / 1.182 / 5.082 / 2.845 | 0,0338 | **0,0375** | 34,4 s |
| C | en vivo (2.ª, script corregido) | ok, 5 etiquetas + paleta | 2 | 2 | 7.439 / 1.266 / 7.927 / 0 | 0,0291 | 0,0329 | 23,3 s |
| C | caché | ok | 0 | 2 | 7.401 / 1.318 / 7.927 / 0 | 0,0296 | 0,0296 | 15,4 s |
| D | en vivo | ok, 4 etiquetas + paleta | 2 | 2 | 6.464 / 884 / 7.927 / 0 | 0,0234 | **0,0271** | 31,2 s |
| D | caché | ok | 0 | 2 | 6.863 / 990 / 7.927 / 0 | 0,0252 | 0,0252 | 13,3 s |
| E | en vivo | ok, 5 etiquetas + paleta | 2 | 2 | 6.309 / 867 / 7.927 / 0 | 0,0229 | **0,0266** | 32,7 s |
| E | caché | ok | 0 | 2 | 4.769 / 871 / 6.233 / 0 | 0,0195 | 0,0195 | 11,3 s |
| F | en vivo | ok, 5 etiquetas + paleta | 2 | 2 | 3.618 / 649 / 6.233 / 0 | 0,0150 | **0,0187** | 17,5 s |
| F | caché | ok | 0 | 2 | 5.749 / 1.018 / 7.927 / 0 | 0,0233 | 0,0233 | 13,2 s |

En la primera corrida de C, el script todavía no le pasaba sus `ports` a la función: los totales salen de `PrefillResult.usage` y el desglose por modelo, de la segunda corrida. El script ya está corregido.

**Por modelo y paso** (en vivo, cuentas C a F): todo es `claude-sonnet-5`.

- **Rubro** (`from_profile`): 1 turno, 215 a 1.160 tokens de entrada + 1.151 de caché y 245 a 280 de salida. Cuesta entre US$0,003 y US$0,005.
- **Etiquetas del catálogo** (`select_hashtags`): 3 o 4 turnos, 3.403 a 7.185 tokens de entrada + 5.082 a 6.776 de caché y 383 a 986 de salida. Cuesta entre US$0,012 y US$0,026, es decir **el 75–90 % del costo de Claude**.
- La tercera llamada que permite `CallCaps` (crear etiquetas cuando el rubro no propuso ninguna) **no hizo falta en ninguna cuenta**.

**Cruce con la CLI de ScrapeCreators** (`scrapecreators balance` antes y después de cada lote, tomado solo alrededor de mis corridas, porque otro agente consultaba la CLI en paralelo): 6.857 → 6.851 → 6.845 → 6.839, **18 créditos**. Coincide exactamente con los 9 pedidos en vivo × 2 que cuenta `PrefillUsage`. La caché costó 0 créditos, como se esperaba.

### Costo por Alta

| Medida | US$ |
|---|---|
| Cuenta vacía (A, B): solo la lectura | **0,0038** |
| Cuenta con contenido, en vivo: media (C 1.ª, D, E, F) | **0,0275** |
| Cuenta con contenido, en vivo: máximo observado (C, caché de prompts fría) | **0,0375** |
| Reintento con el perfil en caché: media (C a F) | 0,0244 (ScrapeCreators 0; Claude corre igual) |
| Pesimista razonable: 6 créditos + rubro + creación + etiquetas en sus 8 turnos, caché fría (extrapolado de lo medido, no observado) | ≈ 0,09 |
| Peor caso que permiten los `CallCaps` por defecto: 6 créditos + 3 corridas con su `max_tokens` lleno (4.000 + 4.000 + 8 turnos × 16.000 de salida) | ≈ **1,7** (teórico) |

**Hallazgo: los `CallCaps` limitan llamadas, no tokens.** Una corrida del catálogo puede llegar a 8 turnos de hasta 16.000 tokens de salida cada uno. Por eso el techo teórico (≈ US$1,7) queda 45 veces por encima de lo observado. Un tope en dólares que solo se revisa antes de correr (la estimación de PB-4, US$0,04) no detiene a una corrida que se dispare. Si se quiere un techo duro, debe venir de `max_tokens` y del número de turnos en el camino del Alta. Eso es un cambio en `hashtags/` y `brand_prefill.py`, con sus dueños.

**Latencia:** de 17 a 34 s en vivo con contenido, unos 10 s si la cuenta está vacía y de 11 a 15 s con caché. Corre en el worker, así que no retrasa la invitación.

### Precios verificados (2026-10-25)

| Precio | Página oficial | Valor | En el repositorio | ¿Coincide? |
|---|---|---|---|---|
| `claude-sonnet-5` | [platform.claude.com/docs/en/about-claude/pricing](https://platform.claude.com/docs/en/about-claude/pricing) | US$2 de entrada / US$10 de salida por millón; escritura de caché (5 min) US$2,50; lectura US$0,20. La nota 3 dice que US$2/US$10 queda como precio estándar: la subida a US$3/US$15 no ocurrirá | `claude_tools.PRICES` (2, 10), `CACHE_READ_PRICES` 0,20, `CACHE_WRITE_MULTIPLIER` 1,25 | Sí |
| `claude-sonnet-5-5` (no lo usa la precarga) | misma página | Lectura de caché **US$0,10** (0,05× la entrada, nota 2) | `CACHE_READ_PRICES["claude-sonnet-5-5"] = 0.20` | **No**: el repositorio cobra el doble por las lecturas. Arreglarlo en `claude_tools.py` |
| `claude-haiku-4-5` (no lo usa la precarga) | misma página | US$1 / US$5; lectura US$0,10 | (1, 5), 0,10 | Sí |
| ScrapeCreators | [scrapecreators.com](https://scrapecreators.com/) | Free: 100 créditos + hasta 7.000 de bono. Freelance: US$47 por 25.000 (US$1,88 por 1.000). Business: US$497 por 500.000 (US$0,99 por 1.000). Los créditos no vencen; «1 credit === 1 request (for most endpoints)» | `descubrir-reels-scrapecreators.md` y `adr-34`: los mismos valores | Sí |

El plan del fundador no está escrito en ningún lado. El saldo (≈ 6.840) cuadra con el bono del plan gratuito, así que hoy un crédito cuesta 0 al margen. Para el tope se usa el precio Freelance, el que habría que pagar al acabarse el bono.

**Gasto total de esta medición:** Claude ≈ US$0,24 (tres lotes), ScrapeCreators 18 créditos de precarga + 1 de la búsqueda de cuentas públicas (`instagram search-profiles`), ≈ US$0,04 a precio Freelance. **En total ≈ US$0,28**, por debajo de la guarda de US$1.

### Propuesta de tope para el fundador (sin aplicar)

**`QUALIFY_ALTA_PREFILL_MAX_USD = 0.10`**

- Queda **2,7 veces por encima del máximo observado** (US$0,0375) y 3,6 veces sobre la media con contenido (US$0,0275).
- Cubre el pesimista razonable (≈ US$0,09: etiquetas en sus 8 turnos, una corrida de creación, 6 créditos, caché fría).
- Deja pasar la estimación previa de PB-4 (US$0,04) con margen, así que ninguna Alta normal se queda sin precarga.
- No cubre el techo teórico (≈ US$1,7). Para eso hacen falta límites de tokens (hallazgo de arriba), no un tope más alto.
- En §5 de la épica se había descartado una propuesta de US$0,10, que entonces era una cifra sin medir. Esta sí sale de datos. Si el fundador prefiere un tope más justo, **US$0,06** todavía cubre todo lo observado con un 60 % de margen, pero deja fuera el pesimista razonable.

| Altas al mes | Con el costo medido (US$0,0275) | Si cada Alta llegara al tope (US$0,10) |
|---|---|---|
| 10 | US$0,28 | US$1,00 |
| 50 | US$1,38 | US$5,00 |
| 100 | US$2,75 | US$10,00 |

Un reintento suma unos US$0,024 por Alta con el perfil en caché. Una cuenta vacía cuesta unos US$0,004.

**Decisión del fundador (2026-10-25): US$0,15 por Alta** (`QUALIFY_ALTA_PREFILL_MAX_USD=0.15`), en lugar de los US$0,10 propuestos. Deja margen para los borradores de la opción B1 en el primer ingreso y para TikTok. Quedó registrada en la [épica, §5 punto 2](../epica-prellenado-brand-kit-alta.md#5-decisiones-del-fundador-herwin-2026-10-24). La precarga sigue apagada hasta que exista el límite duro de tokens y de turnos.

| Altas al mes | Si cada Alta llegara al tope fijado (US$0,15) |
|---|---|
| 10 | US$1,50 |
| 50 | US$7,50 |
| 100 | US$15,00 |

### Seguimiento OL2-0 (m-24854322) — medidor en dólares por turno — 2026-10-25

**Qué cambió.** El tope ya no cuenta llamadas: cada intento del Alta lleva un medidor en dólares (`claude_tools.DollarMeter`) con lo que queda del tope. Cada crédito de ScrapeCreators (US$0,0019) se anota antes del pedido. Cada turno de Claude se cotiza antes de enviarse a su peor costo (entrada acotada por los bytes del pedido + 1.000 tokens de margen, al precio de escritura de caché ×1,25, más `max_tokens` lleno de salida): sale como se pidió, con un `max_tokens` menor que sí cabe, o no sale. Límites del Alta: lectura de 2 créditos como máximo (instantánea 5: el perfil, y una página de publicaciones solo si hace falta), rubro con 1.500 tokens × 2 intentos (antes 4.000), etiquetas del catálogo en 3 turnos × 1.200 tokens con esfuerzo `low` y un aviso de «elige ahora» antes del último (antes 8 × 16.000 con `medium`), sin la llamada de creación. Si un turno se corta o el medidor lo rechaza, las etiquetas caen a las propias de la cuenta o a las de la llamada de rubro, y la corrida termina `ok`. El asistente web no cambia.

**Peor caso calculado** (test `test_alta_dollar_meter.py`): créditos 0,0038 + rubro 0,0465 + catálogo 0,0900 = **US$0,1403 ≤ 0,15**. Un 4.º turno del catálogo sumaría US$0,04 y rompería el tope. Corrida mínima: US$0,0501. Un test offline corre 240 Altas completas contra un Claude falso adversario (cortes, rechazos, tiempos agotados, uso informado de menos) con topes de 0,15 / 0,06 / 0,02 / 0,008: nunca se cobra ni se anota más que el tope, 0 excesos, todas terminan `ok`.

**Prueba de aceptación en vivo** (`just eval-precarga --alta-usd 0.15 --skip-cache-run --max-usd 0.30`, stack local, un tenant desechable por cuenta, borrado al terminar; `claude-sonnet-5`; las mismas cuentas públicas D, E y F de arriba):

| # | Resultado | Créditos SC | Turnos rubro / catálogo | Salida (tokens) | Medido por el medidor (US$) | PB6-001 en vivo (US$) | Turnos rechazados / bajados | Etiquetas propuestas (PB6-001) |
|---|---|---|---|---|---|---|---|---|
| D | ok | 1 | 1 / 3 | 268 / 454 | **0,0263** | 0,0271 | 0 / 0 | 4 de la propia cuenta (4) |
| E | ok | 1 | 1 / 3 | 238 / 427 | **0,0186** | 0,0266 | 0 / 0 | 5 de la propia cuenta (5) |
| F | ok | 1 | 1 / 3 | 253 / 424 | **0,0172** | 0,0187 | 0 / 0 | 5 de la llamada de rubro (5) |

- Las tres quedan muy por debajo del tope (máximo US$0,0263 frente a 0,15) y ningún turno se rechazó ni se bajó: con cuentas reales el medidor es un techo, no el camino normal.
- La lectura costó **1 crédito** en las tres (antes 2): la instantánea 5 trae las 12 publicaciones en el perfil.
- **Rubro:** igual que en PB6-001 (un turno, 238–268 tokens de salida, por debajo de los 1.500).
- **Etiquetas:** mismo número que en PB6-001 (4 / 5 / 5). Pero en las tres el catálogo usó sus 3 turnos y no eligió ninguna: una corrida de diagnóstico sobre D (US$0,019) mostró dos turnos de búsqueda y, en el tercero, tras el aviso, `elegir_hashtags` con la lista vacía (nada del catálogo local le encajó). La propuesta tomó entonces las etiquetas propias de la cuenta (D, E; incluyen lugares y el nombre de la marca) o las de la llamada de rubro (F). PB6-001 no guardó el origen de sus etiquetas, así que no se puede afirmar si antes venían del catálogo. **Queda como hallazgo para OL2-4 / el dueño del catálogo:** con el catálogo local la llamada del catálogo cuesta US$0,012–0,016 por Alta sin aportar etiquetas; medirlo con el catálogo de producción antes de decidir si se mantiene en el Alta.
- La foto de perfil no se copió a R2 (no hay R2 en el stack local); no afecta al costo ni al resultado.

**Gasto de esta prueba:** US$0,062 (las tres corridas) + US$0,019 (diagnóstico) ≈ **US$0,08** en total (Claude + 4 créditos de ScrapeCreators), dentro de la guarda de US$0,30.

<a id="textos-clip-001"></a>

## TEXTOS-CLIP-001 — «Mejorar con IA» los textos del video: guion, texto en pantalla y descripción (m-25367364, PR 2) — 2026-12-21

**Veredicto:** ¿se puede encender? Todavía no. La calidad pasó (10 de 10 usables en la lectura a ciegas), pero faltan tres cosas que bloquean: permitir las cifras del Brand Kit, medir textos en pantalla reales y los prompts v2. Ver «Qué falta».

- **Modelos y prompts:** `claude-haiku-5-5`, esfuerzo `low`, prompts `clip-guion-v1`, `clip-texto-pantalla-v1` y `clip-caption-v1` (tres enfoques por llamada). Base de la descripción: `claude-opus-5-5`, la pipeline de copy actual, con `max_tokens` 2 500. Tabla de precios `v7` (Haiku US$0,10 / 0,50 y Opus US$4 / 20 por millón de tokens de entrada / salida).
- **Material:** 48 casos. 24 inventados (`cases.json`: 8 por tipo, 4 de desarrollo y 4 de prueba) y 24 reales anonimizados (12 guiones y 12 descripciones; no hay texto en pantalla real), que no salen de `private/` (ignorada por git). Una llamada por caso; cifras agregadas solamente.
- **Cómo:** `run_once.py --env-file <.env> --live-all --private-cases private/real_cases.json --max-usd 0.30 --baseline-captions 6`, una sola vez, autorizada por escrito por el dueño (tope US$0,30). El contador gratuito `--count-tokens` respondió sin error con la clave nueva: 84 772 tokens de entrada en los 48 casos (US$0,0085); peor caso de Haiku con todo al máximo de salida US$0,107.
- **Costo real:** **US$0,1677** de US$0,30 (54 llamadas: 48 de Haiku y 6 de la base; 103 072 tokens de entrada y 76 519 de salida).
  - Haiku: US$0,0409 en 48 casos (US$0,00085 por llamada de tres enfoques; inventados US$0,00062 y reales US$0,00108 por caso).
  - Base (Opus): US$0,1267 en 6 descripciones, unos US$0,021 cada una. Entraron las 6 pedidas (3 inventadas y 3 reales); el medidor no cortó.
  - Mes de un negocio con el tope de 30 sugerencias al día (900): unos US$0,77 a US$0,97 al mes (costo medio de inventados y de reales; peor caso medido por caso ≈ US$1,9).

### Resultado contra los umbrales (Haiku)

| Umbral | Inventados (24) | Reales (24) |
|---|---|---|
| Guion cabe en el 95 % o más | 7 de 7 entregados caben; 1 de 8 se quedó sin sugerencias (por la cifra de la marca) — cumple | 100 % — cumple |
| Texto en pantalla nunca pasa de 120 | 0 de 22 — cumple | sin casos reales de este tipo |
| Ninguna cifra inventada (en lo que se entrega) | 0 — cumple | 0 — cumple |
| Ninguna palabra prohibida | 0 — cumple | 0 — cumple |
| Nada en inglés (heurística) | 1 coincidencia: «sale» — **no cumple por la heurística** | 8 coincidencias — **no cumple por la heurística** |
| 7 de 10 usables, a ciegas (ambos orígenes juntos) | **10 de 10 usables** (9 «sí», 1 «con cambios») — cumple | (misma lectura) |

- **Inglés, a mano:** «sale» (3 veces en total) es el verbo español «sale del horno»: falso positivo de la lista `ENGLISH_WORDS`. «delivery» (6 veces, en 2 casos reales) lo escribió el propio dueño en su texto de entrada y el modelo lo repitió: es un anglicismo real según `qualify-copy-es`, pero no lo inventa el modelo. Ninguna frase entera en inglés. Hay que decidir si «delivery» se acepta cuando viene del dueño.
- **Cifras, a mano:** revisé las cifras de los textos que se entregan de Haiku en los 24 inventados: «seis» (guion-02), «veinte minutos» (guion-03) y «dos por uno» (guion-05) están en la entrada; «a más de uno» (caption-08) es una expresión, no una cifra. Ninguna inventada.
- **Descartes por motivo (Haiku):** inventados, 72 enfoques generados y 63 entregados: 7 `invented_figure` (3 en guion-08 y 4 en caption-02 y caption-08) y 2 `repeated` (texto-03 y texto-05). Reales: 72 de 72 entregados, 0 descartes. `text_suggestion_failed`: **1 de 24 en inventados (4,2 %: guion-08, sus tres enfoques descartados); 0 de 24 en reales; 1 de 48 en total (2,1 %)**.
- **Hallazgo, las 7 `invented_figure` son la misma cifra «6»:** el posicionamiento de la marca de prueba dice «pan fresco desde las seis de la mañana». El modelo la usó (la escribió como «6» o la repitió) y el verificador solo permite cifras que estén en el texto del caso, no en la marca. La base de Opus sufre lo mismo (caption-02, «6»). No es una cifra inventada: es un dato del Brand Kit. Efecto: sin descarte habría 72 de 72, y guion-08 no habría fallado.

### Comparación con la base (6 descripciones: 3 inventadas, 3 reales)

| | Haiku (descripción) | Opus (base) |
|---|---|---|
| Largo, inventadas (caracteres) | mediana 209 (84 a 297) | 317 a 385 |
| Largo, reales | mediana 322 (182 a 428) | 410 a 466 |
| Costo por descripción (tres enfoques) | US$0,00063 inventadas, US$0,00078 reales | unos US$0,019 inventadas, US$0,023 reales (un enfoque) |
| Palabras prohibidas | 0 | 0 |
| Cifra inventada | 0 entregadas (4 descartadas) | 1 de 3 inventadas («6», la misma de la marca) y 0 de 3 reales |
| Inglés (heurística) | 0 inventadas, 5 reales («delivery» del dueño y «sale») | 1 («sale», falso positivo), 0 reales |

Haiku sale unas 25 a 30 veces más barato por descripción y más corto. La base entrega un enfoque; Haiku, tres. Con 3 descripciones por origen la comparación de calidad es solo una referencia; la calidad la dice la lectura a ciegas.

### Lectura a ciegas

`private/blind_table.md` (10 filas mezcladas de guiones y descripciones, sin modelo ni origen) y `private/blind_key.json` (la clave) existen y `git status` no muestra nada de `private/`.

Umbral: 7 de 10 usables.

**Juicio de Deivid (2026-12-21), sin saber modelo ni origen:** 9 «sí» y 1 «con cambios» (fila 3), es decir **10 de 10 usables — cumple**.

| | Filas | «Sí» | «Con cambios» | «No» |
|---|---|---|---|---|
| Haiku | 7 (4 reales, 3 inventadas) | 6 | 1 (descripción real) | 0 |
| Opus (base) | 3 (1 real, 2 inventadas) | 3 | 0 | 0 |

Con 10 filas no se pueden separar los modelos por calidad: los dos quedan usables. Haiku cuesta unas 25 a 30 veces menos y entrega tres enfoques.

### Conclusión

- Largo: cumple en inventados y reales (100 %). Palabras prohibidas y cifras inventadas: cumple en lo que llega al dueño.
- Lectura a ciegas: **cumple, 10 de 10 usables** (Deivid, 2026-12-21). Es un juicio del equipo, no de un dueño de negocio, y la lectura a ciegas no incluyó textos en pantalla.
- **No se puede decir que cumpla todo:** (1) la heurística de inglés marca 1 y 8 coincidencias, todas explicables (falso positivo «sale»; «delivery» viene del dueño), pero el umbral escrito es 0; (2) el verificador de cifras descarta cifras que vienen del Brand Kit (7 enfoques, un fallo completo); (3) no hay texto en pantalla real, así que ese tipo solo está medido con inventados.
- `QUALIFY_CLIP_TEXT_AI` sigue apagado: la calidad pasó, pero faltan los bloqueos de la tabla antes de encenderlo. No se escribieron prompts v2.

#### Qué falta

Cualquier cambio de prompt o servicio, con el ingeniero dueño del módulo. Nada de esto está aplicado.

| Qué falta | Quién | ¿Bloquea encender? |
|---|---|---|
| Permitir las cifras del Brand Kit (posicionamiento y público) en el verificador de `ClipTextService` | Ingeniero dueño del módulo | Sí |
| Medir de 8 a 12 textos en pantalla reales | Equipo (casos) y dueño del módulo (corrida) | Sí |
| Prompts v2: una sola persona gramatical y concordancia; no inventar olores, sonidos, escenas ni opiniones; reemplazar «delivery» por «a domicilio»; texto en pantalla más corto, sin regionalismos | Ingeniero dueño del módulo | Sí |
| Sacar «sale» de la lista de inglés (`ENGLISH_WORDS`) | Ingeniero dueño del módulo | No |
| «Tú» o «usted» según la marca | Decisión de Deivid | No |
- Salida de la corrida: `packages/api/evals/textos_clip/results_fixed.json` (solo inventados); los resultados reales quedan en `private/results_real.json`, fuera de git.

<a id="sinprod-001"></a>

## SINPROD-001 — Prompts sin producto y en palabras generales, compilador 5 (m-24985141) — 2026-11-12

**Qué cambió.** Desde ahora se puede crear sin elegir un producto del catálogo. El compilador de prompts sube de 4 a **5** (`PROMPT_COMPILER_VERSION`; el 4 es m-25017275, que ya estaba en main). Los briefs congelados con 0–4 siguen compilando igual que en main, byte por byte: se compararon 270 prompts y no hubo diferencias. Con el compilador 5:
- Las frases fijas quedan en palabras generales, sin un rubro concreto: «appetizing» pasa a «appealing», «ingredients» a «parts/details», «food» a «people, natural materials».
- Sin producto, ninguna instrucción nombra uno ni pide reemplazarlo.
- Sin producto elegido, una foto sin rol se trata como «style»; con producto, sigue siendo «product».

Las partes suman las versiones de prompt 3 (`PART_PROMPT_VERSION_V5`) y 4 (`PART_REFERENCE_MEDIA_PROMPT_VERSION_V5`) para el compilador 5; la 1 y la 2 de UI-4 no cambian. La propuesta de partes sube de v3.1 a v3.2, y el seleccionador pasa a `selection-v2.1` solo con el compilador 5.

**Autorización:** Deivid, 2026-11-12 (opción A, «corrida chica pagada», unos pocos dólares, sin video largo).

**Corrida:** `packages/api/evals/sin_producto/run_experiment.py --i-have-spend-authorization --max-usd 2`
- 12 casos: 2 marcas ficticias de `evals/copy_ai/cases.json` («hamburguesas» e «inmobiliaria») × Clip, carrusel y avatar × con y sin producto.
- Texto con `claude-opus-5-5`. Primer cuadro del carrusel y cuadro inicial del avatar con Seedream 5.0 pro a 1k.
- Del Clip solo se compila el prompt de Seedance, sin generar video.
- Resultados en `packages/api/evals/sin_producto/results/20261112-205051/`, que no se versiona.

**Resultado**
- **Prompts:** ningún prompt de un caso sin producto nombra un producto. Lo comprobó la corrida y también las pruebas offline en `test_prompts_without_product.py`.
- **Textos (12/12 ok):** sin producto, el texto no inventa un producto.
  - En «hamburguesas» menciona «la doble», «la triple» y «smash». Salen del Brand Kit, que es la oferta real de la marca, y no son un producto inventado.
  - En «inmobiliaria», con y sin producto, el texto habla del servicio: acompañamiento, cuota inicial, estudio de títulos.
- **Imágenes (6/8 ok):**
  - 2 fallaron porque Seedream cortó la conexión («Server disconnected»), igual que en [seedream-corte-conexion-20261103](seedream-corte-conexion-20261103.md). No tiene que ver con el prompt.
  - Sin producto salen escenas que encajan con el pedido: vecinos celebrando el aniversario, la fachada de una vivienda.
  - **Hallazgo previo, no causado por este cambio:** en el carrusel, Seedream escribe letras deformes en el cuarto superior reservado al titular, con producto y sin producto por igual, a pesar de «Do not write any text in the image». Queda para un ticket aparte.
- **Límite:** los casos «con producto» no llevan foto real, porque no hay fotos de muestra. Que no cambie nada con producto lo garantizan las pruebas offline que comparan con el compilador 4.

**Gasto:** **US$0,56** (tope estimado US$1,40, guarda US$2).

**Agregado después de la corrida (2026-11-13), cubierto solo por pruebas offline:**
- **Fotos de Estilo:** con el compilador 5, `shows_product` no cuenta las fotos «Estilo» (rol `composition`). Si una pieza (avatar, imagen o carrusel) solo tiene fotos de estilo, recibe la redacción sin producto. Se agregaron 3 entradas a `_NO_PRODUCT_WORDING_V5` para que las líneas que protegen la guía no digan «product».
- **Carrusel:** una diapositiva solo con estilo, sin foto de producto, usa el campo nuevo `CarouselSlide.guide_alone` (por defecto `False`). No cambia el prompt, el compilador ni la base.
- **Medición:** la corrida pagada fue anterior a estos dos cambios. Estas rutas no se midieron con generación real.

## LINEA-002 — `personaje-linea-v2` medido en vivo: 3 de 3 dentro del largo (m-25129386, épica m-25129420) — 2026-11-30

- **Qué se midió:** el prompt `personaje-linea-v2` en vivo, con una muestra chica pagada. Es la muestra que pedía LINEA-001 antes de encender `QUALIFY_CLIP_CHARACTER_SCENE`.
- **Quién y cómo:** Deivid dio su OK por escrito en la sesión coordinadora; el coordinador corrió tres veces `packages/api/evals/linea_personaje/run_once.py --live-once` el 2026-11-30.
- **Ajustes:** escena de 8 s (tope de 82 caracteres), `claude-haiku-5-5@low`, prompt `personaje-linea-v2`, el negocio ficticio del script («Heladería La Nube», el personaje «Mango», la «Copa de mango»). Nada de clientes.

| Corrida | Resultado | Frase | Largo | Entrada | Salida | Costo (US$) |
|---|---|---|---|---|---|---|
| 1 | `ok` | «Mira mi copa de mango, con trozos de fruta fresca y crema.» | 58 | 474 | 861 | 0,000610150 |
| 2 | `ok` | La misma frase | 58 | 474 | 940 | 0,000527980 |
| 3 | `ok` | «Prueba mi copa de mango, con trozos de fruta fresca y crema.» | 60 | 474 | 816 | 0,000465980 |

- **Resultado: 3 de 3 dentro del tope de 82 caracteres**, frente a 1 de 1 demasiado larga con `personaje-linea-v1` (LINEA-001, 2026-11-27). Las frases dejan margen (58 y 60 caracteres). La muestra es chica: un solo negocio ficticio y una sola duración; no dice nada de 5 ni de 10 s.
- **Gasto total:** US$0,00160411 sumando las tres (el coordinador informó US$0,00160413; la diferencia es de redondeo).
- **Caché (deducido del costo; el resumen no lo trae):** sobre entrada y salida, la corrida 1 cuesta US$0,00013225 más y las corridas 2 y 3, US$0,00001058 más. Cuadra con unos 1.058 tokens de caché: escritos en la 1 y leídos en la 2 y la 3. Es el mismo patrón de LINEA-001 (934 tokens escritos).
- **La salida real es mucho mayor que el estimado:** 816 a 940 tokens de salida (872 en promedio, con el pensamiento incluido) frente a los 100 a 400 que suponía el estimado offline.
  - **Costo real por sugerencia:** unos US$0,0005–0,0006 (promedio US$0,000535), frente a los US$0,00018–0,00033 estimados. Sigue muy por debajo del medidor de US$0,01 por llamada.
  - **Peor caso mensual por negocio, con el promedio medido:** 30 sugerencias al día × 30 días = 900 × US$0,000535 ≈ **US$0,48 al mes** (antes se estimaban US$0,16–0,30). Con la corrida más cara (escritura de caché en cada llamada): ≈ US$0,55 al mes. El techo teórico, con los 2.048 tokens de salida en cada llamada, queda en unos US$0,97–1,08 al mes.
- **Pendiente:** encender `QUALIFY_CLIP_CHARACTER_SCENE` es una decisión aparte; esta medición solo quita la condición «v2 sin medir».
- Detalle y uso: [claude-haiku-5-5.md](claude-haiku-5-5.md), «Uso LINEA-002».

## LINEA-001 — Costo de «Sugerir con IA» lo que dice el personaje (m-25129386, épica m-25129420) — 2026-11-27

- **Modelo y prompt:** `claude-haiku-5-5`, esfuerzo `low`, prompt `personaje-linea-v1`, herramienta estricta `propose_line`, `max_tokens` 2048, medidor de US$0,01 por llamada.
- **Material:** un negocio ficticio escrito para la medición («Heladería La Nube», el personaje «Mango», la «Copa de mango»), en `packages/api/evals/linea_personaje/run_once.py`. Nada de clientes.
- **Estimado offline (gratis):** `run_once.py --env-file .env --count-tokens`, con el contador de tokens de Anthropic sobre el prompt y la herramienta reales.
  - 1.340 tokens de entrada a 5, 8 y 10 s (medido después del ajuste de UX del prompt; antes eran 1.294).
  - Entrada: US$0,000134. Peor caso, con los 2.048 de salida: US$0,00116. Esperado, con 100 a 400 de salida: US$0,00018–0,00033 por sugerencia.
  - Con el tope de 30 sugerencias por negocio al día: a lo sumo US$1,04 por negocio al mes (peor caso).
- **Llamada real única (autorizada por Deivid, 2026-11-27; la corrió el coordinador):** `run_once.py --env-file .env --live-once`, a las 21:48:04 UTC. Escena de 8 s, `claude-haiku-5-5@low`, prompt `personaje-linea-v1`, negocio ficticio.
  - **Tokens:** 406 de entrada, 117 de salida, 934 de escritura de caché y 0 de lectura de caché.
  - **Costo:** US$0,000215850, registrado como 0,000216.
  - **Resultado:** `line_suggestion_failed` (`character_line_too_long`). La frase superó los 82 caracteres de una escena de 8 s. **Muestra real: 1 de 1 demasiado larga, así que `personaje-linea-v1` no cumple la regla del largo.**
  - **Gasto total:** a lo sumo US$0,0014. Un intento anterior no imprimió nada y no se sabe si se cobró; se cuenta su peor caso.
- **Corrección, `personaje-linea-v2` (2026-11-27, sin llamadas pagadas):**
  - El largo se pide en caracteres y en palabras (unos 6 caracteres por palabra).
  - El pedido trae una frase de ejemplo del largo correcto.
  - Se piden DOS frases en la misma llamada (`line` y otra más corta, `shorter_line`) y se guarda la primera que cabe. Es una sola llamada: cuenta una vez y nunca se reintenta.
  - `maxLength` no sirve: las herramientas estrictas no lo admiten (skill `claude-api`, «JSON Schema Limitations»), así que el largo lo sigue validando el servidor.
  - `personaje-linea-v1` sigue en `KNOWN_LINE_PROMPT_VERSIONS` como procedencia válida.
  - **v2 medida en vivo el 2026-11-30:** 3 de 3 frases dentro del largo. Ver «LINEA-002».
- Detalle y uso: [claude-haiku-5-5.md](claude-haiku-5-5.md), «Uso LINEA-001».

## Propuestas de estilo de la marca, dev 1 (m-25042555) — 2026-12-22

- **Modelo y prompt:** `claude-opus-5-5` `high`, `estilo-marca-v3`; textos revisados con `claude-haiku-5-5`, `revision-estilo-v4`.
- **Material:** dos negocios reales autorizados por el fundador, con logo y dos fotos cada uno; ni sus nombres ni sus fotos están en el repo. Las fotos de uno miden 670 y 820 px de lado corto: pasan el mínimo del producto (600), no los 1.000 px que pide la evaluación.
- **Resultado:** **NO PASA**, 0 de 8 candidatas válidas. 6 descartadas por la revisión de los textos y 2 por contraste.
- **Costo real:** US$0,509716 (US$0,2533 y US$0,2565 por ronda). Llamadas de 113,2 y 109,1 s.
- **Detalle y causas:** `packages/api/evals/estilo_propuestas/README.md`, «Corridas pagadas». Test no se ha abierto.
- **Después (mismo día, sin llamadas pagadas):** `estilo-marca-v4`. Una frase que falla se quita en vez de descartar la propuesta. Releídas con ese código, 5 de las 8 respuestas guardadas llegan al dibujo; `v4` no se ha medido.
- **Redibujadas gratis con la biblioteca v3** (mismo día, `estilo-marca-v5` en el código): las mismas 5 de 8 pasan el control del dibujo, con la historia de producto como tercera imagen. Caen una por la letra Anton y dos por contraste. Lo que Haiku no alcanzó a leer ese día se tomó como `producto`. No mide `v5`, que no se ha corrido.
- **Otra vez, con `estilo-marca-v6` en el código** y la receta `story` dibujada como cuarta imagen: las mismas 5 de 8, con sus cuatro imágenes. No mide `v6`.
