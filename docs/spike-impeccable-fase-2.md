# Impeccable en el sistema visual de la marca: fase 2 (propuesta)

2026-12-30 · Solo propuesta, sin cambios de producto. Alcance: las **propuestas de estilo** que ve
el dueño antes de elegir (m-25042540). El detector quedó fuera.

## Recomendación

1. **No construir ahora un crítico para las propuestas de plantilla**, ni ampliar la compuerta.
2. **Llevar los criterios de Impeccable a «Diseño libre»**, que ya mira su propio dibujo y lo
   corrige, y medirlo con y sin ellos sobre los mismos diseños. Ya se midió: **no se adoptan**
   ([resultado](#resultado-de-la-comparación-los-criterios-no-se-adoptan)).

## Tres cosas que corrijo de lo que te había dicho

- **Las reglas de composición ya se aplican a las propuestas de la IA.** El hueco de la fase 1 es de
  los estilos portados a mano y de la biblioteca v1; las propuestas usan la v3.
- **La cifra de «solo 2 de 12 publicables» está vieja** (SISVIS-003, biblioteca v1). Una prueba
  posterior con el pedido y la biblioteca de hoy (ESTILOMARCA-003, 2026-12-23) dio **13 de 16
  publicables**. Ojo: calificaron dos agentes, no personas; uno dijo 16 de 16 y las 3 que tumbó el
  otro fueron de una floristería, por una palabra diminuta dentro del logo.
- **Lo que pides en buena parte ya existe**, en «Diseño libre», y no lo había mirado.

## Cómo está hoy

| | Propuestas de plantilla | «Diseño libre» |
|---|---|---|
| Quién diseña | Opus 5.5 elige colores, letras y recetas | Opus 5.6 escribe cada pieza |
| Mira su dibujo | No | Sí, hasta 3 correcciones |
| Si algo falla | Se descarta, sin reintento | Se corrige; en el peor caso, el módulo de hoy |
| Cubre | Todos los negocios | Imagen única; encendido solo para Bianki |
| Costo medido | US$0,23 a 0,26 por ronda de 4 | US$0,39 a 0,50 por pieza |

La fase 3 del [plan de Diseño libre](plan-diseno-libre.md) reemplaza las 4 opciones de la pantalla
«¿Cómo se vería tu marca?» por 4 piezas de diseño libre. Lo que se invierta en un crítico de
plantillas puede quedar sin uso para esos negocios. Si la fase 2 de ese plan falla, se vuelve a
evaluar.

## Los dos caminos que pediste, para las plantillas

| | A. Crítico que mira la imagen | B1. Compuerta para estilos hechos a mano | B2. Reglas nuevas para las propuestas |
|---|---|---|---|
| Qué atrapa | Jerarquía, foto, logo, si se ve genérico | Solapes y contraste en estilos a mano | Palabra sola en una línea, mayúsculas, espaciado de letras |
| ¿Mejora las propuestas de la IA? | Sin medir; en la última prueba había poco que atrapar | **No** | Poco |
| Costo por ronda de 4 | US$0,01 (Haiku) a 0,30 (Opus) | US$0 | US$0 |
| Demora | Una llamada más por propuesta, sin medir | Ninguna apreciable | Ninguna apreciable |
| Mantenimiento | Rúbrica y modelo: medir cada cambio | Cambio en render y en Python | Reglas y pruebas |
| Riesgo | Rechaza cosas buenas por gusto | Un estilo a mano ya activo podría dejar de dibujar | Bajo |
| Licencia | Apache 2.0 si adaptamos su texto | Código propio | Código propio |

### Si más adelante se hace el crítico (A)

- Va después de la compuerta, sobre las 3 piezas que verá el dueño. Ningún proveedor nuevo.
- Primero en sombra (califica y guarda, el dueño no ve cambios). Filtrar cambia la decisión del
  2026-12-22 («solo cae por su dibujo o su contraste»).
- Necesita su propio tope: con Sonnet dentro de los US$0,50 de la ronda, a Opus le quedarían
  US$0,26, su salida mínima ya cotiza US$0,28 y **se rechazarían todas las rondas**.
- Regenerar costaría entre US$0,41 y US$0,87 por ronda (1 o 2 reintentos sobre 2 de las 4), obliga a
  cambiar el ADR 52 («no se paga una segunda llamada para completar las cuatro») y el camino de
  vuelta al modelo no existe.

### La compuerta (B)

- **B1:** en los estilos a mano el render no mide nada; habría que cambiar render y Python, y podría
  frenar un estilo en uso.
- **B2:** casi todo lo que se podría sumar es fijo en las recetas y basta revisarlo una vez. Lo que
  el modelo sí cambia (espaciado de letras, mayúsculas) se limita más barato en el validador.

## La prueba que propuse

Así se planteó antes de correrla. Se corrió de otra forma (los 10 pedidos de Bianki y un solo juez):
ver el [resultado](#resultado-de-la-comparación-los-criterios-no-se-adoptan).

**Qué cambia:** solo las instrucciones de revisión de «Diseño libre». Hoy piden jerarquía, producto
protagonista, espacio desperdiciado, recortes, contraste, legibilidad y coherencia. Se suman, de
Impeccable: grupos y alineación, cortes de línea, mayúsculas y espaciado, «¿otro negocio podría
usarla igual?» y gravedad de cada falla, para arreglar primero lo peor.

**Cómo:** dentro de la fase 2 ya prevista (2 negocios con fotos de celular, 6 piezas). Cada pieza
parte del mismo primer diseño y se revisa dos veces: con las instrucciones de hoy y con las nuevas.
Tú y un segundo juez ven cada par sin saber cuál es cuál.

**Se adoptan si** ganan en más pares de los que pierden, no se pierde ninguna publicable y el
promedio por pieza sigue bajo US$0,60. Con 6 pares es un indicio, no una prueba.

**Costo estimado:** US$2 a 3 más que la fase 2 (US$5,82), calculado con el precio por llamada de
DISENOLIBRE-001. Tope conjunto a aprobar: **US$11** (hoy el plan dice US$8).

Había que adaptar el programa de la evaluación, no el producto.

## Lo que se supo después, el mismo día

La prueba de 10 piezas de Bianki en producción
([DISENOLIBRE-004](modelos-generativos/pruebas.md#disenolibre-004)) **no pasó: publicarías 7 de 10**.
Se corrige y se repite, así que la fase 2 espera.

- 2 cayeron al módulo de antes por la revisión de textos; el PR 1309 lo corrigió.
- 1 la rechazaste porque el diseño tapó la marca de la botella con una faja inventada.

**Ninguno de esos tres motivos es algo que miren los criterios de Impeccable.** Sobre Bianki no
espero que suban las piezas publicables. En ese momento pensé que la prueba tenía más sentido con
fotos de celular de otros negocios, en la fase 2. Para la faja hace falta una regla concreta en las
instrucciones de diseño: no tapar ni alterar la foto del producto.

## Resultado de la comparación: los criterios no se adoptan

Se corrió el 30 de diciembre de 2026 sobre los 10 pedidos de Bianki y votaste a ciegas el 31. Con los
criterios ganaron 5 pares, perdieron 2 y 3 quedaron iguales; la regla, fijada antes de mirar, pedía
ganar al menos 7 sin bajar las piezas publicables. El producto no cambia. Detalle, costo y límites en
[DISENOLIBRE-REVISION-001](modelos-generativos/pruebas.md#disenolibre-revision-001).

## Sin verificar

- Que la revisión propia sea la razón de la calidad de «Diseño libre»: nunca se probó sin ella.
- Cuántas propuestas de plantilla publicarías tú: la última prueba la calificaron agentes.
- Que ya tengas las fotos de los 2 negocios.
- Cuántos estilos hechos a mano hay en producción.
