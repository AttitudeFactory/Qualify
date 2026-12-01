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

## Resultado

_(se completa después de correr RECORTE-003)_
