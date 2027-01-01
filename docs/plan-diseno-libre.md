# Plan — Diseño libre y elección de estilo en el módulo de imagen

`[FASE 1 APROBADA · 2026-12-26 por el fundador: decisiones 1, 2, 3 y 6 · fases 2 a 4 y decisiones 4 y 5 pendientes]`

Etiquetas: **[V]** verificado en el código o medido · **[S]** cálculo o fuente secundaria · **[H]** hipótesis.

## 1. Resumen en un minuto

- **Qué se probó.** Claude diseñó la pieza completa, vio su dibujo y lo corrigió. En Bianki ganó 10 de 10 al módulo de hoy y las 10 eran publicables. En Polette, sin piezas de referencia, elegiste un estilo entre 4 y publicarías las 5 piezas siguientes. **[V]** ([pruebas](modelos-generativos/pruebas.md#disenolibre-001))
- **Qué propongo.** Poner ese diseñador dentro de «Crear» para Bianki, con el mismo flujo, la misma aprobación y el módulo de hoy como respaldo. No hace falta otro proveedor, otra base de datos ni otro servidor.
- **Qué recibes primero.** La Fase 1: creas una imagen de Bianki en la app y sale con diseño libre. Lo demás se construye solo si esa fase pasa.
- **Cuánto cuesta.** Unos US$0,42 a 0,53 por imagen, con el texto de la publicación, contra 0,14 hoy. En un mes típico el margen baja de 74 % a 67–69 % en Básico (§5).
- **Lo que más me preocupa.** Las dos pruebas usaron buenas fotos y un solo juez. Faltan las fotos de celular y confirmar el dibujo en el servidor real; la prueba local ya pasó (§4).
- **Qué firmaste.** La Fase 1 en Bianki, tope de US$0,75 por pieza, Claude decide las posiciones y sin «Cambiar textos» por ahora (2026-12-26).

## 2. Qué cambia para el cliente

| Momento | Hoy | Con diseño libre |
|---|---|---|
| Pedir la imagen | Los mismos pasos | **Igual.** Ningún paso nuevo |
| Esperar | Aviso de espera | El aviso dice que tarda unos 3 minutos y que puede salir. El número es un cálculo: el tiempo de dibujo y de cola medido en local, más lo que tardó Opus en las pruebas anteriores. En el servidor real no se ha medido |
| Ver el resultado | Una plantilla llena | Un diseño hecho para esa pieza |
| Precio, horario, dirección | Los pone el sistema | **Igual** |
| Aprobar y publicar | Una persona | **Igual** |
| Cambiar una palabra | «Cambiar textos» | En la Fase 1 no aparece. «Otra versión» repite el mismo pedido y no deja decir qué cambiar: para corregir una frase se crea una publicación nueva con la frase escrita como se quiere. Vuelve en la Fase 3 |
| Si algo falla | Aviso o diseño más simple | Sale con el diseño de hoy y se le avisa |
| Marca nueva sin estilo (Fase 3) | 4 opciones hechas con plantillas | 4 piezas reales con su producto. Elige una |

**Cubre:** una imagen sola, en publicación 4:5 o historia 9:16, con foto del catálogo, foto propia o sin foto.

**No cubre:** carruseles, videos y Reels, presentador, figuritas, plantillas de datos (como los menús) ni otros tamaños. Siguen como hoy. Tampoco crea escenas nuevas: si el cliente describe un lugar o pide un fondo generado, usa el camino de hoy.

## 3. Cómo funciona

```
Pedido y texto de la publicación (como hoy)
   ↓
Claude recibe: pedido + estilo de la marca + pieza de ejemplo + foto + logo
   ↓
Claude escribe el diseño. Donde va un dato pone una clave: {{precio}}
   ↓
El sistema limpia el diseño, pone los datos reales y lo dibuja
   ↓
Claude mira el dibujo y corrige, hasta 3 veces
   ↓
El sistema revisa textos y datos → una persona aprueba
        (si falla: el camino de hoy, con sus plantillas)
```

- **El estilo es una guía.** Se usan los colores, las letras y el tono del estilo activo, y una o más piezas de ejemplo. Ya no se usan sus cajas.
- **El ejemplo enseña el aspecto, no las palabras.** En la prueba copió «El sabor nos une» del volante **[V]**. El revisor de textos debe frenar esas frases.
- **Un dato no lo escribe el modelo.** Una cifra escrita a mano se rechaza. El programa de prueba no detecta cifras en palabras («dos por uno») ni promesas: esa parte hay que agregarla.
- **El precio pedido tiene que verse.** No basta con que la clave exista: se mide que quede entero, visible y dentro de la zona segura.
- **La foto no se genera de nuevo.** Se usa la del cliente. Así se evita la segunda foto pagada que apareció en 8 de 10 piezas.
- **No se dibujan productos de marca.** Un producto, envase o marca de otra empresa solo se ve si sale de una foto recibida. Si el pedido nombra uno sin foto (una bebida, un postre), no se dibuja: si se menciona es solo con texto y sin contradecir lo que muestra la foto. Se le pide a Claude desde `diseno-libre-v3`; el código no lo comprueba. Desde `diseno-libre-v5`, las formas y el SVG sí pueden ilustrar una escena alrededor del producto que cuente la idea, nunca fabricar productos, envases ni marcas. Con v5 se probaron el pedido 02, tres veces ([DISENOLIBRE-007](modelos-generativos/pruebas.md#disenolibre-007)), y el 04 y el 05, una vez ([DISENOLIBRE-008](modelos-generativos/pruebas.md#disenolibre-008)), sin ningún producto dibujado. Con v6 ya corrieron los 10 pedidos de Bianki, sin ningún producto dibujado (DISENOLIBRE-[009](modelos-generativos/pruebas.md#disenolibre-009), [010](modelos-generativos/pruebas.md#disenolibre-010) y [011](modelos-generativos/pruebas.md#disenolibre-011)). No se dibujó ninguno en seis pedidos con v3 ([DISENOLIBRE-005](modelos-generativos/pruebas.md#disenolibre-005)) ni en cuatro con `diseno-libre-v4` ([DISENOLIBRE-006](modelos-generativos/pruebas.md#disenolibre-006)), no en producción. **Caso abierto:** con Coca-Cola en el pedido y otras botellas en la foto, a veces la pieza saca las botellas: con v4, la del 05 (y escribió «+ Coca-Cola»); con v5, la del 04 (sin nombrarla); con v6, una de tres del 05 (sin nombrarla), y la del 04 las conservó.
- **Nada tapa el producto y su fondo liso no asoma.** El de la foto no se deforma ni cambia de color, y no lleva encima, ni sobre la marca de su envase, texto, fajas, etiquetas ni formas. Desde `diseno-libre-v4`, el fondo liso de la foto (negro, blanco) se quita siguiendo su contorno, sin cortar el producto ni dejar borde, banda o círculo. También se le pide a Claude, sin comprobación del código. El fondo negro no quedó a la vista en los cuatro pedidos probados con v4, ni en el 02, el 04 y el 05 con v5. Con v6 tampoco del 01 al 06 ([DISENOLIBRE-009](modelos-generativos/pruebas.md#disenolibre-009) y [011](modelos-generativos/pruebas.md#disenolibre-011)), aunque al ampliar quedan filos finos en algunas piezas. Con una foto de fondo de escena se probó una vez, el 07 con v6: quitó toda la mesa de madera sin cortar el producto ([DISENOLIBRE-010](modelos-generativos/pruebas.md#disenolibre-010)). En producción no se ha probado.
- **Si el producto trae una división, la composición la continúa.** Con dos mitades o dos sabores, la línea donde el fondo cambia de color cae sobre esa división, con su misma inclinación. Se le pide a Claude desde `diseno-libre-v6`, la versión actual, en producción desde el PR #1359 (m-25463199), donde no se ha revisado ninguna pieza hecha con ella; el código no lo comprueba. La división solo se ha probado con el pedido 05, tres veces: las tres partieron el fondo sobre la unión de la carne y el pollo ([DISENOLIBRE-009](modelos-generativos/pruebas.md#disenolibre-009)) y al fundador le sirven (2027-01-01). En el 07, cuyo producto no trae división, no se forzó ninguna ([DISENOLIBRE-010](modelos-generativos/pruebas.md#disenolibre-010)).

## 4. Fases

Tamaño relativo: S chico, M mediano, L grande. Una fase no empieza si la anterior no pasa.

### Fase 1 — Bianki lo usa en la app (M)

**Primero, una prueba sin costo de IA (S).** Volver a dibujar los diseños ya guardados con el servicio de dibujo de producción, en local y con su límite de memoria. **Sigue** si se ven igual a simple vista, si el pico no pasa de 768 MB (la mitad del límite) y si cada dibujo tarda menos de 10 s. **Para** si no: se vuelve a la tabla de opciones del §8.2.

**Resultado (2026-12-26): PASA.** **[V]** 20 diseños guardados (16 en 4:5 y 4 en 9:16), con la imagen
Docker de producción construida en local (Linux arm64), 1.536 MB, uno a la vez y sin red.

- Pico de memoria: 637 MB (límite 768).
- Dibujo más lento, con el servicio ya caliente: 2,38 s (límite 10).
- Los 20 se ven igual; al repetirlos salen idénticos píxel a píxel. Un título
  (`polette-minimalista`) salió un poco más ancho.
- Un diseño hecho para agotar la memoria podía tumbar el servicio. Arreglado para esta plantilla:
  el sistema cierra primero Chrome, y el diseño siguiente se dibuja.
- Producción usa la misma arquitectura (arm64). Falta verlo en el servidor real; en x86, que usa CI, no se probó.

**Se entrega:**

1. El diseñador dentro de la creación de una imagen, solo para los negocios de una lista. Empieza con Bianki.
2. Una plantilla de dibujo que recibe el diseño ya limpio.
3. Las revisiones de datos, precio visible y textos.
4. El ejemplo: la foto que marques como «Estilo» en el pedido. Si no marcas ninguna, el volante rojo, cargado una vez por el equipo.
5. El respaldo, con su aviso, y el costo de cada pieza en el registro de gasto.
6. El aviso de «dirección anterior» leído del dato guardado, sin la falsa alarma.

**Se mide:** cuántas publicarías, datos malos, costo, tiempo, veces que usó el respaldo y memoria.

**Pasa si,** en las primeras 10 piezas reales de Bianki: publicarías 8 o más; ningún dato malo llega a tu pantalla de aprobación; a lo sumo 1 usa el respaldo; y el promedio no pasa de US$0,60.

**Se detiene si** aparece un dato inventado, o si publicarías menos de 6. Con 6 o 7 se corrige una vez y se repite.

**Volver atrás:** sacar a Bianki de `QUALIFY_FREE_DESIGN` y recrear el contenedor. Las piezas hechas siguen ahí. No hace falta desplegar código.

**Prueba en local antes de encender (2026-12-27): publicarías 3 de 3.** Tres piezas de Bianki hechas con el código de la app
([DISENOLIBRE-003](modelos-generativos/pruebas.md#disenolibre-003)): US$0,459 y 216 s de media, datos correctos. No fue a ciegas, hubo un solo juez
y nada se publicó, así que no cuentan para las 10 de arriba. Encontró tres fallos: dos corregidos, y «LAS DOS» se sigue devolviendo (§8.6).

**Las 10 piezas en producción (2026-12-30): no pasa.** Publicarías 7 de 10, dos cayeron al módulo de antes y la 04 llevaba una etiqueta de refresco inventada
([DISENOLIBRE-004](modelos-generativos/pruebas.md#disenolibre-004)): US$0,554 y 288,5 s de media. Toca corregir una vez y repetir.

La corrección quedó escrita como `diseno-libre-4`: los renglones de un titular partido solo se juntan cuando son las palabras de una frase de los datos guardados, en su orden, con una única excepción, «estamos aquí» con la dirección a la vista.
Se comprobó sin conexión, con respuestas guardadas; la prueba pagada no se repitió.

### Fase 2 — Fotos de celular (S, prueba sin construir pantalla)

Va antes de las 4 opciones porque puede cambiar o cancelar lo que sigue.

**Se entrega:** la misma prueba de Polette con 2 negocios y fotos comunes de celular: 4 estilos y 3 piezas del elegido, cada uno. Costo calculado: 2 × (1,41 + 3 × 0,50) = **US$5,82**, con tope de US$8.

**Se mide:** lo mismo, con un juez más, que no seas tú ni haya visto los diseños.

**Pasa si** en cada negocio les gusta al menos 1 de 4 estilos, publicarían 5 de las 6 piezas en total y no hay ningún dato malo. **Si no pasa,** el diseño libre queda para marcas con buenas fotos y se decide qué foto mínima pedir.

**Volver atrás:** no aplica. No toca producción.

### Fase 3 — Elegir entre 4 estilos (M)

**Se entrega:** la pantalla «¿Cómo se vería tu marca?», que ya existe, con 4 piezas reales hechas con el producto del cliente. La elegida queda como estilo activo y como ejemplo. Además, «Cambiar textos» en las piezas de diseño libre: cambiar una palabra vuelve a dibujar sin pagar otro diseño.

**Se mide:** cuántas marcas eligen una de las 4 primeras, cuántas piden otra ronda, costo y tiempo.

**Pasa si** Polette elige en la app, 4 de sus 5 piezas siguientes son publicables y la ronda no pasa del tope que firmes.

**Volver atrás:** el mismo interruptor vuelve a las opciones de hoy. El estilo anterior se recupera con una activación, como ya funciona.

### Fase 4 — Abrir a clientes nuevos (S)

**Se entrega:** la lista crece de a pocos negocios. Antes se decide cuántas creaciones descuenta una imagen (decisión 5).

**Se mide:** costo real por cliente, espera en la cola con varios negocios a la vez y piezas descartadas.

**Pasa si** en 30 días el costo por pieza sigue bajo US$0,60, el 80 % de las piezas se aprueba y ninguna espera pasa de 10 minutos.

**Volver atrás:** quitar un negocio de la lista, o apagar todo.

### Después, sin compromiso

- **Aprender de lo que apruebas y rechazas.** No es casi gratis: hay que decidir qué motivo cuenta, para no aprender de un rechazo por precio. Mientras tanto se guarda la decisión, como hoy.
- **Carruseles.** Necesitan que varias imágenes se vean como una serie y no se han probado.

## 5. Costo

### 5.1 Por imagen

| | Diseño | Texto de la publicación | Total |
|---|---:|---:|---:|
| Hoy, medido en Bianki | incluido | incluido | **0,143** [V] |
| Diseño libre, prueba 1 | 0,394 [V] | ≈ 0,03 [S] | **≈ 0,42** |
| Diseño libre, prueba 2 | 0,504 [V] | ≈ 0,03 [S] | **≈ 0,53** |

Los US$0,39 y 0,50 de las pruebas **no incluían** escribir el texto de la publicación; la cifra de hoy sí. Por eso sumo 0,03, medido en octubre (0,028 a 0,033). Una pieza puede llegar al tope de 0,75; si además usa el respaldo, cuesta cerca de 0,89.

### 5.2 Por cliente y mes, en dólares

Supuestos **[H]**: mes típico de Básico con 10 imágenes y 3 versiones, por 2 en Plus y por 4 en Pro. Mes máximo: todo el cupo en imágenes, si cada una sigue descontando 1 creación. Los carruseles no cambian.

| Costo de las imágenes | Básico (79) | Plus (149) | Pro (279) |
|---|---:|---:|---:|
| **Típico**, imágenes al mes | 13 | 26 | 52 |
| Hoy (0,143) | 1,86 | 3,72 | 7,44 |
| Diseño libre (0,42) | 5,46 | 10,92 | 21,84 |
| Diseño libre (0,53) | 6,89 | 13,78 | 27,56 |
| **Máximo**, imágenes al mes | 30 | 60 | 120 |
| Hoy (0,143) | 4,29 | 8,58 | 17,16 |
| Diseño libre (0,42) | 12,60 | 25,20 | 50,40 |
| Diseño libre (0,53) | 15,90 | 31,80 | 63,60 |

### 5.3 Margen sobre generación, a precio completo

| | Básico | Plus | Pro |
|---|---:|---:|---:|
| Mes típico, hoy | 74 % | 72 % | 70 % |
| Mes típico, 0,42 / 0,53 | **69 / 67 %** | **67 / 65 %** | **65 / 63 %** |
| Peor caso, hoy | 31 % | 26 % | 21 % |
| Peor caso, 0,42 / 0,53 | **20 / 16 %** | **15 / 11 %** | **10 / 5 %** |

**Cómo salió.** Parto de los costos de [precios-planes-qualify.md](precios-planes-qualify.md): 20 / 40 / 80 típico y 55 / 110 / 220 peor caso. Quito la imagen que ya traían (0,07 en el típico, 0,15 en el peor) y pongo la nueva. Ejemplo, Básico típico: 20 − 13 × 0,07 + 13 × 0,42 = 24,55; 1 − 24,55 / 79 = 69 %. El «hoy» difiere un punto del documento de precios porque la imagen cuesta 0,143 y no 0,07.

- **Primer mes a mitad de precio, típico:** Básico pasa de 47 % a 38 / 34 %; Plus, de 44 % a 34 / 30 %; Pro, de 40 % a 30 / 26 %. El peor caso ya perdía plata y perdería más.
- **Las 4 opciones de estilo:** US$1,41 una vez **[V]**: 1,8 % del precio de un mes en Básico, 0,9 % en Plus y 0,5 % en Pro. Las 3 rondas gratis de hoy costarían 4,23.
- **Paquete de 20 creaciones (US$12):** si se usa todo en imágenes, cuesta 8,40 a 10,60 y el margen queda en 30 / 12 %.
- Nadie paga todavía y los costos de los planes son estimados **[H]**. Bianki y Polette no pagan: ahí es gasto nuestro.

### 5.4 Por medir, no ahorros

Menos revisiones · un modelo más barato para revisar · reutilizar en caché las instrucciones y el ejemplo · imágenes de entrada más chicas. Ninguno está medido con diseño libre. La Fase 1 guarda el costo por llamada; cada cambio se prueba después contra las mismas piezas.

## 6. Riesgos y lo que no se ha probado

| Riesgo | Estado | Qué se hace |
|---|---|---|
| Fotos comunes de celular | No probado | Fase 2, antes de abrir |
| El servidor dibuja distinto o usa más memoria | Probado en local (Linux arm64): pasa **[V]**. Falta el servidor real | Hecho: prueba inicial de la Fase 1 (§4) |
| Dato falso en palabras, o frase copiada del ejemplo | Pasó con frases **[V]** | Revisor de textos y tu aprobación |
| La foto no coincide con el texto (Coca-Cola y Pepsi) | Pasó **[V]** | Si Claude lo anota, el dueño lo lee antes de aprobar (§8.6). Ninguna revisión propia lo busca |
| Un diseño lento frena a otros negocios | Seguro si se copia la prueba tal cual **[V]** | Una llamada por turno (§8.3) |
| Código dañino dentro del diseño | Poco probable, impacto alto | Tres barreras (§8.2) |
| Piezas parecidas o repetidas con los meses | No probado | Mirar las 10 primeras juntas |
| Un solo juez, que es el dueño | Límite de las dos pruebas | Un segundo juez en la Fase 2 |

El código ya tuvo una revisión independiente. Encontró tres huecos en el filtro: archivos externos,
claves sin reemplazar y cifras escritas por el modelo. Se corrigen antes de producción. Por eso, las
cero cifras inventadas de las pruebas fueron un resultado del filtro, no una garantía. Ticket:
m-25418712.

## 7. Decisiones del fundador

| # | Decisión | Recomendación | ¿Se puede deshacer? |
|---|---|---|---|
| 1 | ¿Empezamos la Fase 1 con Bianki? | **Sí.** Es lo mínimo que pone el resultado en tus manos | Sí, con el interruptor |
| 2 | ¿Tope por pieza? | **US$0,75**, como en la prueba. Una de las 19 piezas lo tocó | Sí |
| 3 | ¿Dejamos que Claude ponga cada elemento donde quiera? Hoy el ADR 52 firmado lo rechaza | **Sí, solo en diseño libre.** Las plantillas siguen con la regla. Se escribe como enmienda | Sí |
| 4 | Antes de la Fase 3: ¿tope por ronda de 4 estilos y cuántas gratis? Hoy: US$0,50 y 3 rondas | **US$2,00 y 1 gratis.** Las demás se deciden con datos | Sí |
| 5 | Antes de la Fase 4: ¿cuántas creaciones descuenta una imagen? La regla firmada daría 3 a 5, y 30 creaciones serían 6 a 10 imágenes | **Mantener 1 hasta tener un mes de datos reales.** Asumimos el costo del §5 con pocos clientes | Difícil después de vender |
| 6 | ¿«Cambiar textos» puede esperar a la Fase 3? | **Sí.** Construirlo antes demora lo que quieres ver | Sí |

## 8. Anexo técnico

`C/` = `packages/api/src/qualify_api/creative/`; `IP/` = `C/image_pipeline/`. Líneas leídas en `7cf812328`.

### 8.1 Dónde se conecta y qué se reutiliza

| Pieza | Evidencia | Uso |
|---|---|---|
| Camino de hoy | `IP/compose.py:172` decide el estilo, `:183` paga la foto, `:184` dibuja con el estilo; después `run_layer_stage` y `compose_slides` | El diseño libre entra **antes de `:172`** y devuelve la misma `MediaWrite` |
| «Usar mi foto» | `IP/own_photo.py:113` y `:125` | El mismo punto |
| Qué piezas lo toman | `IP/style_run.py:309` (`_takes_style`) | La misma regla: una imagen, sin carrusel ni Reel |
| Estilo activo | `brand_style_active` y `brand_style_versions` (`C/brand_style_models.py:76`, `:129`) | Se leen colores, letras y tono |
| Ejemplo del pedido | «Estilo» se guarda como `composition` (`Qualify/creative_state.py:1164`) | Sin guardar nada nuevo |
| Ejemplo fijo de la marca | `brand_style_asset_refs` acepta Galería o catálogo (`C/brand_style_models.py:141`) | El volante entra a la Galería y una versión nueva lo nombra |
| Letras | 44 familias empaquetadas (`packages/render/templates/brand_still/fonts.bundle.json`), con Unbounded y Archivo | Sin descargas al dibujar |
| Guardar la pieza | `piece_layers` (0163, 0208): `spec` es un objeto y `layout_id` un nombre libre | `layout_id = 'diseno_libre'`; en `spec`, diseño limpio, claves con sus valores y huellas de archivos. **No veo una migración necesaria en la Fase 1** |
| Interruptor | `C/brand_style_switch.py` | `QUALIFY_FREE_DESIGN`: vacío o mal escrito, apagado |

**Fase 3.** Sirven las tablas de rondas, versiones y activaciones, y la pantalla `/brand/kit/estilo`. Cambia el trabajo: hoy es una llamada por ronda (`C/brand_style_round_ai.py`) y aquí son unas 13. Hace falta una migración: `schema_version` solo admite `v1` y `ported_v0` (`0201_brand_style_tables.py:172`). También cambian el modelo y el tope (`C/brand_style_rounds.py:58`, `:120`).

### 8.2 Dibujar en producción

El servicio `render` ya trae Chrome, no recibe secretos y dibuja de a uno, con 1.536 MB (`deploy/docker-compose.prod.yml:820-845`). Pero abre Chrome **sin su aislamiento interno** (`--no-sandbox`, en `@remotion/renderer` 4.0.549, `open-browser.js:158`), comparte red con Postgres y Redis, y guarda archivos de varios negocios. Por eso el diseño nunca debe ejecutar código.

| Opción | A favor | En contra |
|---|---|---|
| **A. Plantilla nueva de Remotion con el diseño en un marco aislado (recomendada)** | Reusa cola, archivos, letras y límite. Remotion sigue siendo el único que dibuja | Prueba inicial pasada (§4): 20 diseños se ven igual. Falta el servidor real |
| B. Ruta que abre Chrome directo | Más parecida a la prueba | Otro camino que mantener y otro proceso en la misma memoria |
| C. Contenedor aparte, sin red | Mejor aislamiento | Puede dibujar a la vez que `render`, en un servidor de 4 GB |
| D. Proveedor de capturas | No usa memoria nuestra | Proveedor nuevo, costo, y datos de clientes que salen |

**Barreras de A:** (1) Python reescribe el diseño con la lista permitida de `build_page` (`packages/api/evals/diseno_libre/run.py:156-275`): sin scripts, eventos ni enlaces externos; (2) el servicio lo verifica otra vez y lo rechaza si algo sobra; (3) el marco lleva `sandbox` sin permiso de scripts y una política que bloquea la red. Las fotos van por `/assets` y no dentro del texto, porque el pedido admite 5 MB (`packages/render/server/config.mjs:37`). C y D exigen tu decisión; A no agrega nada nuevo a la operación.

### 8.3 Cola, plata y fallas

- **Una llamada o un dibujo por turno.** El trabajador prepara las piezas una tras otra dentro de su ciclo (`C/worker/runner.py:421`, `C/worker/pipeline.py`). Un diseño de 81 a 183 s seguidos frenaría a todos. Cada llamada, y cada dibujo con sus dos medidas del precio, se guarda como un paso, se suelta la pieza y sigue en la vuelta siguiente, con el patrón de `RenderWait`. El freno máximo es una llamada (240 s) o un dibujo (180 s), y los dos caben, con su guardado, en los 300 s que espera el trabajador al detenerse.
- **Servicio de dibujo caído u ocupado.** No es un error del diseño: la pieza espera hasta 10 minutos con un reloj propio de cada dibujo (`IP/free_steps.py`), sin otra ronda pagada. Un error 500 del servicio se espera igual, con el mismo reloj. Solo es error del diseño si el servicio lo empezó y pasó de 45 s. Agotada la espera, se usa el último dibujo bueno; si no hay, el respaldo.
- **Precio que se lee.** Se mide en el dibujo: 28 px de alto, contraste de 3 a 1, derecho y sin otra cifra pegada. La distancia mínima a otra cifra depende del lado: 1,2 veces el alto de los números a la derecha, donde irían los centavos (también si está más arriba o más abajo, hasta medio número); 0,8 a la izquierda, y 0,2 si entre los dos está el símbolo del precio («Combo 2: $ 22.000») o una palabra («$ 22.000 x 2»). Una unidad después de la cifra («$ 22.000 · 300 g») ayuda menos, porque llega cuando ya se leyó «$ 22.000 50»: si la cifra está a la altura del precio, el límite es 0,5, o 0,7 cuando es tan grande como él; más arriba o más abajo, como unos centavos, sigue en 1,2. Una palabra cuenta solo si está en el mismo renglón y se ve: el servicio dice dónde está y de qué color es, y `free_still.py` busca esa tinta en el dibujo, sin dibujar otra vez. En la duda no cuenta, y el diseño se devuelve. A Claude se le pide un margen de 64 px y se rechaza con menos de 40; arriba y abajo de una historia siguen los límites de Instagram.
- **Dos datos que se leen como uno.** También se mide en el dibujo, haya o no precio: dos cifras de textos distintos, en el mismo renglón y a menos de medio número de distancia, se devuelven como error («10» y «50» que se leen «1050»). No cuentan si entre las dos se ve una palabra o una «x» («2 x 1»), que mida tres décimas de la cifra o 28 px. Los números de un mismo texto no se comparan entre sí: un horario, un teléfono, una fecha o una dirección pasan.
- **Límites conocidos del precio, sin arreglo por ahora.** Pasa un precio que se ve, pero deformado a propósito: letras encimadas con `letter-spacing` extremo, aplastado con `scaleX`, inclinado con `skew` o con muchas sombras encima. Se rechaza uno que sí se lee: números blancos con borde oscuro sobre fondo blanco, porque la medida ignora el borde. Lo primero lo frena quien aprueba la pieza; lo segundo cuesta una ronda más.
- **Diseños buenos que se devuelven.** Cuestan una ronda. Un dato con su unidad a menos de medio número del precio («$ 22.000 300 g» con 24 px entre los dos), y una palabra que separa pero está pintada con un degradado, con un color de acento claro, semitransparente, escrita en `oklch` o sobre una foto del mismo color.
- **Límites conocidos de las cifras juntas, sin arreglo por ahora.** Pasan un círculo dibujado en SVG como punto entre dos cifras («10.50»), «10», «:» y «50» en tres cajas, y dos cifras en vertical o giradas 90°. También puede pasar una palabra que no se ve y además se monta sobre una cifra de su mismo color: en la prueba pasó desde unos 45 px de distancia entre las dos cifras, algo muy poco probable por accidente. Los frena quien aprueba la pieza.
- **Moneda junto a una cifra que no es el precio.** Se devuelve, salvo que el dueño haya escrito esa cifra con esa moneda («ahorra 5.000 pesos»). Límites: pasa si hay otra palabra en medio («50 en pesos») o si el dueño escribió el mismo número como dinero y como otra cosa. Se devuelve de más «20 pesos» si el dueño escribió «$ 20», y «ves» junto a una cifra, que se lee como VES.
- **Al cambiar lo que se acuerda con el servicio de dibujo.** Si un despliegue cambia ese acuerdo (`packages/render/CONTRACT.md`, `free_still`) con el interruptor encendido, se apaga para ese despliegue y se enciende al terminar. Mientras conviven las dos versiones, los diseños no se pueden revisar y gastan rondas.
- **Nunca pagar dos veces.** Cada paso guarda su respuesta antes de seguir (`IP/layer_run.py:448`, `IP/style_run.py:856`). Los pasos nuevos usan números propios, fuera de −100 a −102, −110 y los de texto.
- **Reserva.** Antes de cada llamada se aparta el peor costo y después se ajusta al real, como en la prueba. Al llegar al tope se usa el último dibujo que pasó las revisiones; si no hay, el respaldo.
- **Presupuesto aparte.** El respaldo resta lo ya gastado de sus topes de US$0,12 y 0,25 (`IP/style_run.py:167`, `:867`; `IP/layer.py:120`). Si se le pasa el gasto del diseño libre, el respaldo no tendría saldo. Se suma al costo de la pieza, no a esos topes.
- **Base de datos.** Ninguna transacción abierta durante una llamada o un dibujo. Todo por `tenant_session`; fotos, logo y ejemplo se leen con el negocio y la marca del borrador.
- **Cancelar.** Como hoy: se puede mientras espera, no cuando ya empezó (`C/queue_visibility.py:646`).
- **Otra versión.** Si falla en una pieza que ya tiene diseño libre, se conserva la que el dueño ve, como `_kept` (`IP/style_run.py:499`). El respaldo es solo para piezas nuevas.
- **Procedencia.** Modelo, prompt, versión del proceso, tabla de precios, versión del estilo, huellas del ejemplo y de las fotos, y costo de cada llamada. Con el interruptor encendido, cada pieza guarda además qué camino tomó y por qué (`free_design_path`), también en el registro.

### 8.4 Revisiones: qué sirve y qué no

| Revisión de hoy | ¿Sirve? |
|---|---|
| Afirmaciones sin respaldo (`IP/style_check.py:1190`, `:1225`) | **Sí**, sobre todo texto visible. Hay que medirla con estos textos |
| Precio obligatorio (`IP/compose_run.py:857`) | La regla sí; el código mira `price_ref`. Se agrega medir que se vea |
| Precio cambiado (`printed_price`, `business_info/stale.py`) | **Sí**, si se guardan el producto y el precio impreso |
| Horario o dirección cambiados (`business_info/stale.py:104`) | **Hay que enseñarle el formato.** Si no, calla: no avisaría de un dato viejo |
| Medidas de las cajas de la receta | No aplica |
| «Cambiar textos» (`IP/text_edit.py:455`) | No reconoce el diseño y no ofrece el botón. No rompe la pantalla |

**Las dos fallas conocidas:**

- **Falsa «dirección anterior».** `with_its_word` agrega «Estamos en » (`IP/style_text_rules.py:655-665`) y `outdated_kinds` compara texto exacto (`business_info/stale.py:75-101`). El diseño libre guarda el dato solo, así que **no la hereda**. Sigue en las piezas de hoy y en el respaldo: merece un arreglo propio y chico.
- **Segunda foto pagada.** 8 de 10 borradores, motivo `base_has_invented_text`; causa sin probar. El diseño libre no pide esa foto, así que **no aplica**. Sigue en el respaldo y en los carruseles.

### 8.5 Choques con lo ya firmado

1. **ADR 52 §2.2 y §6** (`adr-52-estilo-de-marca-versionado.md:171`, `:1111`): las posiciones son del equipo. La opción libre se rechazó por costo, tiempo y seguridad, no por calidad. → Decisión 3.
2. **ADR 52, F6 y F7** (`:34-35`): 3 rondas gratis, Opus 5.5 y US$0,50. La ronda nueva costó 1,41 con Opus 5.6. → Decisión 4.
3. **D2 del [modelo de cobro](modelo-cobro-generacion.md):** 1 creación = hasta US$0,15. → Decisión 5.

La opción A mantiene la regla de Remotion como único que dibuja. Si se firma, esto queda como enmienda al ADR 52.

### 8.6 Los tres fallos de DISENOLIBRE-003

Dos se corrigieron el 2026-12-27 y el de «LAS DOS» queda como estaba. Se hizo con respuestas guardadas y clientes simulados, sin llamadas pagadas. Con ese cambio el prompt siguió siendo `diseno-libre-v2` y la versión del proceso pasó a `diseno-libre-3`.

| Fallo | Causa | Arreglo |
|---|---|---|
| Encendido, no haría ninguna pieza | El tiempo de espera era de `httpx` y la librería de Claude solo acepta el suyo | Se usa el tipo que ella publica, con los mismos cuatro tiempos (`IP/free_run.py`, `call_timeout`). Una prueba crea el cliente real y envía por una red simulada |
| Devolvía «LAS DOS», que el pedido apoya | Una regla de código, no Haiku: tomaba lo que sigue a «para» («para el que quiere probar las dos carnes») como una condición que faltaba | Ninguno: **se sigue devolviendo**. Se probó una excepción y se quitó (abajo) |
| El aviso de Claude no llegaba al dueño | Quedaba en la respuesta guardada | Se lee de ahí y sale con los avisos de la pieza (`IP/free_note.py`), en «Crear», en la publicación y en el planificador, mientras la versión en uso espera decisión. Al mirar una versión anterior no sale. Informa y no frena la aprobación |

**Por qué «LAS DOS» se sigue devolviendo.** Se escribió una excepción para las cantidades que el dueño ya dio y se fue cerrando en tres revisiones, hasta aceptar solo «carnes» en pocas formas fijas. Todas las versiones dejaban pasar alguna oferta falsa. La última: «Hamburguesa», «LAS DOS» y el precio se lee como dos hamburguesas por ese precio, aunque el dueño hablara de las carnes. También fallaba con «Pechuga de pollo» y «Docena mixta». Por eso se quitó entera y las reglas son las de antes.

**Lo que cuesta:** una ronda de corrección, y a veces un titular más flojo. En la prueba, Claude cambió «LAS DOS» por el nombre del producto. Una oferta falsa sale más cara: les llega a los clientes del negocio.

**Qué es un aviso para el dueño.** Solo el párrafo que empieza diciendo que algo se confirma con el cliente o antes de publicar («Por confirmar con el cliente:»). «Para revisar:» a secas no lo es, y «nada» o «todo coincide» es que no hay aviso.

- **De qué respuesta sale:** de la que diseñó la imagen final, o de una posterior que aprueba esa misma imagen. Nunca de la de otro diseño.
- **Nadie reescribe a Claude:** el párrafo sale entero, con los datos en lugar de sus claves, o no sale. Si pasa de 360 caracteres, es una lista, trae enlaces, código o palabras técnicas, menciona al «cliente» o da una orden («envíame otra foto»), el dueño lee un texto fijo: «La IA encontró algo por confirmar en esta imagen. Compara los productos, las marcas y las cantidades con lo que vendes.»
- **Si después del párrafo sigue algo más**, sale ese mismo texto fijo: puede ser parte del aviso, o contradecirlo. Solo pueden seguir el documento, la palabra que aprueba u otro aviso.
- **Cada pantalla cierra con su propio botón:** «Hacer otra versión de esta» en «Crear», «Descartar» en la publicación y «No la quiero» en el planificador.

**Sin probar:**

- Con qué frecuencia Claude escribe ese aviso y con esas palabras. Lo hizo en las 4 respuestas del único pedido que lo necesitaba, sin que el prompt se lo pida. Si lo escribe de otra forma («Por confirmar con el cliente. La foto…», «Nota: por confirmar…»), se pierde. Pedírselo exige otra versión del prompt y medirla.
- Con qué frecuencia se devuelven por error otras frases correctas, además de «LAS DOS».
- Las reglas del estilo de marca, compartidas, aceptan desde antes algunas cantidades cuyo texto dice otra cosa («Ya se acabaron las dos carnes» deja pasar «Las dos carnes», y con la cantidad en letras, «Lleva dos quesos» deja pasar «Dos quesos», y «Dos carnes» deja pasar «LAS DOS» en una hamburguesa). No se tocaron aquí.
- El camino corregido contra Claude de verdad, y el servidor real.
