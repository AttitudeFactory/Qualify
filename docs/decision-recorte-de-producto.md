# Decisión: ¿cómo quitamos el fondo de la foto del producto?

> **Estado: [FIRMADO] el 2026-11-30; el punto que quedaba abierto lo cerró el fundador el
> 2026-12-01** (el dueño aprueba cada recorte al lado de su foto original antes de que se use).
> La decisión del fundador está abajo y manda sobre el análisis.
> - Dónde vive el recorte (tabla, versiones, procedencia, estado de aprobación) y cómo lo usan las
>   recetas: **ADR 52** (`docs/adr-52-estilo-de-marca-versionado.md`, `[FIRMADO]` el 2026-12-01).
> - Historia m-25042543 («tabla de opciones del recorte»), que desbloquea a m-25042551 («producto
>   recortado sobre el disco»), épica m-25042540.
> - La primera versión la preparó principal-architect el 2026-11-27. data-scientist-fde la
>   reescribió el 2026-11-30 con RECORTE-002 y le agregó RECORTE-003. Corregida el 2026-12-01
>   tras una revisión independiente (dónde se midió cada dato del servidor, vara de trabajo,
>   cobro en creaciones abierto, huecos ya cerrados por RECORTE-003). El 2026-12-01 el fundador
>   decidió que el recorte no consume creaciones.

> **La rama del spike** (`spike/m-25042530-sistema-visual-marca`) se retiró de GitHub el
> 2026-12-24 y el fundador guarda una copia privada. Lo que esta página sitúa «en la rama del spike»
> está en esa copia.

## Decisión del fundador (2026-11-30): Seedream 5.0 pro, con el contorno de Claude como respaldo

> **2026-12-22 (m-25388106), decisión del fundador:** el contorno de Claude queda retirado (falló en
> las 12 fotos de RECORTE-005). Lo que esta página dice del respaldo por contorno ya no aplica:
> quedan los dos intentos por color (ADR 52 §2.8) y, si no sirven, la foto completa.

- **El recorte del producto usa Seedream 5.0 pro por el camino de las figuritas.** Seedream
  redibuja el producto real sobre un fondo plano y el recorte por color lo saca; es la opción 3 de
  §3. **Si el recorte no sirve, el respaldo es el contorno de Claude** sobre la foto real.
- **Quedan rechazados**, con la misma fecha:
  - todo modelo propio en nuestro servidor (BiRefNet, IS-Net, U²-Net, opciones A y B);
  - agrandar el servidor para el recorte (ver la sección siguiente).
- **El control previo (RECORTE-003) se hizo el mismo día y cumple la vara de trabajo propuesta:**
  Seedream cambió el producto en **1 de 30 fotos reales**, y la vara era 1 de cada 10. Esa vara la
  propuso data-scientist-fde; el fundador la aceptó de forma implícita al aprobar el control, **no
  quedó registrada como decisión suya**. El detalle está en
  §1 y en `docs/recorte-producto-medicion.md`, en la rama del spike.

### Lo que tiene que incluir la historia de construcción m-25042551

> Los puntos 1 y 2 cambiaron el 2026-12-22 con la medición de fotos nuevas: ver el §9.

1. **Regla de clave de color** — **propuesta [H], no medida como regla:** sale de RECORTE-003
   (el verde pasó 10 de 10; el magenta pasó 3 de 8 y nunca se probó con las combinaciones de
   botellas verdes). La confirma la historia de sombras y clave antes de cerrar m-25042551:
   - verde por defecto;
   - magenta si el producto tiene verde saturado (por ejemplo, más del 2 % del centro de la foto
     con verde dominante);
   - nunca azul.
   - Con la corrección de borde que sigue a la clave y el recorte de sombras pintadas en un tono de
     la clave (`recorte003.key_cut`, `shadow=True`).
   - **Antes de cerrar la historia, confirmar la regla con ~10 fotos nuevas** (~US$0,45). La regla
     de sombras salió de mirar las mismas fotos.
2. **Rechazo automático:**
   - Si después del recorte queda color de la clave en el borde (métrica `halo` sobre el umbral),
     se repite una vez con la otra clave.
   - Si vuelve a fallar, se pasa al respaldo.
3. **El dueño aprueba cada recorte al lado de su foto original** antes de que se use en una pieza.
   **Decidido por el fundador el 2026-12-01.** La única falla de producto de RECORTE-003 (papas
   reacomodadas) solo se ve comparando con la original. Un recorte sin aprobar nunca entra en una
   pieza: la receta usa la foto dentro del disco (ADR 52 §2.8).
4. **Respaldo con el contorno de Claude** (Sonnet 5.5, esfuerzo bajo, un polígono por objeto;
   `product.outline` en `brand_still`, ya en la rama del spike).
   - Se ofrece cuando el dueño rechaza el recorte, o cuando la foto es una escena y no un producto
     (cocina, freidora).
   - Si el dueño también rechaza el contorno, **la pieza vuelve a la foto dentro del disco de la
     marca**, como hoy.
5. **Procedencia** en cada recorte: modelo, versión del prompt (`recorte-foto-v2`), versión del
   recorte, clave usada y foto de origen. La foto original siempre se guarda.
6. **Costo:** US$0,045 por foto, más una segunda llamada si salta el rechazo. **El recorte no
   consume creaciones del dueño** (decisión del fundador del 2026-12-01: «No consumen»). Razón de la
   opción recomendada que eligió: las creaciones son para piezas que generan una imagen o un video
   nuevos, como «Usar mi foto»; a diferencia de las figuritas, que sí consumen. Es costo nuestro, registrado.

## Decisión del fundador (2026-11-30, primera parte): nada de modelo propio ni de servidor más grande

> «¿Por qué vamos a implementar un modelo en nuestro server si tenemos un montón de modelos y
> herramientas?»

- **Quedan rechazadas** las opciones A (IS-Net en el servidor actual) y B (servidor más grande +
  IS-Net) de la versión del 2026-11-27.
- Con ellas sale todo modelo que corra en nuestro servidor (BiRefNet, IS-Net, U²-Net) y todo cambio
  de tamaño del servidor para el recorte.
- Lo que se midió sobre esos modelos queda en §8 y en RECORTE-001, como historia.
- **Lo que manda ahora:** usar los modelos y herramientas que Qualify ya paga y ya tiene conectados.
  Esta página compara solo esos.

**Qué buscamos esta vez:** calidad sin cambiar el producto real, con lo que ya está conectado.

**Para el dueño del negocio:** su producto aparece recortado y grande sobre el color de su marca,
como en un volante hecho por un diseñador. Hoy la foto aparece entera, con su fondo, dentro de un
círculo.

**Hojas antes/después** (solo en disco local). Cada una muestra la foto en el disco, el techo de
calidad (BiRefNet) y la ruta:

- `/Users/herwin/dev/qualify-eval-out/sistema-visual/recorte-002/antes-despues-seedream.jpg`
- `/Users/herwin/dev/qualify-eval-out/sistema-visual/recorte-002/antes-despues-contorno.jpg`

Etiquetas de evidencia: **[V]** medido o leído (código, producción, página oficial con fecha) ·
**[S]** fuente de terceros · **[H]** hipótesis o estimación nuestra. Una cifra calculada hereda la
etiqueta más débil de sus datos.

## 1. Lo que sabemos

**Volumen.** Lo leímos en producción con `SELECT count(*)` solo, el 2026-11-27 [V]:

- Hay 13 negocios dados de alta y 4 con productos: 28 productos en total, 15 de ellos con foto.
- Hay **20 fotos de producto en total**: 8 en octubre y 12 en noviembre, siempre de 2 negocios por
  mes. Por negocio, el reparto es 9, 4, 4 y 3. El día con más subidas tuvo 9 fotos.
- El recorte se hace **una vez por foto**, no una vez por pieza. Hoy eso son **~10 recortes al mes en
  toda la plataforma**.
- Con 100 negocios estimamos [H] ~5–10 fotos por negocio al darse de alta y ~2–3 al mes después. Eso
  da **~250 recortes al mes** en régimen, más 500–1.000 en el mes en que entran.

**Servidor.** En el servidor real **no se midió nada corriendo**: solo hubo lecturas de solo
lectura el 2026-11-27 a las 05:12 UTC, la hora más tranquila. Cada fila dice de dónde sale:

| Dato | Valor | Dónde y cómo |
|---|---|---|
| CPU | **2 vCPU** | Lectura en el servidor (`nproc`) [V] |
| RAM | **3,8 GB** en total, **1,2 GB disponibles** | Lectura en el servidor (`free`) [V] |
| Swap | 2 GB, con 331 MB ya en uso | Lectura en el servidor (`free`) [V] |
| Carga | 0,14 | Lectura en el servidor, un solo instante [V] |
| Topes de memoria de los contenedores (`mem_limit`) | Suman **~7,0 GB** | Cuenta nuestra sobre `deploy/docker-compose.prod.yml`, no una lectura |
| Uso real de los contenedores | ~2,0 GB de Qualify y ~0,2 GB de Pedidos y otro producto | Lectura en el servidor (`docker stats`), un solo instante [V] |
| Reflex | 356 de 768 MB | Lectura en el servidor (`docker stats`) [V] |
| render en reposo | 48 de 1.536 MB | Lectura en el servidor (`docker stats`) [V] |
| render, pico por pieza | 327 MB | **Medido en local**, en la imagen de render de producción (arm64, `--memory 1536m`), no en el servidor (spike §7.5) |

> **Diferencia con los documentos.** La memoria del repositorio y el encargo llaman a este servidor
> «CAX21 de 4 GB». Según la lista de Hetzner, 2 vCPU y 4 GB es un **CAX11**. Un **CAX21 tiene
> 4 vCPU y 8 GB**. El nombre se comprueba en la consola de Hetzner (solo el fundador tiene acceso).
> Ya no afecta a la decisión: agrandar el servidor quedó descartado el 2026-11-30.

**El recorte, según lo que ya se midió.** El detalle está en RECORTE-001 de la rama
`spike/m-25042530-sistema-visual-marca`, en §7.6 del spike y en la ficha
`isnet-general-use.md`. La medición nueva del ingeniero de plataforma está en el anexo §8.

| Modelo | Calidad en las 10 fotos reales | RAM en Linux arm64 | Licencia |
|---|---|---|---|
| `birefnet-general-lite` | La mejor | **Muere por falta de memoria aun con 6 GB** | MIT |
| `isnet-general-use` | Casi igual a la mejor; deja manchas suaves en 1 de 3 fotos de teléfono | Pico de **~1,08 GB** con una sesión de onnxruntime liviana (anexo §8), y **~1,56 GB** con la sesión por defecto de rembg, que no cabe en 1.500 MB | Código Apache-2.0; **los pesos no traen licencia propia** |
| `u2net` | Pierde una tapa y un segundo producto | 0,96 GB | Igual que IS-Net |
| Recorte por color (`chroma_key`) | **Solo sirve con fondo plano.** En foto de teléfono borra partes de las botellas | <200 MB | Nuestro |

**La medición nueva (RECORTE-002, 2026-11-30)** [V, 9 fotos reales, US$0,876 de un tope de US$2].
El detalle está en `docs/modelos-generativos/pruebas.md` § RECORTE-002, en la rama del spike.

| Ruta | Calidad | Costo y tiempo por foto | Lo que se rompe |
|---|---|---|---|
| Seedream 5.0 pro redibuja el producto sobre verde plano + `kawaii.cut_out` (el camino de las figuritas) | A la par del techo en botellas y estudio. **Conserva la etiqueta y su texto**, incluido el teléfono impreso. Quita las manos | US$0,045 · 26–33 s | Halo verde fino con la corrección de borde de entonces, que era solo para magenta (*historia:* RECORTE-003 lo cerró con la corrección que sigue a la clave, halo 0 %). Deja bandejas y la máquina del trompo. (Fe de erratas, RECORTE-003: el «producto inventado» ya estaba en la foto, cortado por el borde.) |
| Seedream 5.0 lite, igual | Misma forma y colores | US$0,035 · 28–46 s | **Deforma el texto de las etiquetas chicas** |
| Claude Sonnet 5.5 (esfuerzo bajo) dibuja polígonos y Remotion enmascara la foto real | Píxeles reales, pero el borde es grueso: corta los costados de las botellas y deja restos de fondo | US$0,010–0,025 · 4–11 s | Falla en un primer plano desenfocado. 1 de 11 respuestas no pasó la validación |
| BytePlus: recorte propio | **No existe** en ModelArk. Lo más cercano es `layer_decomposition` de Seedream 5.0 pro (capa PNG con transparencia, ~US$0,045 por foto con una capa) [V, docs.byteplus.com/en/docs/ModelArk/1541523, 2026-11-30] | — | En las figuritas no mejoró al recorte por color (STICKERS-KAWAII-001). No se probó con fotos de teléfono |


**El control previo (RECORTE-003, 2026-11-30)** [V, 30 fotos reales, US$1,80 de un tope de US$2, un
solo juez, reglas escritas antes]:

- **Producto cambiado: 1 de 30** (cumple la vara de ≤ 1 de cada 10). **Pasan todo: 19 de 30.**
- **Fallas:**
  - 5 con sombra pintada en un tono oscuro del color de fondo;
  - 4 con restos de la clave en el borde;
  - 1 escena con equipo.
  - Todas las de fondo y borde salieron con claves azul o magenta; **el verde pasó 10 de 10.**
- Con el recorte de sombras por tono, *post hoc* y sin llamadas nuevas, desaparecen 7 de esas 10.
- Detalle por foto y tipo de foto: `docs/recorte-producto-medicion.md`, en la rama
  `spike/m-25042530-sistema-visual-marca`. Hoja de contacto solo en disco local:
  `/Users/herwin/dev/qualify-eval-out/sistema-visual/recorte-003/hoja-recorte-003.jpg`.

## 2. Lo que no sabemos

| Hueco | Cómo se cierra, al menor costo | Quién |
|---|---|---|
| Si la regla de clave (verde / magenta / nunca azul) y el recorte de sombras sirven con fotos nuevas | ~10 fotos nuevas, con reglas escritas antes. ~US$0,45 | data-scientist-fde + creative-engineer |
| Si `layer_decomposition` recorta mejor que el color plano en fotos de teléfono | 9 fotos, ~US$0,40 | data-scientist-fde |
| Si el dueño acepta que su foto se «redibuje» | Mostrarle a 2 o 3 dueños el antes y el después con su propia foto | ux-designer |

## 3. Opciones (solo herramientas que ya pagamos y ya están conectadas)

Volumen [V, 2026-11-27]: ~10 fotos de producto al mes hoy y ~250 con 100 negocios [H]. El recorte se
hace una vez por foto, no una vez por pieza.

| Opción | Qué es | Para el dueño | Costo al mes: hoy · con 100 negocios | Servidor | ¿Salen datos? | Calidad en fotos de teléfono [V, RECORTE-002] | ¿Se puede deshacer? |
|---|---|---|---|---|---|---|---|
| **1. Seedream 5.0 pro + recorte por color** | Al subir o elegir la foto, Seedream la redibuja aislada sobre un fondo plano y `cut_out` la recorta. Se guarda como versión «recorte» de la foto, junto a la original. El dueño la ve y la aprueba antes de usarla | Recorte en ~30 s; se ve como un volante de diseñador | **~US$0,45 · ~US$11**. US$0,045 por foto (`pricing_data`, `per_sticker_character`, la misma unidad) | Nada nuevo: el worker y el adaptador de las figuritas | Va a BytePlus, que con 5.0 pro **no** se queda con los datos (fundador, 2026-11-12) | A la par del techo; conserva etiqueta y texto. **Riesgo:** puede dejar cosas (bandejas, equipo) o rearmar el producto (1 de 30 en RECORTE-003) | Sí en el código. Cada recorte es una imagen nueva, aprobada por el dueño: si no le gusta, vuelve a la foto en el disco |
| **2. Claude dibuja el contorno + Remotion enmascara** | Una llamada a Sonnet 5.5 da polígonos; `brand_still` enmascara la foto real (`product.outline`, ya en la rama del spike) | Recorte en ~5–10 s, con la foto real | ~US$0,20 · ~US$5 | Nada nuevo | Va a Anthropic, que ya recibe fotos (lector de menús) | **Borde grueso:** corta costados y deja fondo. Falla en primeros planos | Sí |
| 3. Mezcla: 1 primero, 2 como respaldo | Si el dueño rechaza el recorte de Seedream (producto cambiado), se ofrece el contorno sobre la foto real | Siempre hay una salida con la foto real | ~US$0,50 · ~US$13 | Nada nuevo | Igual que 1 y 2 | La de 1, con la red de 2 | Sí |
| 0. Dejar como está | La foto dentro del disco de la marca | Al instante, pero lejos de la referencia | US$0 | Nada | No | Sin recorte | Sí |
| ~~A, B. Modelo abierto en nuestro servidor, actual o agrandado~~ | — | — | — | — | — | — | **Rechazadas por el fundador el 2026-11-30** |
| ~~C. API pagada nueva (Photoroom, remove.bg)~~ | — | — | US$20 al mes | — | Sí, a un proveedor nuevo | No probada | **Fuera:** no es una herramienta que ya pagamos; pide proveedor nuevo y ADR |
| ~~E. Recorte en el navegador~~ | — | — | — | — | — | — | Descartada el 2026-11-27 (licencia AGPL / peso) |

Ninguna opción mueve el precio ni el margen del plan: 1 cuesta lo mismo que una figurita. **No se
cobra en creaciones** (fundador, 2026-12-01).

## 4. Tipo de puerta

| Opción | Puerta | Por qué |
|---|---|---|
| 0, 2 | De dos vías | No cambia el producto. El código se quita |
| 1, 3 | De dos vías en el código; **cuidado en cada recorte** | Un recorte con un producto cambiado no debe publicarse. Lo frena la aprobación del dueño (la del recorte y la de la pieza), y la foto original se guarda siempre |

### Si sale mal (pre-mortem)

1. **Seedream cambia el producto y nadie lo nota.** Una botella de más, una etiqueta con otra letra.
   - Señal: un dueño lo reclama, o más de 1 de cada 10 recortes rechazados por producto cambiado.
   - Qué hacemos: se muestra el recorte al lado de la foto original para aprobarlo, se ofrece el
     respaldo 2, y se cuenta cuántos rechazan.
2. **El halo verde se ve en un volante impreso.** *(Cerrado en RECORTE-003: halo 0 % con la
   corrección de borde que sigue a la clave. Queda como señal a vigilar con fotos nuevas.)*
3. **BytePlus cambia el precio o los términos de datos de 5.0 pro.**
   - Qué hacemos: lo vigila la tabla de precios versionada. La ruta 2 no depende de BytePlus.

## 5. Recomendación

**Opción 3: Seedream 5.0 pro + recorte por color como camino principal, y el contorno de Claude
como respaldo cuando el dueño rechace el recorte.**

- Es lo único medido que llega a la vara de calidad (a la par de BiRefNet) con lo que ya pagamos.
- Usa el mismo adaptador, la misma unidad de precio y el mismo worker que las figuritas, que ya
  están en producción.
- El respaldo garantiza una salida con la foto real cuando Seedream cambia algo.

**Tiene que ser cierto que** (los puntos 1 y 2 de la versión del 2026-11-30 ya los cerró RECORTE-003:
halo 0 % con la corrección que sigue a la clave, y 1 de 30 productos cambiados en 30 fotos reales;
quedan como historia):

1. ~~el fondo magenta o la corrección de borde quiten el halo~~ — cerrado (RECORTE-003);
2. ~~en un conjunto de oro de ~30 fotos, Seedream no cambie el producto en más de 1 de cada 10~~ —
   cerrado (RECORTE-003, 1 de 30, un solo juez);
3. la pantalla muestre el recorte junto a la foto original y el dueño lo apruebe, o elija el
   respaldo o el disco;
4. se guarde la procedencia de cada recorte: modelo, versión del prompt, foto de origen y versión
   del proceso.

**La reabrimos si:** más de 1 de cada 10 recortes se rechaza por producto cambiado durante el primer
mes, o BytePlus publica un recorte propio. Revisión: **2026-12-31**.

**Validación más barata (historia; ya hecha en RECORTE-003):** repetir la ruta 1 con otra clave.
**Lo que falta:** confirmar la regla de clave y de sombras con ~10 fotos nuevas (~US$0,45).

## 6. Decidido (2026-11-30)

El fundador eligió la opción 3. El único punto que quedaba abierto (si cada recorte lo aprueba el
dueño al lado de la original o se aprueba solo con la pieza) **lo cerró el fundador el
2026-12-01: el dueño aprueba cada recorte al lado de su foto original antes de que se use.**

### Lo que se le preguntaba

**¿Cómo hacemos el recorte del producto?**

1. **Opción 3 (recomendada):** Seedream 5.0 pro + recorte por color, con el contorno de Claude como
   respaldo. Antes se mide el fondo magenta y se arma el conjunto de oro (~US$1,75; *historia:* ya
   hecho en RECORTE-003).
2. **Opción 1 sola:** Seedream 5.0 pro + recorte por color, sin respaldo; si el dueño rechaza, vuelve
   al disco.
3. **Dejar como está** hasta la fecha de revisión.

## 7. Qué pasa después de la firma

- Esta página pasa a **[FIRMADO]**, con la sección «Decisión del fundador (AAAA-MM-DD)» al inicio.
- product-owner escribe las historias.
- creative-engineer implementa:
  - el recorte como versión de la foto del catálogo, con procedencia;
  - la corrección de borde según el color de fondo;
  - el uso de `product.outline` en producción.
- data-scientist-fde confirma la regla de clave y de sombras con ~10 fotos nuevas (el fondo
  magenta y el conjunto de oro ya se midieron en RECORTE-003).
- `LocalBiRefNetSegmenter` queda sin conectar. Se puede borrar en una limpieza, porque el fundador
  descartó el modelo propio.

## 8. Historia: anexo a RECORTE-001 (2026-11-27, platform-engineer; opción descartada el 2026-11-30)

`docs/modelos-generativos/pruebas.md` en `main` **no tiene** la entrada RECORTE-001: vive solo en la
rama `spike/m-25042530-sistema-visual-marca`. Por eso este anexo va aquí. La rama se
retiró el 2026-12-24 sin fusionarse (copia privada del fundador). Si RECORTE-001 llega a `main`,
este anexo se pasa debajo y se corrige la ficha `isnet-general-use.md`, que dice
«~1,3 GB», «2 CPU» y «Docker Desktop».

| | Valor |
|---|---|
| **Entorno** | Contenedor Linux **arm64** (la arquitectura de producción). **No** es el servidor real |
| `isnet-general-use`, sesión por defecto de rembg | **No cabe en un tope de 1.500 MB:** muere por falta de memoria en la segunda foto. Pico real ~**1,56 GB** |
| `isnet-general-use`, sesión liviana de onnxruntime (sin la reserva de memoria de la CPU, sin la memoria reservada por adelantado, hilos = CPU) | Pico ~**1,08 GB** |
| Tiempo por foto | **4,6–5,5 s** con 1 CPU; **2,5–3,5 s** con 2 CPU |
| Primera solicitud | **30–35 s** (carga de las librerías) |
| `birefnet-general-lite` | Pide 2,4–4,7 GB y muere por falta de memoria en Linux aun con 6 GB |
| Pendiente | Medir en el servidor real |

**Consecuencia:** el trabajo de recorte tiene que crear su propia sesión liviana. Con la sesión por
defecto de `rembg`, IS-Net no cabe en ningún tope razonable.

## 9. Adenda (2026-12-22): qué cambió la medición con fotos nuevas

RECORTE-004 (m-25192168, 10 fotos no usadas antes) **no confirmó la regla del recorte**: 8 de 10
fallaron por fondo o borde y, en 2, el segundo intento se comió parte del producto. Seedream no cambió
ningún producto (0 de 10). **La decisión firmada no cambia:** Seedream 5.0 pro, con el contorno de
Claude como respaldo y la aprobación del dueño. Cambia lo que hacemos con la imagen:

| Pieza de la regla | Antes | Ahora (`recorte-key-3`) |
|---|---|---|
| Clave | Verde; magenta si más del 2 % del centro es verde; nunca azul | **Igual.** Si el producto tiene los dos tonos, va directo al contorno |
| Borde | Quedaba serruchado al quitar la sombra | Se suaviza 1 px hacia adentro, con el color de los píxeles limpios vecinos, y se quitan los puntos sueltos |
| Aviso | `halo` del borde (dio 0 en 57 de 58 recortes, también en los malos) | Más del 1 % del producto conserva el tono de la clave, **o** Seedream no pintó el fondo de la clave |
| Segundo intento | Siempre con la otra clave | No se usa magenta si más del 10 % del centro es morado o magenta: va al contorno |
| Cuál se queda | El último | El **mejor** |
| Vidrio transparente | Segundo intento | Si la clave se ve en más del 10 % del producto, directo al contorno |

**Lo que ningún aviso detecta** (una escena con más objetos, por ejemplo) lo frena la aprobación del
dueño, que ve el recorte al lado de su foto.

**Todavía no está confirmada.** Los umbrales salieron de mirar esas mismas fotos. Repetimos sin costo
los 46 recortes guardados que usan verde o magenta (los 12 en azul no aplican): el aviso salta en
los dos casos de vidrio (N07), en la escena de cocina (P27) y en dos recortes hechos con la clave que
la regla no elige (N01 y N06). El segundo intento malo de N05 se descarta. Falta medirla con fotos
nuevas. Para repetirla sin red: `qualify_creative.product_cutout.judge_cut(foto, imagen_de_seedream,
clave)`, que es exactamente lo que usa producción.

El contorno (`recorte-contorno-v2`) tampoco está medido: usa la misma redacción de RECORTE-002, pero
responde por una herramienta estricta.
