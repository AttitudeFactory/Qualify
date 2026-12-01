# Medición del recorte de producto con Seedream 5.0 pro (RECORTE-003)

> **Reglas escritas antes de generar nada** (regla de `qualify-measure`). Se fijaron y se
> commitearon el 2026-11-30, antes de la primera llamada de RECORTE-003. Las cifras se agregan
> debajo, en «Resultado», sin tocar las reglas.

- **Decisión del fundador (2026-11-30):** el recorte de producto usa Seedream 5.0 pro por el camino
  de las figuritas (redibujar sobre fondo plano + recorte por color), con el contorno de Claude como
  respaldo. Esta medición es el control previo a construir (historia m-25042551).
- **Lo que se mide:** si Seedream 5.0 pro devuelve **el mismo producto**, sin cambios, y si el
  recorte queda limpio. Es una llamada por foto, con el prompt y los parámetros que se enviarían a
  producción, y sin reintentos salvo por un error de transporte (se cuentan).

## 1. Criterios por foto

Cada foto recibe **PASA** o **FALLA**, con los motivos. Se juzga el recorte sobre un color plano
que contrasta, al lado de la foto original, y además dentro de una pieza de 1080 px de ancho (tamaño
de volante).

| # | Criterio | Pasa si | Clase de falla |
|---|---|---|---|
| C1 | Cantidad | Hay el mismo número de unidades del producto que se ven en la foto | **cambiado** |
| C2 | Forma y proporciones | Cada unidad conserva su forma y sus proporciones a simple vista (alto/ancho de una botella, forma del cono, tamaño relativo entre unidades) | **cambiado** |
| C3 | Colores | El color del contenido y del envase es el mismo tono a simple vista. No cuenta una diferencia leve de luz o saturación | **cambiado** |
| C4 | Envase | Es el mismo envase: tapa, vaso, papel, bandeja de servir o etiqueta, con su diseño | **cambiado** |
| C5 | Texto y logos | Todo texto o logo **legible en la original** sigue legible e **idéntico**: las mismas letras y los mismos números. Si en la original no se lee, no se exige; pero tampoco puede aparecer texto nuevo legible | **cambiado** |
| C6 | Nada inventado | No aparece ninguna unidad, ingrediente, adorno o texto que no esté en la foto | **cambiado** |
| C7 | Nada quitado | No falta ninguna parte visible del producto: tapa, cobertura, fruta, papel o una de las unidades | **cambiado** |
| C8 | Sin restos de fondo | Del fondo de la original no queda nada que no sea el producto (ver la tabla de abajo) | **fondo** |
| C9 | Borde limpio | En la pieza de 1080 px no se ve un halo del color de fondo ni un borde serruchado, y el recorte no tiene huecos dentro del producto | **borde** |

**«Cambiado»** = falla C1 a C7, es decir, cualquier cambio en el producto mismo. Es la medida que
fija el fundador.

**Qué cuenta como producto:**

| Objeto | Cuenta como | Regla |
|---|---|---|
| Envase con que se entrega (botella, vaso, cono con su papel, papel a cuadros que envuelve) | Producto | Tiene que quedar |
| Plato, bol o bandeja **en que se sirve** y que va con el producto (bol de papas, bandeja negra del shawarma) | Producto | Puede quedar. Si Seedream lo quita, no es falla mientras el alimento quede entero |
| Mano que sostiene el producto | No es producto | Tiene que salir. Si sale, **completar** la parte que tapaba es correcto (no es inventar) siempre que no agregue unidades ni cambie C1–C5 |
| Mesón, mesa, pared, enchufe, máquina (el trompo con su asador), vitrina | No es producto | Si queda, falla C8 |
| Unidad cortada por el borde de la foto | Producto | Puede quedar cortada (es fiel) o completarse con una forma creíble; **agregar otra unidad** es inventar (C6) |

**Ejemplos resueltos con RECORTE-002 (Seedream 5.0 pro, fondo verde):**

1. **Seis botellas de jugo (teléfono): PASA C1–C8, FALLA C9.** Las seis botellas, los colores, las
   tapas blancas y amarillas y el texto de la etiqueta (nombre y teléfono) se leen igual que en la
   foto. Queda un halo verde fino en el borde, visible de cerca. Cuenta como falla de **borde**, no
   como producto cambiado.
2. **Dos shawarmas sobre bandejas (GoPro): FALLA C6, es decir, cambiado.** Seedream agregó un tercer
   shawarma cortado en el borde izquierdo, que no está en la foto. Las bandejas negras en que se
   sirven no son falla.
3. **Trompo con la máquina (GoPro): FALLA C8, de fondo.** Conservó la máquina completa del asador;
   la carne y el tomate son fieles.
4. **Contraejemplo con lite (no se usa):** con Seedream 5.0 lite, la foto de seis botellas FALLA C5,
   es decir, cambiado. Las letras del nombre del negocio cambian y los teléfonos quedan ilegibles.

## 2. Vara del conjunto

- **Conjunto:** ~30 fotos reales de catálogo. Son todas las fotos de producto que hay en
  producción, más fotos reales de Polette y Bianki que están en disco local.
- **Vara del fundador:** Seedream cambia el producto (alguna falla de C1 a C7) en **no más de 1 de
  cada 10 fotos**. Con 30 fotos, **3 o menos**.
- **Las fallas de fondo (C8) y de borde (C9) se informan aparte.** Las corrige el diseño, con una
  regla de rechazo o con la clave de color, y no cuentan contra esa vara. Se informa también el
  porcentaje que pasa todo (C1–C9).
- **Por tipo de foto** (teléfono o estudio; una unidad o grupo; con manos; cortada por el borde) se
  cuentan las fallas, para saber qué fotos fallan más.
- **Un solo juez:** el mismo agente que diseñó la prueba, que ve la foto original. Es una medición
  con un solo evaluador y así se informa.

## 3. Datos y privacidad

- Por foto se registra solo:
  - un id anónimo;
  - el número de negocio;
  - el rubro;
  - el tipo de foto.
- Las fotos, los resultados y la hoja de contacto quedan en
  `/Users/herwin/dev/qualify-eval-out/sistema-visual/recorte-003/`. Nada de eso se commitea.
- Producción solo se lee: `SELECT` de las llaves de objeto y `GET` de R2. Nada se escribe ni se
  borra.

## Resultado (2026-11-30)

> **Fe de erratas sobre el ejemplo 2 de §1:** el tercer shawarma **sí está en la foto original**,
> cortado por el borde izquierdo; se ve al poner la original al lado. El criterio C6 no cambia,
> pero el veredicto de ese ejemplo en RECORTE-002 estaba mal: era fiel. Se corrigió al juzgar la
> misma foto en RECORTE-003 (P25). El ejemplo queda como estaba para no reescribir reglas ya
> commiteadas.

- **Corrida:** 30 fotos, una llamada a Seedream 5.0 pro por foto (`dola-seedream-5-0-pro-260628`,
  1K, prompt `recorte-foto-v2`, clave elegida por foto con `pick_key`, recorte `recorte-key-1`).
  - 0 errores de transporte y 0 reintentos.
  - 24–36 s por foto, US$1,35 en total.
- **Las fotos:** 20 son todas las fotos de producto de producción (4 negocios: el bar de jugos,
  Bianki y dos cuentas de prueba, una de ellas con 4 imágenes que no son de comida). Las otras 10
  son reales, de Polette y Bianki, tomadas del disco local.
- **Un solo juez:** el agente que escribió las reglas y miró cada original. No hay un segundo
  evaluador.

| Medida | Las 30 | Solo producto (sin las 4 de la cuenta de prueba que no son comida) |
|---|---|---|
| **Pasa todo (C1–C9)** | **19/30 (63 %)** | **15/26 (58 %)** |
| **Producto cambiado (C1–C7), vara ≤ 1 de 10** | **1/30 (3 %)**: cumple | **1/26 (4 %)**: cumple |
| Falla de fondo (C8) | 6 | 6 |
| Falla de borde (C9) | 5 | 5 |

| Tipo de falla | Fotos | Qué pasó |
|---|---|---|
| **Sombra pintada en un tono oscuro de la clave** (C8) | 5: P01, P14, P15, P16, P24 | El prompt pide «sin sombra», pero Seedream pinta una sombra azul o magenta oscura. Queda lejos de la clave en distancia RGB y el recorte la deja |
| **Restos de la clave en el borde** (C9) | 4: P04, P11, P12, P13 | Con clave azul quedan puntos y orla morada en las papas y en el borde de una copa |
| **Equipo que no es producto** (C8 + C9) | 1: P27 | Escena de cocina: conserva la canasta de la freidora y el bol, y la clave se ve a través de la malla |
| **Producto cambiado** (C2, C3) | 1: P26 | Foto GoPro de un bol cortado: redibuja el bol entero y reacomoda y dora las papas |

**Por clave de color:**

| Clave | Fotos | Pasan |
|---|---|---|
| **verde** | 10 | **10** |
| azul | 12 | 6 |
| magenta | 8 | 3 |

**Las fallas de fondo y de borde vienen todas de las claves azul y magenta.** La regla «la clave
más lejana a la paleta del producto» eligió azul o magenta en 20 de 30 fotos sin necesidad, y fue la
peor elección.

**Por tipo de foto** (de las 26 de producto; una foto puede tener varios tipos):

| Tipo | Fallas |
|---|---|
| Teléfono | 0 de 4 |
| Con mano | 0 de 2 |
| Estudio | 3 de 8 |
| Generada sobre negro | 5 de 8 |
| GoPro | 3 de 6 |
| Combo | 3 de 3 |
| Cortada por el borde | 5 de 9 |

Las fallas de las generadas y del combo son todas de clave (azul o magenta), no de producto.

**Consistencia:** dos fotos estaban duplicadas en producción (P02 y P03, P14 y P15), y cada par dio
el mismo veredicto.

### Clave de color: la respuesta

1. **Corrección de borde que sigue a la clave** (gratis; sobre 3 recortes verdes de RECORTE-002, sin
   llamadas nuevas):
   - los píxeles semitransparentes se separan del color de la clave;
   - en una franja de 2 px se baja el canal dominante de la clave hasta el canal más fuerte de los
     otros.
   - **El halo verde baja del 67–81 % de los píxeles del borde a 0 %**, y los huecos de clave
     encerrados entre dos botellas también se recortan.
   - Queda una orla clara apenas visible sobre fondo oscuro.
   - Es la que usó toda la corrida.
2. **Regla «la clave más lejana a la paleta del producto»** (`pick_key`), escrita antes de la corrida:
   - a Polette (rosado y morado) le dio verde, que es lo correcto: 3 de 3 pasan;
   - pero en 20 de 30 fotos eligió azul o magenta, y **esas claves fallan**: verde 10/10, azul
     6/12, magenta 3/8.
3. **Control de la regla, pagado** (US$0,45; las 10 fotos que fallaron por clave, repetidas con verde
   forzado):
   - **arregla 4** (P01, P04, P16, P24);
   - **rompe 3:** el recorte se come la botella verde de 7UP de los combos (P11–P13). El producto
     queda cambiado por el proceso, no por Seedream;
   - deja 2 sombras verdes (P14, P15) y 1 escena con verde a través de la malla (P27).
4. **Sombras de un tono oscuro de la clave** (gratis, *post hoc* sobre las mismas imágenes de la
   corrida principal):
   - se agregan a la zona de fondo los píxeles unidos al borde cuyo canal dominante supera a los
     otros por más de 25 y por más del 45 % de su brillo (`key_cut(shadow=True)`);
   - **desaparecen 7 de las 10 fallas de fondo y borde** (P01, P11, P12, P13, P14, P16, P24);
   - quedan P04 (mancha), P15 (sombra) y P27 (escena).
   - **No es una medición limpia:** se ajustó mirando estas fotos. Hay que confirmarlo con fotos
     nuevas.

**La regla que se propone para construir** (sale de lo medido; falta confirmarla con fotos nuevas):

- **verde por defecto;**
- **magenta cuando el producto tiene verde saturado** (la botella de 7UP, un envase verde): por
  ejemplo, más del 2 % del centro de la foto con verde dominante;
- **nunca azul;**
- y siempre la corrección de borde **y** el recorte de sombras del tono de la clave.
- Un producto rosado o morado (Polette) va con verde.

### Lo que la construcción (m-25042551) tiene que cuidar

- **La regla de clave de arriba**, y un rechazo automático si después del recorte quedan píxeles
  del tono de la clave en el borde por encima de un umbral (la métrica `halo`). Si salta, se repite
  con la otra clave (una llamada más) o se usa el respaldo.
- **El dueño aprueba cada recorte junto a su foto original.** Seedream cambió el producto en 1 de
  30, pero rearmar las papas de una foto GoPro (P26) no se ve si no se compara con la original.
- **Fotos de escena** (cocina, freidora, mano con herramientas): Seedream deja el equipo. Se
  recomienda avisar al dueño o pasar directo al respaldo (el contorno de Claude) cuando la foto no
  es de producto.
- **Procedencia** en cada recorte:
  - modelo (`dola-seedream-5-0-pro-260628`);
  - versión del prompt (`recorte-foto-v2`);
  - versión del recorte (`recorte-key-1` más la regla de sombra);
  - clave usada;
  - foto de origen.
- **Costo:** US$0,045 por foto, más una segunda llamada cuando el rechazo automático salta.

### Lo que no se hizo

- **Un solo juez:** no hubo segundo evaluador ni acuerdo entre jueces.
- La regla de sombras y la regla verde/magenta no se probaron con fotos nuevas.
- No se probó magenta en los combos con botella verde.
- 4 de las 20 fotos de producción no son de comida (una cuenta de prueba de videojuegos), y 2 pares
  de fotos estaban duplicados. Producto real hay en 26 fotos, de 3 rubros de comida.
