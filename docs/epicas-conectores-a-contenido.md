# Épica — De Conectores a Contenido, con la Galería

**Fecha:** 2026-12-25 · **Épica:** [m-25414879](https://project.larksuite.com/5h2wsx/story/detail/25414879), una sola · **Documento:** m-25415520 · **Diseño:** [conceptos, contratos y recorridos](diseno-fuentes-catalogo.md) (aquí, «diseño §n») · **Decisión:** [ADR 53, propuesto](adr-53-fuentes-datos-catalogo.md) · **Estado:** sin construir, salvo lo marcado en el bloque Galería.

> Reemplaza el alcance y el orden del [documento anterior de esta épica](epica-sugerencias-sincronizacion.md) y suma la épica de la biblioteca de fotos y videos (m-25264110). Donde el diseño dejaba un hueco, la decisión está en la sección G.
>
> Marcas: `[F]` lo dijo el fundador · `[D]` sale del diseño · `[S]` supuesto nuestro · `(propuesto)` texto en pantalla que falta validar con UX. «Pedido» es el encargo del fundador del 2026-12-25.

## Dos palabras que se usan en todo el documento

- **Pieza:** cada cosa de la Galería que sirve de referencia para crear. Hoy, un producto, una foto o un video; después, un inmueble. Qualify no es la tienda: la pieza es la referencia vigente del negocio, no un inventario.
- **Publicación:** lo que se crea con esas piezas.

En pantalla, el dueño ve el nombre de cada tipo: «Productos», «Fotos y videos». «Pieza» solo aparece donde se mezclan tipos, y después de GAL-08. Una heladería nunca ve inmuebles. Las tablas y el código no se renombran.

**Toda pieza guarda de dónde vino al crearse** (CAT-09). Eso no es lo mismo que qué lista manda hoy en su precio (SIN-05).

> Es nuestra lectura de una frase del fundador («creo que también deberíamos volver al concepto de piezas»). **Se confirma al firmar el ADR 53.**

## Resumen

- Son **53 historias en 6 bloques** de una sola épica. 24 reutilizan un ticket que ya existe y 29 necesitan uno nuevo.
- **El MVP son 32 historias**, en las entregas 0 a 5. Otras 6, del bloque Galería, salen en esas mismas entregas sin frenarlo. Quedan 13 para después y 2 sin fecha.
- **Códigos.** Las historias nuevas de Sugerencias empiezan en **SUG-20**, para no confundirlas con los tickets viejos SUG-00 a SUG-16. A los viejos se los llama siempre «ticket SUG-xx».
- **Ningún precio se aplica solo** hasta que el fundador firme el ADR 53.

**Lo que respondió el fundador (2026-12-25)**

| `[F]` | Qué dijo |
|---|---|
| Respuesta 1 | Una publicación programada con algo que ya no se vende: detenerla y preguntar |
| Respuesta 2 | Precio a mano distinto al de la lista: preguntar una vez. Si se aprueba, sigue la lista. La primera vez, nada cambia solo |
| Respuesta 3 | Precio que la IA lee en una página: aprobar hasta medirlo |
| Respuesta 4 | Se conecta en «Tus conexiones», con dos partes |
| Respuesta 5 | El dueño elige la frecuencia al conectar. La página del negocio piloto pasa a este módulo, con una revisión por defecto |
| Corrección 1 | Esa página es la que ya se usó para cargar los productos |
| Corrección 2 | La épica de la biblioteca de fotos y videos se une a esta, en una sola |
| Corrección 3 | Hay que saber de dónde vino cada pieza |

---

## A. Orden de entregas

| # | Entrega | Lo que gana el dueño | Historias | Cómo se comprueba | En paralelo |
|---|---|---|---|---|---|
| 0 | Mis precios, con historial y origen | Corregir una descripción ya no cambia el precio. Ve qué cambió, lo devuelve, y cada producto nuevo dice de dónde vino | CAT-01, 02, 09, 03, 04 | Se edita un producto en dos ventanas: gana el precio nuevo. Se carga un menú desde una página: cada producto dice su dirección | Con la 1 |
| 1 | Encuentro y descargo lo mío | Ve de dónde vino y dónde se usó cada cosa, y se la descarga | CON-01 · GAL-01, 02, 03, 04 | Se abre una foto usada en un Clip: aparece la publicación y se descarga en el teléfono | Con la 0 |
| 2 | Subo mi Excel | Pone al día sus productos en una sola revisión | CON-04, 05, 06 · SIN-01, 02, 03 · SUG-20, 21 | Recorrido 1, pasos 1 a 6, con un archivo inventado. Ningún precio cambia sin aprobar. Lo que no aparece solo se informa | Dentro: CON con SIN-01 |
| 3 | Lo vuelvo a subir y casi no hago nada | Los precios que ya siguen la lista cambian solos, con aviso y deshacer. Lo creado se llama siempre «publicación» | SIN-04, 05 · SUG-23, 24 · GAL-08 | Recorrido 1, pasos 7 y 8. Una prueba por cada freno | Con la 4 |
| 4 | Nada sale con algo que ya no vendo | Su lista le propone qué retirar; lo programado se detiene y le pregunta. Encuentra cualquier pieza buscando | CNT-01 a 06 · SUG-22 · GAL-05 | Se retira un producto con una publicación programada: no sale y aparece la pregunta | Con la 3 |
| 5 | Mi página se revisa sola | Se entera de los cambios sin acordarse | CON-07 a 12 · SIN-06 | 7 revisiones con solo la tasa distinta: 7 «sin cambios», US$ 0 de IA, 0 sugerencias | CON-12 con CON-09 |
| 6 | Mi enlace y mis datos al día | Actualiza desde su enlace de Google o de Excel sin subirlo, y le avisan si su horario o dirección no coinciden con su página | CON-13, 14, 15 · SUG-25 | Se cambia un precio en la hoja y llega en la revisión siguiente. Se cambia el horario en una página de prueba: aparece una sugerencia y nada cambia solo | CON con SUG-25 |
| 7 | Mis inmuebles | Ficha, estado, y deja de ofrecer lo vendido | CAT-05, 06, 07, 08 · CON-16 · SIN-07, 08 · CNT-07 | Recorrido 2 completo. Una heladería no ve nada de inmuebles | CAT-05 con CAT-06 |
| 8 | Mi hoja privada; después, Shopify | Conecta su cuenta sin compartir la lista por enlace | CON-17 | Solo tras CON-15 con cuentas reales | — |
| — | Sin entrega fija | Menos trabajo para ordenar su Galería | GAL-06, 07 | Solo con medición y costo aprobado (GAL-06) o con evidencia (GAL-07) | — |

| Entrega | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | Sin fecha | Total |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Historias | 5 | 5 | 8 | 5 | 8 | 7 | 4 | 8 | 1 | 2 | **53** |
| De ellas, Galería | 0 | 4 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 2 | 8 |

- **MVP = entregas 0 a 5**, sin contar las GAL. La 4 va antes que la 5, porque la página propondrá retiros sin que nadie esté mirando `[D]`.
- **Las GAL no estaban en el MVP del pedido.** Van en paralelo: si una se atrasa, la entrega sale igual. En la 1, CON-01 no las espera.
- **Los retiros llegan en la entrega 4, no en la 2.** Así nadie aprueba uno antes de que Qualify sepa detener lo programado.
- **De la 6 en adelante, el orden es recomendación nuestra.** El fundador no respondió esa parte.
- **Shopify no tiene historia todavía:** no hay evidencia de demanda y depende de CON-15.

**Las tres primeras:** CAT-01, porque sin ella cada guardado puede devolver un precio viejo · CAT-02, porque sin historial no hay deshacer ni se sabe quién escribió cada precio · CAT-09, porque el origen que no se guarda al crear ya no se puede recuperar.

---

## Criterios comunes a todas las historias

No se repiten abajo, pero se comprueban siempre:

- **Separación entre negocios.** Dado dos negocios con datos, cuando uno consulta, entonces solo ve lo suyo. Hay una prueba automática con dos negocios.
- **Repetir no duplica.** Dado un trabajo ejecutado dos veces, cuando termina, entonces el resultado es el mismo que con una.
- **Pantallas.** Dado un ancho de 360 px, cuando se usa cualquier paso, entonces no hay desplazamiento lateral y los botones miden 44 px o más.
- **Textos** en español sencillo, sin palabras en inglés. «Sugerencias» no se usa como nombre de esta función en pantalla: ya nombra al botón del asistente.

**Prioridad** (`docs/formato-tickets-meegle.md`): P0 producción caída o cliente frenado · P1 bloquea otro trabajo o va esta semana · P2 normal · P3 cuando haya hueco. No hay ninguna P0.
**Tamaño, con pruebas** `[S]`: S, menos de 300 líneas · M, 300 a 900 · L, más de 900.

---

## B y C. Bloques e historias

## Bloque 1 · Conectores

**Objetivo del dueño:** conectar su lista o su página una sola vez y saber si sigue funcionando.

**Dentro:** «Tus conexiones», fuentes, lecturas, frecuencia, pausa, reintentos, desconexión, Excel/CSV y página web. El cargador del menú de WhatsApp se queda y comparte el lector.
**Fuera:** crear o cambiar productos; elegir qué columna es cuál; mover Instagram, WhatsApp, anuncios o TikTok a otra herramienta; las visitas de la página, que se quedan donde están (Configuración y Resultados).
**Fuera, hallazgo aparte:** la pantalla de visitas promete actualizarse sola cada día y solo lee cuando alguien la abre (`Qualify/clarity_vm.py:77`). Pide su propio ticket.
**Depende de:** ninguno para empezar. Sincronización lo usa. Solo CON-11 espera a otros bloques.

| Riesgo | Mitigación |
|---|---|
| La tasa del día parece un cambio y se paga una lectura diaria | CON-08 y su prueba de 7 revisiones |
| Una lectura a medias se toma como completa | `completa` es obligatorio, sin valor por defecto (CON-04) |
| Un archivo enorme afecta la creación de videos | Topes y medición de memoria antes de encender (CON-05) |
| El dueño confunde «Tus redes» con «Tus listas y tu página» | Dos partes con su frase; revisión de UX (CON-01) |
| Se lee solo algo que el dueño no vio | En pausa hasta su primera revisión (CON-11) |
| Se elige herramienta con datos simulados | CON-15 usa cuentas reales y necesita un sí aparte |

**Códigos:** CON-02 y CON-03 no se usan. Eran de un tema que quedó fuera; el resto conserva su número.

#### CON-01 · Conexiones: «Tus conexiones», con una parte para redes y otra para listas y página
**P1 · M · Entrega 1 · UX, UI · Depende de: — · Ticket: nuevo**
Como dueño, quiero ver en un solo lugar todo lo que conecté, para no buscar en dos pantallas.
- Dado el menú, cuando lo abro, entonces la entrada dice «Tus conexiones» y lleva a la misma dirección de hoy; los enlaces viejos siguen funcionando.
- Dada la pantalla, cuando entro, entonces veo «Tus redes», con «Donde publicas y te escriben».
- Dado que ya se puede conectar una lista (entrega 2), cuando entro, entonces veo también «Tus listas y tu página», con «De donde salen tus productos y precios». Antes de eso, esa parte no aparece vacía.
- Dadas mis cuentas ya conectadas, cuando cambia la pantalla, entonces siguen conectadas, sin pedirme nada.
- Dado que TikTok está apagado, cuando entro, entonces no aparece, como hoy.
- Dado el texto de la pantalla, cuando nombra Facebook, entonces no promete publicar ahí: hoy solo se publica en Instagram (sección D).
- Dado que una de las dos partes no carga, cuando entro, entonces la otra se ve y la que falló ofrece «Intentar de nuevo» (propuesto).

*Evidencia:* respuesta 4 `[F]`, diseño D1. *Coordinar con* m-24854870, que cambia esa misma entrada del menú.

#### CON-04 · Conectores: guardar fuentes y lecturas, y decir siempre si se leyó todo
**P1 · M · Entrega 2 · Backend · Depende de: — · Ticket: nuevo (parte del ticket SUG-03)**
Como dueño, quiero que Qualify distinga «no está» de «no pude leer», para no perder productos por una falla.
- Dadas dos revisiones programadas a la misma hora, cuando corre el trabajo periódico, entonces cada fuente se lee una vez, y un video en proceso no la hace esperar.
- Dada cualquier lectura, cuando termina, entonces trae uno de los seis resultados del contrato y dice si fue completa. Si falta ese dato, la prueba del contrato falla.
- Dada una falla a mitad de camino, cuando termina, entonces queda como leída y no completa, con lo que sí llegó, y la próxima vez se lee de nuevo.
- Dado que la fuente responde otra cosa con apariencia de éxito, cuando se lee, entonces nunca queda como leída.
- Dada una falla temporal, cuando la fuente pide esperar, entonces se agenda el reintento y no se crea una segunda lectura.
- Dado un conector nuevo, cuando se agrega, entonces pasa las pruebas T1 a T9 del diseño sin tocar archivos fuera de Conectores, salvo su tarjeta.
- Dado el código de Conectores, cuando intenta usar Catálogo, Sincronización o Contenido, entonces falla la prueba de capas.

*Evidencia:* pedido, concepto 1 y reglas; diseño §3.1, §2.2 y §8.3. Aquí nace el trabajo periódico que lee las fuentes: hoy no existe ninguno.

#### CON-05 · Conectores: leer la lista del dueño en Excel o CSV
**P1 · M · Entrega 2 · Backend, plataforma · Depende de: CON-04 · Ticket: SUG-04 (m-25414890)**
Como dueño, quiero subir la lista que ya tengo, para no escribir mis productos otra vez.
- Dado un `.xlsx` o `.csv` válido, cuando termino de elegir columnas, entonces solo se guardan esas y el archivo se borra; si no termino, se borra a las 24 horas (G7).
- Dada una fórmula sin resultado guardado, cuando se lee, entonces queda un error en esa celda; nunca cero ni vacío.
- Dado un archivo de más de 5 MB, 50 MB descomprimido, 5.000 filas o 50 columnas `[S]`, cuando lo subo, entonces se rechaza antes de abrirlo entero y veo cuál es el límite.
- Dado un `.xls`, un `.ods` o un archivo con contraseña, cuando lo subo, entonces leo «Guarda el archivo como .xlsx, sin contraseña, y súbelo de nuevo.».
- Dado un video en proceso, cuando llega una lista, entonces la lista no espera, y la memoria medida queda por debajo de 768 MB antes de encenderlo.

*Evidencia:* pedido, MVP; diseño §7.1. Usa `openpyxl` y `defusedxml`, dos librerías de Python que hoy no están en `uv.lock`.

#### CON-06 · Conexiones: subir mi lista, elegir el recordatorio y desconectarla sin perder productos
**P1 · M · Entrega 2 · UI, backend · Depende de: CON-01, CON-04, CON-05 · Ticket: nuevo (parte del ticket SUG-05)**
Como dueño, quiero que me recuerden actualizar mi lista, para no quedarme con precios viejos.
- Dado que subo una lista, cuando termino, entonces elijo «Recuérdame subirlo»: «Cada semana», «Cada mes» (ya marcado) o «No me recuerdes».
- Dado que llega la fecha, cuando entro a Qualify, entonces leo «Tu lista es del 3 de diciembre. ¿Cambió algo?», con la fecha real. No sale ningún mensaje por fuera de la app.
- Dado que cambio el recordatorio, cuando vuelvo a entrar, entonces rige el nuevo.
- Dado que desconecto la lista, cuando confirmo, entonces leo «Tus productos se quedan. Ya no se actualizarán solos» y no se borra ni se oculta ninguno.
- Dado que ya tengo 3 fuentes `[S]`, cuando intento otra, entonces no se crea y leo por qué.

*Evidencia:* respuesta 5 `[F]`; pedido, «desconectar una fuente no borra productos»; diseño §3.6.

#### CON-07 · Conectores: leer la página web diciendo si leyó todo y en qué moneda
**P1 · M · Entrega 5 · Backend · Depende de: CON-04 · Ticket: SUG-09 (m-25414891)**
Como dueño con página, quiero que Qualify la lea con cuidado, para que no me proponga errores.
- Dado el lector de hoy, cuando se mueve a un lugar común, entonces cargar el menú de WhatsApp da el mismo resultado y conserva sus protecciones de red.
- Dada una página más larga que el límite, cuando se lee, entonces queda como no completa, con el motivo.
- Dado un producto con precio en pesos, dólares y bolívares, cuando mi moneda es pesos, entonces se lee solo el precio en pesos.
- Dado un producto con precio solo en otra moneda, cuando se lee, entonces no hay precio propuesto y leo «Este producto solo tiene precio en dólares en tu página». Nunca se convierte.
- Dada una página con datos estructurados, cuando se lee, entonces se usan antes que la IA y quedan marcados como exactos. Si ahí el precio está en otra moneda y el mío solo aparece en el texto, ese precio cuenta como leído por IA y se aprueba.
- Dado un dato leído por IA, cuando se guarda, entonces lleva la frase de la página de donde salió.

*Evidencia:* diseño §3.1, §3.6 y D5. Límites de hoy: `packages/api/src/qualify_api/whatsapp/menus/import_ai.py`.

#### CON-08 · Conectores: que la tasa del día no cuente como un cambio en la página
**P1 · M · Entrega 5 · Backend · Depende de: CON-07 · Ticket: nuevo (parte del ticket SUG-10)**
Como dueño, quiero que me avisen solo si cambió algo mío, para no revisar falsas alarmas.
- Dada la misma página con solo la tasa distinta, cuando se revisa 7 veces, entonces hay 7 «sin cambios», US$ 0 de IA y ninguna sugerencia.
- Dado que cambia un precio en pesos, cuando toca la revisión siguiente, entonces se detecta.
- Dadas las tres monedas en la misma línea, cuando cambian solo dólares y bolívares, entonces sigue siendo «sin cambios».
- Dado un nombre o precio de la última lectura que ya no está en la página, cuando se revisa, entonces no puede decir «sin cambios».
- Dados 30 días sin una lectura completa `[S]`, cuando toca revisar, entonces se lee completa aunque parezca igual.

*Evidencia:* diseño §3.6, «La trampa de la huella».

#### CON-09 · Conexiones: revisar los productos de mi página con la frecuencia que elija
**P1 · L · Entrega 5 · Backend, UI · Depende de: CON-04, CON-07, CON-08 · Ticket: SUG-10 (m-25414899), con la frecuencia del ticket SUG-06**
Como dueño, quiero elegir cada cuánto se revisa mi página, para no acordarme de hacerlo.
- Dada la dirección que ya escribí en los datos de mi negocio, cuando conecto mi página, entonces se usa esa, sin guardar otra copia.
- Dado que conecto mi página, cuando elijo la frecuencia, entonces veo «Todos los días» (ya marcado), «Una vez a la semana» y «Solo cuando yo lo pida». No existe «cada hora».
- Dada la frecuencia diaria, cuando llega la madrugada de mi negocio, entonces se lee una vez; con «Solo cuando yo lo pida», nunca sola.
- Dado que toco «Revisar ahora», cuando ya lo hice 5 veces hoy, entonces no se lee otra vez y veo cuándo puedo volver a hacerlo.
- Dada una falla temporal, cuando se repite, entonces reintenta a 1, 5, 15 y 60 minutos; a la quinta dice «Necesita tu atención» y baja a un intento diario; a los 14 días se pausa con aviso. Mis productos siguen igual (G1).
- Dada una página que ya no existe o niega el acceso, cuando falla dos veces seguidas, entonces dice «Necesita tu atención» y no insiste.
- Dado el tope de US$ 1 de IA al mes `[S]`, cuando se alcanza, entonces no se llama más a la IA y la tarjeta dice hasta cuándo.
- Dado que cargué mi menú de WhatsApp desde una página, cuando termino, entonces me ofrece «¿Reviso tu página cada tanto?» (propuesto). Si acepto, queda conectada en «Tus listas y tu página», sin pedirme la dirección otra vez. Si no, el cargador funciona como hoy.

*Evidencia:* respuesta 5 `[F]`; diseño §3.6 y §3.7. El cargador de hoy lee una página, foto o PDF una sola vez y no guarda la dirección (`packages/api/src/qualify_api/whatsapp/menus/import_ai.py`, `Qualify/whatsapp_menu_provider.py:754-813`). La pausa por 30 días sin entrar queda fuera (G8).

#### CON-10 · Tu página web: preguntar antes de leer productos, y cuando cambie la dirección
**P2 · S · Entrega 5 · UI, backend · Depende de: CON-09 · Ticket: nuevo**
Como dueño, quiero decidir si leen mi página, para que nadie traiga productos sin mi permiso.
- Dado que solo escribí mi página, cuando abro la tarjeta, entonces leo «¿Traemos tus productos de ahí?», con «Conectar» y «No, gracias». Sin ese toque no se lee.
- Dado que toco «No, gracias», cuando vuelvo a entrar, entonces no me lo pregunta de nuevo.
- Dado que cambio la dirección de mi página, cuando toca revisar, entonces queda en pausa y leo «Cambiaste tu página. ¿Leemos los productos de la nueva?».
- Dado que respondo que no a la dirección nueva, cuando pasan los días, entonces sigue en pausa y mis productos no cambian.

*Evidencia:* diseño §3.7.

#### CON-11 · Conexiones: conectar la página con la que el negocio piloto ya cargó sus productos
**P1 · M · Entrega 5 · Backend, producto · Depende de: CON-09, SIN-06, CNT-02, CAT-09 · Ticket: nuevo (sin detalles del cliente)**
Como negocio piloto, quiero que la página de donde cargué mis productos quede conectada, para que se mantengan al día sin volver a cargarlos.
- Dada la página que ya está en los datos del negocio, cuando se conecta, entonces aparece en «Tus listas y tu página», en la moneda del negocio, asignada en «Todos los días» de madrugada y **en pausa**.
- Dada la primera lectura, cuando termina, entonces **ninguna fila de productos cambió**: los de nombre igual se proponen juntos para enlazar y los parecidos se preguntan uno por uno.
- Dado un producto activo que no está en la página, cuando termina la lectura, entonces sigue a mano y no se propone retirarlo: la pregunta «¿En esta lista está todo lo que vendes?» empieza en «No».
- Dado un producto archivado, cuando aparece en la página, entonces no se toca ni se crea de nuevo.
- Dado un producto con otro precio en la página, cuando reviso, entonces me pregunta una vez.
- Dado que confirmo el enlace, cuando abro la ficha, entonces su origen dice «Tu página web», marcado como «Lo confirmaste tú» (propuesto). Sin mi sí, sigue en «No lo sabemos».
- Dado que ya vi en Galería qué se va a traer e hice la primera revisión, cuando digo que sí, entonces se quita la pausa. Antes no se lee nada solo.
- Dado el comando que lo prepara, cuando corre primero como ensayo, entonces muestra lo que haría sin escribir; si se repite, sigue habiendo una sola fuente.
- Dado que se desconecta, cuando termina, entonces los productos siguen ahí, con lo que el dueño ya aprobó.

*Evidencia:* respuesta 5 y corrección 1 `[F]`; diseño §3.7. Es un comando por negocio, no un cambio de la base para todos. Que esos productos vinieran de la página lo dice el fundador; ningún registro lo prueba, porque el cargador no guarda el origen (CAT-09).

#### CON-12 · Lector de página: medir cuántos precios acierta antes de soltarlos
**P2 · M · Entrega 5 · Datos · Depende de: CON-07 · Ticket: SUG-11 (m-25414896)**
Como fundador, quiero saber cuánto se equivoca el lector, para decidir si sus precios se aplican solos.
- Dadas páginas reales de al menos 5 negocios y 200 precios `[S]`, con promociones y varias monedas, cuando se comparan con lo que revisó una persona, entonces se informan aciertos y errores, por tipo.
- Dado 99 % de aciertos o más **y ningún precio equivocado que pase los frenos** `[S]`, cuando el fundador lo aprueba, entonces se cambia **un** ajuste. Sin su sí, todo precio leído por IA se sigue aprobando.
- Dado un resultado menor, cuando termina la medición, entonces nada cambia para el dueño.
- Dada la medición, cuando termina, entonces costo y calidad reales quedan en `docs/modelos-generativos/`.

*Evidencia:* respuesta 3 `[F]`; diseño D5. El umbral cambia frente al ticket (G5).

#### CON-13 · Conectores: leer un archivo que está en una dirección web
**P2 · M · Entrega 6 · Backend, UI · Depende de: CON-05, CON-09 · Ticket: SUG-06 (m-25414895)**
Como dueño, quiero dar el enlace de mi lista, para no subirla cada vez.
- Dado un enlace directo a un `.xlsx` o `.csv`, cuando lo conecto, entonces se lee igual que un archivo subido, con las tres frecuencias de CON-09.
- Dado que el archivo no cambió, cuando toca revisar, entonces queda «sin cambios».
- Dado un enlace que abre una página y no un archivo, cuando lo pego, entonces no se conecta y leo cómo subir el archivo.
- Dado un enlace que deja de existir, cuando falla dos veces seguidas, entonces dice «Necesita tu atención» y mis productos siguen igual.
- Dada cualquier falla, cuando se registra, entonces el enlace completo no aparece en los registros.

*Evidencia:* pedido, «Fase 2: resincronización periódica»; diseño §7.2.

#### CON-14 · Conectores: leer una hoja de Google compartida por enlace
**P2 · M · Entrega 6 · Backend, plataforma, UI · Depende de: CON-13, CON-15 (parte de la clave) · Ticket: SUG-07 (m-25414897)**
Como dueño, quiero pegar el enlace de mi hoja, para seguir usándola como siempre.
- Dado un enlace compartido, cuando lo pego, entonces veo mis pestañas y elijo una; cambiarle el nombre después no rompe nada.
- Dada una hoja privada, cuando la pego, entonces leo «No pudimos abrir tu lista. En Google toca Compartir, elige “Cualquier persona con el enlace” como Lector y pega el enlace de nuevo.».
- Dado que dejo de compartirla, cuando falla dos veces seguidas, entonces dice «Necesita tu atención» y no cambia ningún producto ni sugerencia.
- Dada una hoja con celdas numéricas, cuando se lee, entonces sus precios cuentan como exactos.

*Evidencia:* pedido, «Fase 2: Google Sheets». Necesita una clave nueva de Google en producción.

#### CON-15 · Conectores: probar con cuentas reales de Google
**P2 · S (tope: 2 días y medio) · Entrega 6, antes de CON-14 · Arquitectura · Depende de: un sí aparte del fundador · Ticket: SUG-00 (m-25414885)**
Como fundador, quiero ver resultados con cuentas reales antes de elegir herramienta, para no construir sobre un supuesto.
- Dado que el fundador **no** ha dicho que sí a esta prueba, cuando alguien toma el ticket, entonces no se crean cuentas ni permisos.
- Dada una hoja compartida por enlace, cuando se lee con una clave, entonces queda anotado qué responde compartida, privada y borrada.
- Dados dos clientes de prueba, cuando uno quita el acceso, entonces la lectura dice «sin acceso», no se cierra ninguna sugerencia y el otro sigue igual.
- Dado el permiso que se pide, cuando se conecta, entonces queda anotado si alcanza solo al archivo elegido y si sigue vivo a los 8 días.
- Dado que se cumple el tope, cuando no hay resultado, entonces se para y se informa qué falta.

*Evidencia:* pedido, «Spike». **Lo hecho hasta hoy fue con un Google simulado; no se ha elegido herramienta.** Una que necesite un proceso nuevo en el servidor también requiere el sí del fundador. No frena el MVP.

#### CON-16 · Conectores: leer precios de inmuebles y la palabra «vendido» en una página
**P2 · S · Entrega 7 · Backend · Depende de: CON-07 · Ticket: nuevo**
Como asesor, quiero que lean bien mis inmuebles, para no corregir cada precio.
- Dado un precio de $ 1.250.000.000, cuando se lee, entonces llega completo.
- Dado un inmueble que dice «Vendido», cuando se pide su estado, entonces llega esa palabra y la frase de la página.
- Dado un inmueble sin estado escrito, cuando se lee, entonces el estado llega vacío: no se supone «disponible».
- Dadas las páginas de productos de CON-07, cuando se repiten sus pruebas, entonces dan lo mismo.

*Evidencia:* diseño §6.2.

#### CON-17 · Conectores: hoja privada de Google o Excel en una cuenta de Microsoft
**P3 · L · Entrega 8 · Backend, UI · Depende de: CON-14, CON-15 y la elección del fundador · Ticket: SUG-15 (m-25414901)**
Como dueño, quiero conectar mi cuenta, para no compartir mi lista por enlace.
- Dado que elijo un archivo, cuando doy permiso, entonces Qualify solo entra a ese archivo.
- Dado que quito el permiso, cuando toca revisar, entonces leo «Perdimos el acceso a tu hoja. Vuelve a conectarla» y no se cierra ninguna sugerencia.
- Dado que desconecto, cuando confirmo, entonces se borra el permiso guardado y mis productos se quedan.
- Dada la herramienta elegida, cuando se cambia por otra, entonces no cambia nada fuera de Conectores.

*Evidencia:* pedido, fase 2 y 3. La demanda es **hipótesis**.

---

## Bloque 2 · Sincronización

**Objetivo del dueño:** elegir en Galería qué datos usar y que Qualify entienda su lista.

**Dentro:** elegir fuente, columnas y moneda; reconocer productos; frenos; qué se aplica solo.
**Fuera:** leer archivos o páginas; mostrar y aprobar sugerencias; guardar claves.
**Depende de:** Conectores (lecturas) y Catálogo (historial y escritura). SIN-04 espera a SUG-20; SIN-08, a CNT-07.

| Riesgo | Mitigación |
|---|---|
| Une dos productos distintos y cambia el precio equivocado | Claves en orden y, si no es seguro, pregunta (SIN-02) |
| Una lista mal subida retira medio catálogo | Lista completa declarada, freno del 30 % y aprobación (SIN-03, SUG-22) |
| Un precio mal leído llega a un cliente | Frenos, aviso y deshacer (SIN-04, SUG-23) |
| El dueño dice «es mi lista completa» sin serlo | Pregunta clara y freno; se puede cambiar después |

#### SIN-01 · Galería: elegir qué datos usar de una lista ya conectada
**P1 · L · Entrega 2 · UX, UI, backend · Depende de: CON-05, CON-06 · Ticket: nuevo (parte de los tickets SUG-03 y SUG-05)**
Como dueño, quiero decir qué columna es el precio y cuál el nombre, para que Qualify entienda mi lista.
- Dado que no tengo listas, cuando toco «Traer de una lista o de tu página» en Galería, entonces voy a «Tus listas y tu página» y, al conectar, vuelvo al mismo paso.
- Dada una dirección de regreso que no está en la lista permitida, cuando termino de conectar, entonces vuelvo a Galería y a ningún otro lugar.
- Dada mi lista, cuando elijo las columnas, entonces ya viene una propuesta y puedo cambiarla. Sin nombre no puedo seguir.
- Dada la columna de precio, cuando sigo, entonces confirmo la moneda viendo 3 productos míos con su precio.
- Dada la pregunta «¿En esta lista está todo lo que vendes?», cuando respondo que no, entonces nunca se me propone retirar lo que falte.
- Dada una heladería, cuando recorre estos pasos, entonces no ve ninguna opción de inmuebles.

*Evidencia:* pedido, concepto 2; diseño §3.2 y D1.

#### SIN-02 · Sincronización: reconocer qué productos de la lista ya tengo
**P1 · L · Entrega 2 · Backend · Depende de: SIN-01, CAT-02 · Ticket: SUG-03 (m-25414888)**
Como dueño, quiero que reconozca mis productos, para no terminar con repetidos.
- Dada una columna de código, cuando se compara, entonces manda el código; si no hay, el nombre completo con su presentación, sin importar mayúsculas ni tildes.
- Dados «Pan» y «Pan de queso», cuando se comparan, entonces no se unen; un parecido solo pregunta «¿Es el mismo producto con otro nombre?».
- Dadas dos filas con la misma clave, cuando se comparan, entonces no cambian ningún precio ni proponen retiros.
- Dada la primera lista, cuando termina la comparación, entonces confirmo los vínculos juntos y **ningún precio cambió solo**.
- Dado un producto que ya había retirado, cuando aparece en la lista, entonces se reconoce y no se crea otro.
- Dado un producto vinculado, cuando abro su ficha, entonces dice qué lista sigue y cuándo se vio ahí por última vez. Su origen (CAT-09) no cambia por enlazarlo.
- Dado un producto oculto a medio crear, cuando aparece en la lista, entonces se reconoce, no se crea otro y no se trata como retirado.

*Evidencia:* pedido, decisión 3 y regla de procedencia; respuesta 2 `[F]`; diseño D3. Hoy «a medio crear» y «retirado» usan la misma marca (`packages/api/src/qualify_api/catalog/service.py:410`): el historial de CAT-02 los distingue (G13).

#### SIN-03 · Sincronización: frenar cuando la lista viene rara
**P1 · M · Entrega 2 · Backend · Depende de: SIN-02 · Ticket: nuevo (parte del ticket SUG-03)**
Como dueño, quiero que Qualify se detenga si algo no cuadra, para que un mal archivo no dañe mis productos.
- Dado que falta más del 30 % de los productos vinculados, con un mínimo de 5 `[S]`, cuando termina la lectura, entonces no se aplica nada, tampoco precios, y leo «En tu página encontramos 3 de 40 productos. ¿Los quitaste?», con mis números y el nombre de mi fuente.
- Dado que mi lista ya no tiene la columna de precio, cuando la subo, entonces no se compara nada y leo «Tu lista ya no tiene la columna Precio. ¿Cuál la reemplaza?».
- Dada una lectura fallida, a medias o con cero filas, cuando termina, entonces hay 0 retiros nuevos y las sugerencias abiertas siguen iguales, salvo las de filas que sí se leyeron.
- Dado que elijo la columna nueva, cuando confirmo, entonces se compara sin volver a subir el archivo, si no pasaron 24 horas; después, me pide subirlo otra vez (G7).

*Evidencia:* pedido, «Una lectura fallida o incompleta nunca se interpreta como bajas» y recorrido 3; diseño §3.5 y §6.3.

#### SIN-04 · Sincronización: aplicar solos los precios que ya siguen mi lista
**P1 · M · Entrega 3 · Backend · Depende de: SIN-02, SIN-03, CAT-01, CAT-02, SUG-20, y la firma del ADR 53 · Ticket: nuevo (parte del ticket SUG-03)**
Como dueño, quiero que los precios de mi lista cambien solos, para no aprobar lo mismo cada semana.
- Dado un precio que escribí a mano, cuando la lista trae otro, entonces se me pregunta una vez y no se aplica.
- Dado que lo aprobé, cuando la lista trae otro precio exacto sin frenos, entonces se aplica solo.
- Dado que lo edito a mano después, cuando la lista cambia, entonces vuelve a preguntar.
- Dado un salto mayor al 30 %, un primer precio, un precio en cero, vacío, sin moneda o ambiguo, una promoción, un vínculo dudoso o más de la mitad de los precios cambiados con un mínimo de 10 `[S]`, cuando se compara, entonces es sugerencia. Hay una prueba por freno.
- Dado un precio leído por IA, cuando cambia, entonces siempre es sugerencia, aunque ese precio ya siga la página.
- Dado que SUG-23 no está encendida, cuando se compara, entonces ningún precio se aplica solo.

*Evidencia:* respuestas 2 y 3 `[F]`; diseño D4 y D5.

#### SIN-05 · Sincronización: una sola lista manda en el precio de cada producto
**P2 · S · Entrega 3 · Backend, UI · Depende de: SIN-04 · Ticket: nuevo**
Como dueño con lista y página, quiero que mande una sola, para que el precio no vaya y venga.
- Dado un producto en dos fuentes, cuando traen precios distintos, entonces solo la que manda puede cambiarlo.
- Dado ese caso, cuando elijo la otra, entonces manda desde la siguiente lectura.
- Dado un producto que falta en una fuente, cuando la otra activa lo trae, entonces no se propone retirarlo.
- Dado que desconecto la que manda, cuando la otra trae un precio distinto, entonces se pregunta; no se aplica solo.

*Evidencia:* pedido, «un catálogo puede recibir datos de varias fuentes»; diseño §3.5. El último criterio es interpretación nuestra `[S]`. Quién manda en el precio no es lo mismo que el origen: el origen dice de dónde vino la pieza y no cambia (CAT-09).

#### SIN-06 · Galería: elegir qué traer de mi página web
**P1 · M · Entrega 5 · UI, backend · Depende de: SIN-01, SIN-02, CON-07 · Ticket: nuevo (parte del ticket SUG-10)**
Como dueño con página, quiero elegir qué datos traer, para usarla igual que una lista.
- Dada mi página conectada, cuando la elijo en Galería, entonces escojo qué datos traer, sin ver columnas.
- Dada una página con dos monedas, cuando confirmo la mía, entonces veo 3 productos de ejemplo; un «$» que no se puede distinguir se pregunta.
- Dada la primera lectura, cuando termina, entonces todo llega por aprobar.
- Dado que no elegí datos en Galería, cuando llega la madrugada, entonces no se leen productos y no se gasta.
- Dada la misma pantalla de revisión, cuando la uso con una lista o con la página, entonces es la misma: agregar la página no creó otra.

*Evidencia:* pedido, «Agregar una fuente no debe cambiar Galería»; diseño §3.2 y §6.1.

#### SIN-07 · Sincronización: traer inmuebles y su estado desde una lista de Excel
**P2 · M · Entrega 7 · Backend, UI · Depende de: SIN-01, SUG-21, CAT-07 · Ticket: SUG-14 (m-25414900)**
Como asesor, quiero subir mi lista de inmuebles, para no crearlos uno por uno.
- Dado un negocio inmobiliario, cuando trae una lista, entonces puede elegir «Producto» o «Inmueble»; un negocio como una heladería nunca ve esa pregunta.
- Dados 25 inmuebles, cuando se lee la lista, entonces hay 25 por aprobar y ninguna ficha creada.
- Dado un inmueble que la lista marca «vendido», cuando se lee, entonces se propone; el estado no cambia solo.
- Dado que ya lo marqué a mano, cuando la lista lo confirma, entonces la sugerencia se cierra sola.
- Dada una palabra de estado desconocida, cuando conecto la lista, entonces me pregunta a cuál equivale.

*Evidencia:* pedido, tipos; diseño §3.2.

#### SIN-08 · Sincronización: traer inmuebles desde la página y preguntar si uno se vendió
**P2 · M · Entrega 7 · Backend, UI · Depende de: SIN-06, SIN-07, CON-16, CNT-07 · Ticket: nuevo**
Como asesor, quiero que me pregunten cuando un inmueble desaparezca de mi página, para dejar de ofrecerlo a tiempo.
- Dada mi página, cuando elijo «Inmueble», entonces los que encuentre llegan por aprobar, sin cambiar el lector.
- Dado un inmueble ausente en 3 lecturas completas seguidas `[S]`, cuando ocurre la tercera, entonces leo «¿Se vendió o lo quitaste?». Nunca se marca vendido solo.
- Dada esa pregunta y una publicación programada, cuando abro «Tu semana», entonces también la veo ahí.
- Dada una página que no responde, cuando falla, entonces no suma ninguna ausencia.

*Evidencia:* pedido, recorrido 2; diseño §6.2. Ningún ticket viejo la cubría: el ticket SUG-10 dejaba fuera el estado desde la web.

---

## Bloque 3 · Sugerencias

**Objetivo del dueño:** ver solo lo que cambió, decidir en un toque y no encontrar preguntas viejas.

**Dentro:** ciclo de vida, revisión en Galería, retiros, avisos, deshacer y vencimiento.
**Fuera:** «Qualify te sugiere», el botón «Sugerencias» del asistente y las publicaciones detenidas (Contenido).
**Depende de:** Sincronización (qué cambió) y Catálogo (escribir e historial). SUG-22 espera a Contenido, que detiene lo programado.

| Riesgo | Mitigación |
|---|---|
| Dos cosas con el mismo nombre en pantalla | Nombre provisional «Cambios por revisar», por validar con UX |
| Se acumulan preguntas viejas | Cierre con motivo y vencimiento (SUG-20, 24) |
| Aprobar un retiro sin ver qué afecta | Muestra lo programado; sin lotes mezclados (SUG-22) |
| Aprobar dos veces | Se aplica una y la otra lo dice (SUG-20) |

#### SUG-20 · Sugerencias: una por dato, que se cierra sola cuando deja de aplicar
**P1 · M · Entrega 2 · Backend · Depende de: SIN-02, CAT-02 · Ticket: nuevo (parte del ticket SUG-03)**
Como dueño, quiero que lo que ya no aplica desaparezca, para revisar solo lo que importa.
- Dado un producto y un dato, cuando llegan dos valores seguidos, entonces queda una sola sugerencia abierta y la anterior dice «reemplazada».
- Dada una sugerencia abierta, cuando ocurre cada motivo de cierre del contrato (ya coincide, reapareció, producto retirado, ya no está en la fuente, fuente desconectada), entonces se cierra con ese motivo. Hay una prueba por motivo.
- Dada una lectura fallida o sin acceso, cuando termina, entonces ninguna se cierra y leo «No pudimos volver a revisar desde el 20 de diciembre», con la fecha real.
- Dado que toco «Dejar como está», cuando la lista repite el valor, entonces no vuelve; cuando trae otro, sí.
- Dado que apruebo un precio que cambió mientras lo miraba, cuando confirmo, entonces no se aplica y veo el valor de ahora.
- Dadas dos aprobaciones a la vez, cuando se guardan, entonces se aplica una y la otra dice «Ya estaba aplicado».

*Evidencia:* pedido, concepto 3; diseño §3.3. `inmueble_vendido` se prueba en CAT-07 y `vencida` en SUG-24.

#### SUG-21 · Galería: revisar los cambios de mi lista desde el celular
**P1 · L · Entrega 2 · UX, UI · Depende de: SIN-01, SUG-20 · Ticket: SUG-05 (m-25414894)**
Como dueño, quiero revisar los cambios entre clientes, para terminar en pocos minutos.
- Dada una lista comparada, cuando entro, entonces veo el resumen: «8 ya están, 4 nuevos, 2 con otro precio, 1 no aparece», con mis números.
- Dado un precio distinto, cuando lo abro, entonces veo el de Qualify, el de la lista y de qué fila salió, con «Cambiar precio» y «Dejar como está».
- Dados varios nuevos, cuando los selecciono, entonces los agrego juntos y veo cuántos quedaron y cuáles no.
- Dado un producto que no aparece en mi lista, cuando reviso, entonces lo veo como información, sin botón para retirarlo (llega en SUG-22).
- Dado un cambio de descripción o categoría, cuando viene de una lista o de datos estructurados, entonces se propone; si lo leyó la IA en un producto que ya tengo, no (G2).
- Dado un producto nuevo que apruebo, cuando se crea, entonces guarda esa lista como su origen, y su precio ya la sigue (G11).
- Dado un dato leído por IA, cuando lo abro, entonces veo la frase de mi página.
- Dado que pierdo la conexión a mitad de un grupo, cuando vuelvo, entonces lo aprobado sigue aprobado y lo demás sigue pendiente.

*Evidencia:* pedido, recorrido 1; diseño §3.3 y §6.1. Primero, el diseño de `ux-designer`. El nombre del lugar es provisional: «Cambios por revisar».

#### SUG-22 · Sugerencias: retirar un producto solo cuando es seguro y yo lo apruebo
**P1 · M · Entrega 4 · Backend, UI · Depende de: SUG-21, SIN-03, CNT-01, CNT-02 · Ticket: nuevo (parte del ticket SUG-03)**
Como dueño, quiero decidir qué dejo de vender, para que nadie quite un producto por error.
- Dado un producto ausente, cuando se cuentan lecturas completas separadas por 20 horas o más, entonces se propone retirarlo tras 1 en un archivo, 2 en un enlace y 3 en una página `[S]`. Si reaparece, vuelve a cero.
- Dado que no dije que la lista está completa, o que otra fuente lo trae, cuando falta, entonces no se propone.
- Dado un retiro propuesto, cuando lo abro, entonces veo en cuántas publicaciones programadas está, con «Quitar de mis productos» y «Dejar como está».
- Dado que lo apruebo, cuando se guarda, entonces deja de ofrecerse, no se borra y puedo devolverlo desde el historial.
- Dada una lectura «sin cambios» tras una completa, cuando termina, entonces cuenta como ausencia; tras una a medias, no.
- Dado que toco «Dejar como está», cuando sigue sin aparecer, entonces no vuelve a preguntar; solo si reaparece y vuelve a faltar.
- Dado un grupo, cuando intento mezclar nuevos con retiros, entonces no se puede.

*Evidencia:* pedido, reglas; diseño D5 y §3.5; G4 y G12.

#### SUG-23 · Galería: un solo aviso de los precios que cambiaron solos, con deshacer
**P1 · M · Entrega 3 · UI, backend · Depende de: SIN-04, CAT-02 · Ticket: nuevo (parte del ticket SUG-05)**
Como dueño, quiero enterarme de lo que cambió solo, para devolverlo si no me gusta.
- Dada una lectura que cambió precios, cuando entro, entonces veo **un** aviso: «Actualizamos 1 precio desde tu lista. Ver · Deshacer», con el número real.
- Dado que toco «Ver», cuando abre, entonces veo cada precio, antes y después.
- Dado que toco «Deshacer», cuando confirmo, entonces vuelven los precios anteriores; si yo cambié uno después, ese se queda y me dice cuál.
- Dado un precio devuelto, cuando la lista trae el mismo valor, entonces no se aplica otra vez.
- Dado que deshago dos veces, cuando termina la segunda, entonces nada más cambia.

*Evidencia:* diseño D5, «con aviso, deshacer y frenos». Sale en el mismo cambio que enciende SIN-04.

#### SUG-24 · Sugerencias: que venzan las que nadie volvió a confirmar
**P2 · S · Entrega 3 · Backend · Depende de: SUG-20 · Ticket: nuevo**
Como dueño, quiero no ver preguntas de hace meses, para confiar en las que veo.
- Dada una sugerencia con 60 días sin confirmarse `[S]`, cuando pasa el plazo, entonces se cierra como «vencida» y no cambia ningún producto.
- Dada una fuente con problemas, cuando pasan los días, entonces el plazo se detiene y sigue cuando vuelve a leerse.
- Dada una lectura «sin cambios», cuando termina, entonces confirma las sugerencias abiertas de esa fuente y el plazo vuelve a empezar.
- Dada una vencida, cuando una lectura que compara trae el mismo valor, entonces se propone de nuevo. Un archivo que el dueño vuelve a subir siempre se compara.
- Dada una rechazada o aplicada, cuando pasan 60 días, entonces no cambia.

*Evidencia:* pedido, «pueden vencer»; diseño §3.3; G3.

#### SUG-25 · Datos del negocio: sugerir horario, dirección y formas de pago según la página web
**P2 · M · Entrega 6 · Backend, UI · Depende de: SUG-20, SUG-21, CON-09 · Ticket: SUG-16 (m-25414902)**
Como dueño, quiero que me avisen si mi horario no coincide con mi página, para no dar un dato viejo.
- Dado un horario distinto en mi página, cuando se lee, entonces hay una sugerencia con la frase de la página. Nunca se aplica sola.
- Dado que la apruebo, cuando se guarda, entonces cambian los datos del negocio y leo «Listo. Tu menú de WhatsApp tiene su propio texto; revísalo también.».
- Dado que la página ya no menciona el horario, cuando se lee, entonces no se propone borrar nada.
- Dado un cambio aprobado, cuando lo deshago, entonces vuelve el dato anterior, salvo que lo haya editado después.

*Evidencia:* ticket existente; diseño §7.2 la pone en la entrega 6.

---

## Bloque 4 · Catálogo

**Objetivo del dueño:** tener una sola versión de sus productos, saber de dónde vino cada uno, qué cambió y poder devolverlo.

**Dentro:** precio con valor visto, historial, origen de cada pieza, contrato de lectura, existencias y, después, inmuebles.
**Fuera:** saber de listas o páginas; aprobar sugerencias; subir artículos a Meta sin una persona (ADR 48).
**Depende de:** ninguno para empezar. Sincronización, Contenido y Galería dependen de él.

| Riesgo | Mitigación |
|---|---|
| Un producto se crea sin que nadie sepa de dónde vino | El origen es obligatorio al crear (CAT-09) |
| Un guardado devuelve un precio automático | CAT-01 va antes que todo |
| Los inmuebles aparecen en menús y pedidos | CAT-07 no empieza hasta terminar CNT-05, CNT-06, CAT-05 y CAT-06 |
| Más archivos consultan productos por su cuenta | La lista de 21 solo puede achicarse (CAT-03) |
| Pasar una consulta cambia un resultado sin querer | Un archivo a la vez, con la misma salida antes y después |

#### CAT-01 · Catálogo: guardar un precio solo sobre el que se vio
**P1 · S · Entrega 0 · Backend, UI · Depende de: — · Ticket: SUG-01 (m-25414886)**
Como dueño, quiero que corregir una descripción no cambie mi precio, para no volver a uno viejo.
- Dado un producto abierto en $ 6.000 que otro proceso cambió a $ 6.500, cuando guardo solo la descripción, entonces queda en $ 6.500.
- Dado el mismo caso, cuando también cambio el precio, entonces no se guarda y leo «El precio cambió mientras editabas: ahora es $ 6.500. ¿Cuál dejamos?».
- Dado que cambio el precio desde «Datos clave» de una publicación, cuando otro proceso lo cambió antes, entonces aplica la misma regla.
- Dado que nadie más lo cambió, cuando guardo, entonces funciona como hoy.

*Evidencia:* `Qualify/catalog_provider.py:124`; `packages/api/src/qualify_api/catalog/service.py:451`. Diseño D4 y P1.

#### CAT-02 · Catálogo: ver qué cambió en un producto y devolverlo
**P1 · M · Entrega 0 · Backend, UI · Depende de: CAT-01 · Ticket: SUG-02 (m-25414887)**
Como dueño, quiero ver qué cambió y devolverlo, para trabajar sin miedo a equivocarme.
- Dado un cambio de precio, nombre o visibilidad, cuando se guarda, entonces quedan el valor de antes, el de después, qué lo cambió, quién y cuándo.
- Dada la ficha, cuando abro el historial, entonces leo en español quién lo cambió y tengo «Deshacer».
- Dado que deshago, cuando termina, entonces vuelve el valor anterior y se ven los dos movimientos.
- Dado que guardo sin cambiar el precio, cuando miro el historial, entonces no hay un cambio de precio.
- Dado un registro del historial, cuando la app intenta modificarlo o borrarlo, entonces no puede.
- Dado que el valor cambió después, cuando deshago, entonces no lo pisa y me lo dice.

*Evidencia:* pedido, procedencia; diseño §3.5 y P1.

#### CAT-03 · Catálogo: una sola forma de leer productos, sin decir de dónde vinieron
**P1 · M · Entrega 0 · Backend · Depende de: — · Ticket: nuevo**
Como equipo, quiero un contrato estable de producto, para que una lista nueva no obligue a tocar Crear.
- Dados los mismos productos, cuando se leen por el contrato y por el camino de hoy, entonces nombre, precio, categoría y fotos coinciden.
- Dado un producto retirado, cuando se listan los vigentes, entonces no está; cuando se pide por identificador, llega como no vigente y con motivo.
- Dado el contrato, cuando se piden productos sin decir el tipo, entonces falla.
- Dado un producto que vino de una lista, cuando se lee, entonces no aparecen origen, fuente, sugerencias ni existencias: el origen lo pide la ficha aparte (CAT-09).
- Dado un archivo nuevo que consulta la tabla de productos por su cuenta, cuando corre la prueba de capas, entonces falla. La lista inicial tiene 21 archivos y solo puede bajar.

*Evidencia:* pedido, concepto 5; diseño §3.4, §2.2 y P0. Recontados sobre `main`: siguen siendo 21.

#### CAT-04 · Catálogo: descontar existencias por el mismo camino que todo lo demás
**P2 · S · Entrega 0 · Backend · Depende de: CAT-03 · Ticket: nuevo**
Como dueño, quiero que mis pedidos descuenten bien, para no vender lo que no tengo.
- Dado un pedido confirmado, cuando se guarda, entonces las existencias bajan igual que hoy, en la misma operación.
- Dados dos pedidos a la vez por la última unidad, cuando se confirman, entonces solo uno la descuenta.
- Dado un pedido que falla al guardarse, cuando termina, entonces las existencias no cambiaron.
- Dado el código de pedidos, cuando se revisa, entonces ya no escribe la tabla de productos directamente.

*Evidencia:* diseño §5.1, «Se quedan (5)», y P1.

#### CAT-05 · Catálogo: pasar los selectores de productos a la lectura común
**P2 · S · Entrega 7 · UI, backend · Depende de: CAT-03 · Ticket: nuevo**
Como dueño, quiero elegir productos como siempre, aunque por dentro cambie la forma de leerlos.
- Dados los tres selectores del grupo L3 del diseño, cuando pasan al contrato, entonces muestran los mismos productos en el mismo orden.
- Dado un producto a medio crear, cuando abro un selector, entonces sigue oculto, como hoy.
- Dado un error de lectura, cuando abro el selector, entonces veo un mensaje y no una lista vacía.
- Dado el cambio, cuando termina, entonces la lista de la prueba de capas baja en 3.

*Evidencia:* diseño §5.2, P4.

#### CAT-06 · Catálogo: pasar el menú y los pedidos de WhatsApp a la lectura común
**P2 · M · Entrega 7 · Backend · Depende de: CAT-03, CAT-04 · Ticket: nuevo**
Como dueño, quiero que mi menú de WhatsApp siga igual, para no perder pedidos durante el cambio.
- Dados los mismos productos y existencias, cuando un cliente abre el menú, entonces ve lo mismo antes y después.
- Dado un producto agotado o retirado, cuando un cliente abre el menú, entonces se comporta como hoy.
- Dada la prueba con base local y el mismo usuario de base de datos que atiende los mensajes, cuando se ejecuta cada camino, entonces ninguno falla por permisos.
- Dado un archivo que falla, cuando se revierte, entonces los otros tres siguen funcionando.

*Evidencia:* diseño §5.1 (grupo L4) y P5.

#### CAT-07 · Catálogo: inmueble con estado (disponible, vendido, arrendado)
**P2 · M · Entrega 7 · Backend · Depende de: CAT-02, CAT-05, CAT-06, CNT-05, CNT-06 · Ticket: SUG-12 (m-25414889)**
Como asesor, quiero que un inmueble tenga su estado, para dejar de ofrecer lo que ya se vendió.
- Dados los productos de hoy, cuando se actualiza la base, entonces todos quedan como «producto» y nada cambia en pantalla.
- Dado un inmueble, cuando se guarda, entonces tiene operación, estado, zona, área, habitaciones y baños.
- Dado que lo marco vendido o arrendado, cuando se guarda, entonces deja de ofrecerse al instante y sus sugerencias abiertas se cierran con ese motivo.
- Dado cualquier inmueble, cuando se arma el menú, el carrito, el pago o el catálogo de WhatsApp, entonces no aparece. Hay una prueba por lugar.
- Dado un estado marcado por error, cuando lo deshago, entonces vuelve el anterior y quedan los dos movimientos.

*Evidencia:* pedido, tipos; diseño D2 y P6. «Reservado» y «retirado» esperan al fundador (sección H).

#### CAT-08 · Galería: ficha y filtro de inmuebles, solo para negocios inmobiliarios
**P2 · M · Entrega 7 · UX, UI · Depende de: CAT-07 · Ticket: SUG-13 (m-25414893)**
Como asesor, quiero cambiar el estado en un toque, para hacerlo apenas cierro el negocio.
- Dado un inmueble, cuando lo abro, entonces veo su estado escrito y lo cambio en un toque.
- Dado el filtro «Vendidos», cuando lo elijo, entonces los veo: no desaparecen de Galería.
- Dado un negocio como una heladería, cuando recorre Galería, Crear y «Tus conexiones», entonces no ve la palabra «inmueble» ni un filtro de estado.
- Dado un negocio sin tipo guardado, cuando entra, entonces tampoco ve opciones de inmuebles.
- Dado que falla el cambio de estado, cuando vuelvo a mirar, entonces veo el estado real y un mensaje.

*Evidencia:* regla del fundador `[F]`; el tipo de negocio ya se guarda (`packages/api/src/qualify_api/creative/product_cutouts.py:82`).

#### CAT-09 · Galería: que cada pieza diga de dónde vino
**P1 · L · Entrega 0 · Backend, UI · Depende de: CAT-02 · Ticket: nuevo**
Como dueño, quiero saber de dónde vino cada producto, foto o video, para saber qué revisar cuando algo no cuadra.
- Dado cualquier camino que crea una pieza, cuando la crea, entonces guarda su origen: a mano (y quién), página (y su dirección), foto o PDF, archivo (y su nombre), hoja, estilo de la marca o generador; y la fuente conectada, si existe. **Sin origen no se crea.** Hay una prueba por camino.
- Dado el cargador del menú de WhatsApp, cuando toco «Agregar los marcados a la Galería», entonces cada producto guarda la dirección de la página, o que vino de una foto o de un PDF. La dirección se guarda sin lo que va después de «?».
- Dado un video que corté, cuando se guarda la parte, entonces lleva el origen del video y dice que es un corte.
- Dada una pieza nueva, cuando abro su ficha, entonces leo «De dónde vino» y, por ejemplo, «Tu página web · 3 de diciembre», con enlace a la fuente si sigue conectada.
- Dada una pieza anterior a este cambio, cuando abro su ficha, entonces leo «No lo sabemos: se cargó antes de guardar el origen», junto a lo que sí quedó registrado, como la fecha. No se adivina por la fecha ni por el nombre.
- Dada esa misma pieza, cuando digo de dónde vino, entonces queda guardado como «Lo dijiste tú» (propuesto).
- Dado que desconecto la fuente, cuando vuelvo a la ficha, entonces el origen sigue ahí, sin el enlace.
- Dado un producto que se lee para crear contenido, cuando se consulta el contrato de CAT-03, entonces el origen no aparece.

*Evidencia:* corrección 3 `[F]`; pedido, procedencia; diseño D8, con la lista de caminos. Todos los productos se crean en `packages/api/src/qualify_api/catalog/service.py:396` (`create_product`), que hoy no recibe origen. La llaman `Qualify/catalog_provider.py:95` (a mano; también al elegir el estilo con un producto nuevo, `Qualify/brand_style_choice_provider.py:254`) y `Qualify/whatsapp_menu_provider.py:797` (cargador del menú). Las fotos y los videos guardan el nombre del archivo, pero no quién los subió (`packages/api/src/qualify_api/catalog/business_media_models.py:42`). Es requisito de CON-11.

---

## Bloque 5 · Contenido

**Objetivo del dueño:** que nada salga anunciando algo que ya no vende.

**Dentro:** qué producto usa cada publicación, detener y preguntar, avisos, y leer solo del contrato.
**Fuera:** pausar anuncios, rehacer publicaciones solo, subir artículos a Meta sin una persona, tocar lo ya publicado.
**Depende de:** Catálogo (contrato). No depende de Conectores, Sincronización ni Sugerencias; el retiro aprobado le llega como un cambio del catálogo.

| Riesgo | Mitigación |
|---|---|
| Una publicación no sabe de qué producto habla | CNT-01 empieza revisando todos los caminos de creación |
| Se detiene de más y el dueño no publica | Avisar al retirar, y «Publicar igual» |
| Nadie ve la pregunta a tiempo | También en «Tu semana» y en la publicación |
| Un aviso promete exactitud que no tenemos | En anuncios que no guardan el producto, aviso general |

#### CNT-01 · Generador: que cada publicación guarde qué producto usó y con qué precio
**P1 · M · Entrega 4 · Creativo, backend · Depende de: CAT-03 · Ticket: nuevo**
Como dueño, quiero que Qualify sepa de qué producto habla cada publicación, para avisarme si cambia.
- Dados todos los caminos que crean una publicación, cuando empieza la historia, entonces queda una lista de cuáles conocen el producto y cuáles no. Los que no, se informan antes de seguir.
- Dada una publicación con uno o varios productos, cuando se crea, entonces guarda de cada uno su referencia, nombre, precio escrito y fecha.
- Dada una publicación sin producto, cuando se crea, entonces no se inventa ninguno.
- Dada una publicación anterior, cuando se abre, entonces funciona como hoy y no se le adivina el producto por el nombre.
- Dado que el precio cambia después, cuando miro la publicación, entonces sigue diciendo con qué precio se hizo.

*Evidencia:* pedido, decisión 7; diseño D7 (`catalog_refs`). Con esto, «Usada en» (GAL-01) también sirve para productos.

#### CNT-02 · Planificador: detener lo programado cuando un producto ya no se vende, y preguntar
**P1 · M · Entrega 4 · Backend, UI · Depende de: CNT-01 · Ticket: SUG-08 (m-25414898), rehecho**
Como dueño, quiero que no salga nada de un producto que ya no vendo, para no quedar mal con un cliente.
- Dada una publicación programada, cuando retiro su producto, entonces se detiene y me avisa **en ese momento**, no a la hora de publicar.
- Dada una detenida, cuando la abro, entonces leo que el producto ya no está disponible y elijo «Publicar igual», «Cambiar» o «Quitar».
- Dado que elijo «Publicar igual» antes de la hora, cuando llega, entonces sale una sola vez.
- Dado que no respondo, cuando llega la hora, entonces no sale.
- Dado que elijo «Publicar igual» cuando ya pasó la hora, cuando confirmo, entonces me pide una hora nueva: no sale de inmediato ni se pierde.
- Dado que solo cambió el precio, cuando llega la hora, entonces sale, con un aviso previo.
- Dado que devuelvo el producto antes de la hora, cuando llega, entonces sale sin preguntarme.

*Evidencia:* respuesta 1 `[F]`; diseño D6. Aplica igual si lo retiro a mano o si apruebo una sugerencia (SUG-22). Ver G10.

#### CNT-03 · Tus publicaciones: avisar en lo que aún no está programado
**P2 · S · Entrega 4 · Backend, UI · Depende de: CNT-01 · Ticket: nuevo (parte del ticket SUG-08)**
Como dueño, quiero ver qué publicaciones quedaron viejas, para no programarlas por error.
- Dada una publicación sin programar **sin** precio impreso, cuando retiro su producto, entonces aparece el aviso.
- Dada una publicación con precio impreso, cuando cambia el precio o se retira el producto, entonces sigue el aviso de hoy, una sola vez.
- Dada una publicación que ya salió, cuando cambia o se retira el producto, entonces no pasa nada.
- Dada una publicación anterior sin referencia, cuando se retira un producto parecido, entonces no se avisa por suposición.

*Evidencia:* diseño D6. **Precisión:** hoy sí se marca un producto retirado si la publicación tiene el precio impreso (`packages/api/src/qualify_api/business_info/stale.py:208-283`). Lo nuevo es el resto.

#### CNT-04 · Promociones y WhatsApp: avisar qué quedó con el dato anterior
**P2 · M · Entrega 4 · Backend, UI · Depende de: CAT-02, CNT-01 · Ticket: nuevo (parte del ticket SUG-08)**
Como dueño, quiero saber qué anuncio o artículo quedó viejo, para corregirlo.
- Dado un anuncio de carrusel activo con ese producto, cuando cambia o se retira, entonces se nombra y **no se pausa solo**.
- Dado otro tipo de anuncio, cuando ocurre, entonces el aviso es general y no afirma que lo contiene.
- Dado un producto en el catálogo de WhatsApp, cuando cambia, entonces el aviso trae un botón para actualizarlo; sin ese toque no se envía nada.
- Dado un producto retirado, cuando un cliente abre el menú de WhatsApp, entonces ya no se le ofrece.
- Dado que Meta rechaza la actualización, cuando ocurre, entonces lo veo y puedo intentar de nuevo.

*Evidencia:* pedido, decisión 6; diseño D6; ADR 48.

#### CNT-05 · Generador y respuestas: leer los productos solo del catálogo común al escribir textos
**P2 · M · Entrega 4 · Creativo, backend · Depende de: CAT-03 · Ticket: nuevo**
Como dueño, quiero que los textos usen mis datos vigentes, sin importar de dónde vinieron.
- Dados los mismos productos, cuando pasa cada archivo del grupo L1 del diseño, entonces el texto de contexto es igual antes y después.
- Dado un lugar que hoy incluye productos retirados, cuando pasa, entonces los sigue pidiendo; corregirlo es otro cambio.
- Dado el código de Contenido, cuando intenta usar Conectores o Sincronización, entonces falla la prueba de capas.
- Dado un archivo que falla, cuando se revierte, entonces los demás siguen.

*Evidencia:* pedido, concepto 5; diseño §5.2, P2.

#### CNT-06 · Generador: leer los productos solo del catálogo común al armar publicaciones
**P2 · M · Entrega 4 · Creativo, backend · Depende de: CAT-03, CNT-01 · Ticket: nuevo**
Como dueño, quiero que mis publicaciones salgan igual que hoy, con el precio vigente.
- Dados los mismos productos, cuando pasa cada archivo del grupo L2 del diseño, entonces la publicación recibe los mismos datos.
- Dado un precio que cambió hace un minuto, cuando creo una publicación, entonces usa el nuevo.
- Dado un producto que se retira mientras creo la publicación, cuando termina, entonces la publicación queda con el aviso de CNT-03.
- Dado un precio de $ 13.000, cuando se imprime, entonces se escribe igual que hoy.

*Evidencia:* diseño §5.2, P3; recorrido 1, paso 9.

#### CNT-07 · Planificador: detener la publicación de un inmueble vendido o arrendado
**P2 · S · Entrega 7 · Backend, UI · Depende de: CNT-02, CAT-07 · Ticket: nuevo**
Como asesor, quiero que no salga un inmueble vendido, para no recibir llamadas por algo que ya no tengo.
- Dada una publicación programada, cuando marco el inmueble como vendido, entonces se detiene y leo «Este inmueble ya no está disponible. No la publicaremos hasta que decidas».
- Dado que lo marco arrendado, cuando se guarda, entonces pasa lo mismo.
- Dado que solo desapareció de la página y no he respondido, cuando llega la hora, entonces sigue programada, y la pregunta también está en «Tu semana» (sección H).
- Dado que lo marqué por error y lo deshago, cuando llega la hora, entonces sale.

*Evidencia:* pedido, recorrido 2; respuesta 1 `[F]`; diseño §6.2.

---

## Bloque 6 · Galería

**Ya está en producción desde el 2026-12-20:**

| Qué | Ticket | Estado |
|---|---|---|
| Título, descripción y etiquetas de cada foto y video | m-25264111 (PR #965) | Terminado |
| La ficha para verlos y cambiarlos, en teléfono y computador | m-25264112 (PR #969) | Terminado |
| Saber en qué publicaciones se usó | m-25264116 (PR #968) | **A medias:** el servidor está listo y falta la pantalla (GAL-01) |

Las historias de abajo salen de los borradores de la épica de la biblioteca (m-25264110), revisados uno por uno. No se copiaron tal cual.

**Objetivo del dueño:** encontrar cualquier foto, video o producto, saber dónde se usó y llevárselo.

**Dentro:** usos, descarga, aviso al cerrar, búsqueda y filtros, etiquetas propuestas, colecciones, y un solo nombre para lo creado.
**Fuera:** guardar lo creado en la misma biblioteca (sigue en publicaciones); enlaces que vencen, versiones, derechos, roles y portal de marca.
**Depende de:** Catálogo (origen) y Contenido (qué producto usa cada publicación). **No frena el MVP:** va en paralelo.

| Riesgo | Mitigación |
|---|---|
| «Pieza» nombra dos cosas a la vez | Primero se cambian los textos (GAL-08); después se usa para referencias |
| La lista de usos parece completa y no lo es | GAL-02 sale con GAL-01, y se avisa que lo más viejo puede faltar |
| Se construyen colecciones que nadie necesita | Solo si sube el tope de 60 archivos o alguien lo pide (GAL-07) |
| Etiquetas malas o caras | Medir antes, aprobar siempre y costo decidido por el fundador (GAL-06) |

#### GAL-01 · Galería: ver en qué publicaciones se usó una foto, un video o un producto
**P2 · M · Entrega 1 · UI, backend · Depende de: — · Ticket: m-25264116**
Como dueño, quiero ver dónde usé cada foto, para no repetirla sin darme cuenta.
- Dada una foto o un video que ya usé, cuando abro su ficha, entonces leo «Usada en» (propuesto) con la imagen, el título y el estado de cada publicación, de la más nueva a la más vieja. Al tocar una, se abre.
- Dada una foto sin usar, cuando abro su ficha, entonces leo «Todavía no la usaste en ninguna publicación» (propuesto).
- Dada una parte que quité de un video, cuando miro la lista, entonces no cuenta como uso.
- Dado que la lista no carga, cuando abro la ficha, entonces veo un mensaje; nunca «Todavía no la usaste».
- Dado un producto, cuando abro su ficha antes de CNT-01, entonces esta sección no aparece. Con CNT-01 muestra sus publicaciones nuevas, sin adivinar las viejas.

*Evidencia:* el servidor ya está listo y nadie lo llama (`packages/api/src/qualify_api/catalog/business_media_uses.py:82`, PR #968). La ficha tiene el lugar reservado y vacío (`Qualify/catalog_gallery_page.py:744`).

#### GAL-02 · Galería: contar como usadas las fotos y videos elegidos con «Elegir de tu Galería»
**P2 · S · Entrega 1 · Backend · Depende de: GAL-01 · Ticket: m-25369476**
Como dueño, quiero que la lista de usos esté completa, para confiar en ella.
- Dado un Clip o una parte hechos con un video que elegí con «Elegir de tu Galería», cuando abro la ficha del video, entonces esa publicación aparece.
- Dada una publicación que usa la misma foto dos veces, cuando miro la lista, entonces aparece una sola vez.
- Dada una copia anterior, que no guarda de qué foto salió, cuando miro la lista, entonces no aparece ni se adivina, y leo que lo más viejo puede faltar (propuesto).
- Dado el conteo de usos, cuando se agrega este camino, entonces las publicaciones que ya aparecían siguen apareciendo.

*Evidencia:* la copia ya lleva el identificador en su ruta (`Qualify/gen_gallery_pick_provider.py:64-70`, desde m-25017286), pero la consulta no la mira (`packages/api/src/qualify_api/catalog/business_media_uses.py:23-26`).

#### GAL-03 · Galería: descargar una foto o un video
**P2 · S · Entrega 1 · UI, backend · Depende de: — · Ticket: m-25264115**
Como dueño, quiero descargar mis fotos y videos, para usarlos fuera de Qualify.
- Dada la ficha de una foto o un video, cuando toco «Descargar», entonces se guarda en mi teléfono o computador, con el nombre que le puse.
- Dado un video, cuando lo descargo, entonces baja el video y no su portada.
- Dado el botón, cuando lo leo, entonces no dice «original»: baja la versión que guarda Qualify.
- Dado que falla, cuando ocurre, entonces leo «No pudimos descargar el archivo. Inténtalo de nuevo.» (propuesto).
- Dado un archivo que ya quité, cuando uso un enlace viejo, entonces no descarga nada.

*Evidencia:* patrón de descarga ya usado en publicaciones (`Qualify/piece_download.py`); lugar reservado en la ficha (`Qualify/catalog_gallery_page.py:738`). **Precisión frente al ticket:** Qualify no conserva el archivo tal como se subió. La foto se adapta para Instagram y el video se convierte y se recorta a 60 segundos (`packages/api/src/qualify_api/catalog/business_media.py:9-11`).

#### GAL-04 · Galería: avisar antes de cerrar la ficha con cambios sin guardar
**P2 · S · Entrega 1 · UI · Depende de: — · Ticket: m-25369497**
Como dueño, quiero que me avise antes de perder lo que escribí, para no hacerlo dos veces.
- Dado que cambié el nombre, la descripción o las etiquetas, cuando cierro la ficha por cualquier camino, entonces me pregunta y puedo volver, guardar y salir, o salir sin guardar.
- Dado que no cambié nada, cuando cierro, entonces se cierra sin preguntar.
- Dada una etiqueta escrita y sin agregar, cuando cierro, entonces cuenta como cambio.
- Dado que elijo guardar y falla, cuando ocurre, entonces la ficha sigue abierta con lo que escribí y el motivo.

*Evidencia:* lo pidió el fundador el 2026-12-20 `[F]`. El aviso ya existe y se usa en la ficha de producto (`unsaved_dialog`, `Qualify/ui/primitives.py:1874`; `Qualify/catalog_page.py:1087`).

#### GAL-05 · Galería: buscar y filtrar piezas
**P2 · M · Entrega 4 · UX, UI, backend · Depende de: GAL-01, GAL-02, CAT-09 · Ticket: m-25264113**
Como dueño, quiero encontrar una foto o un producto en segundos, para no recorrer toda la Galería.
- Dado que escribo un nombre o una etiqueta, cuando busco, entonces veo los productos, fotos y videos que coinciden, sin importar mayúsculas ni tildes.
- Dados los filtros, cuando los uso juntos, entonces puedo combinar tipo, etiqueta, origen y «sin usar».
- Dada una foto con etiqueta, cuando abro Galería en el teléfono, entonces la encuentro por su etiqueta y la descargo en menos de 3 toques: se puede descargar desde el resultado, sin abrir la ficha.
- Dado el filtro de origen, cuando lo abro, entonces incluye «No lo sabemos».
- Dado que nada coincide, cuando termina la búsqueda, entonces lo dice y puedo quitar los filtros en un toque.
- Dado un negocio como una heladería, cuando abre los filtros, entonces no ve inmuebles.

*Evidencia:* hoy la Galería no tiene búsqueda (`Qualify/catalog_page.py`). La meta de 3 toques viene del borrador de la biblioteca (m-25264110). «Sin usar» en productos vale desde CNT-01, de la misma entrega. Si la pantalla dice «piezas», GAL-08 va antes.

#### GAL-06 · Galería: proponer etiquetas con IA, que el dueño aprueba
**P3 · M · Sin entrega fija · Datos, backend, UI · Depende de: SUG-21, GAL-05 · Ticket: m-25264117**
Como dueño, quiero que me propongan etiquetas, para ordenar mis fotos sin escribir.
- Dada una foto sin etiquetas, cuando la IA propone algunas, entonces las veo por aprobar, con la misma forma de revisar de SUG-21. Ninguna se guarda sola.
- Dado que rechazo una, cuando vuelvo a entrar, entonces no me la propone de nuevo para esa foto.
- Dada una muestra de fotos reales revisada por una persona, cuando se mide, entonces aciertos y costo quedan en `docs/modelos-generativos/` **antes** de encenderlo.
- Dado que el fundador no aprobó el costo, cuando alguien toma el ticket, entonces la función sigue apagada y no se llama a la IA.

*Evidencia:* borrador de la biblioteca. La demanda es **hipótesis**.

#### GAL-07 · Galería: agrupar piezas en colecciones
**P3 · M · Sin entrega fija · UX, UI, backend · Depende de: GAL-05 · Ticket: m-25264114**
Como dueño con muchas fotos, quiero agruparlas, para encontrarlas por tema o campaña.
- Dado que el tope sigue en 60 archivos y ningún negocio lo pidió, cuando alguien toma el ticket, entonces no se construye: las etiquetas ya agrupan.
- Dada una foto, cuando la pongo en dos colecciones, entonces sigue siendo una sola y cuenta una vez en el tope.
- Dado que borro una colección, cuando confirmo, entonces sus fotos y productos se quedan.
- Dada una colección, cuando creo una publicación, entonces puedo elegir desde ella.

*Evidencia:* borrador de la biblioteca; tope en `packages/api/src/qualify_api/catalog/business_media.py:101`. La demanda es **hipótesis**.

#### GAL-08 · Textos: lo creado se llama «publicación» en toda la app
**P2 · M · Entrega 3 · UX, UI, creativo · Depende de: — · Ticket: nuevo**
Como dueño, quiero que cada cosa tenga un solo nombre, para no confundir lo que uso con lo que publico.
- Dado un texto que hoy dice «pieza» por algo creado, cuando lo leo, entonces dice «publicación»: «Volver a la publicación», «¿Con qué quieres anunciar esta publicación?», «Tus publicaciones».
- Dado un mensaje de error o un aviso, cuando nombra algo creado, entonces también dice «publicación».
- Dado un menú, un título o una pestaña, cuando los reviso, entonces ninguno dice «pieza», como ya exige la prueba de nombres.
- Dadas las tablas, el código y las instrucciones a la IA, cuando termina el cambio, entonces no se renombraron.
- Dado un texto nuevo que llama «pieza» a algo creado, cuando corre la prueba de textos, entonces falla.

*Evidencia:* corrección 3 `[F]`; recuento propio: 19 archivos de pantalla con la palabra en sus textos, entre ellos `Qualify/promotion_vm.py:63`, `:83` y `Qualify/canva_state.py:254`, y otros en los servicios. `docs/epica-ux-navegacion-experiencia.md:262` ya la prohíbe en menús y títulos, y `:516` en la Galería. Va antes de usar «pieza» para las referencias en pantalla; esa regla se ajusta solo si se firma el ADR 53.

---

## D. Integraciones de hoy: qué se queda y qué se mueve

**La hipótesis del fundador se confirma: Instagram, anuncios de Meta y WhatsApp se quedan.** Un conector no evita la revisión de Meta, haría pasar mensajes de clientes por un tercero, y lo construido hace más que leer y publicar. **Límite:** no se comparó cada función con cada herramienta. En las rutas, `A/` = `packages/api/src/qualify_api/`.

| Integración | Decisión | Motivo | Archivo |
|---|---|---|---|
| Instagram | **Se queda**, en «Tus redes» | Es la única red donde Qualify publica hoy; el permiso de Meta es el mismo con o sin conector | `A/publishing/platforms.py` · `A/connections/` |
| Facebook | **Se queda**, en «Tus redes» | La página sirve para la conexión y los anuncios. **No hay publicación en Facebook**, aunque la pantalla lo dice | `Qualify/connections_page.py:650-656` |
| Anuncios de Meta | **Se queda** | Usa la misma conexión de Meta y sigue el ADR 38 | `A/connections/ad_accounts.py` |
| WhatsApp: mensajes, menú y pedidos | **Se queda**, en «Tus redes» | Lo conecta el equipo y atiende conversaciones en vivo; no es una fuente de productos | `A/whatsapp/connect.py` |
| Catálogo de WhatsApp en Meta | **Se queda** donde está | Va en sentido contrario: sale de Qualify y lo sube una persona (ADR 48) | `A/whatsapp/catalog_sync/` |
| TikTok | **Se queda**, en «Tus redes» | Envía videos para terminarlos en TikTok, sin programar. Solo aparece si está configurado | `A/publishing/tiktok_drafts/` |
| Pinterest | **Se queda**, en «Tus redes» | Trae imágenes para crear, no productos | `A/pinterest/service.py` · `Qualify/auth_state.py:1505` |
| Canva | **Se queda** donde está | Sirve para editar publicaciones y se conecta por persona, no por negocio | `A/canva/service.py` |
| Cargador del menú de WhatsApp (página, foto o PDF) | **Se queda** para todos y ofrece revisar la página cada tanto. **Se comparte** la parte del lector sin IA | WhatsApp no puede depender de Conectores | `A/whatsapp/menus/import_ai.py` |
| Google Ads | **No existe**; solo hay propuesta | Nada que mover | `docs/adr-46-google-ads-lectura-mcc.md` |
| Excel/CSV y productos desde la página | **Nuevo**, en Conectores | Son las dos fuentes del MVP | — |
| Hojas de Google, Shopify, Google Business Profile | **No existen** | Hojas: entregas 6 y 8. El resto, según demanda | — |
| Servicios con clave de Qualify (IA, imágenes, correo, almacenamiento, tickets) | **Se quedan** | El cliente no conecta nada | `docs/epica-sugerencias-sincronizacion.md` §10.3 |

**Conclusión: ninguna integración migra a una herramienta externa.** Conectores empieza solo con lo nuevo.

---

## E. De los tickets actuales a las historias nuevas

| Ticket actual | Bloque | Historia | Qué cambia |
|---|---|---|---|
| SUG-00 · m-25414885 | Conectores | CON-15 | **Se mueve** a la entrega 6 y necesita un sí aparte. Ya no va primero. Lo hecho fue simulado |
| SUG-01 · m-25414886 | Catálogo | CAT-01 | **Se conserva** |
| SUG-02 · m-25414887 | Catálogo | CAT-02 | **Se conserva.** Deshacer una lectura completa pasa a SUG-23 |
| SUG-03 · m-25414888 | Sincronización | SIN-02 | **Se divide:** CON-04 (fuentes), SIN-01 (configuración), SIN-03 (frenos de lista), SIN-04 (precios solos), SUG-20 (ciclo de vida), SUG-22 (retiros, en la entrega 4) |
| SUG-04 · m-25414890 | Conectores | CON-05 | **Se reescribe:** ya no interpreta números ni moneda; eso pasa a SIN-01 |
| SUG-05 · m-25414894 | Sugerencias | SUG-21 | **Se divide:** CON-06 (subir y recordar), SIN-01 (elegir datos), SUG-23 (aviso y deshacer). Ya no es un lugar propio de Galería |
| SUG-06 · m-25414895 | Conectores | CON-13 | **Se divide:** la frecuencia y los reintentos pasan a CON-09, en el MVP |
| SUG-07 · m-25414897 | Conectores | CON-14 | **Se conserva**, en la entrega 6 |
| SUG-08 · m-25414898 | Contenido | CNT-02 | **Se reescribe y divide:** antes solo avisaba; ahora detiene y pregunta `[F]`. Avisos en CNT-03 y CNT-04. El correo de fallas queda fuera del MVP (G14) |
| SUG-09 · m-25414891 | Conectores | CON-07 | **Se reescribe:** suma moneda y error por otra moneda. Sube al MVP |
| SUG-10 · m-25414899 | Conectores | CON-09 | **Se divide:** CON-08 (tasa del día), SIN-06 (elegir datos). Los precios leídos por IA siempre se aprueban `[F]`. Sube al MVP |
| SUG-11 · m-25414896 | Conectores | CON-12 | **Se reescribe** el umbral (G5). Sube al MVP |
| SUG-12 · m-25414889 | Catálogo | CAT-07 | **Se mueve** a la entrega 7: espera a que todos lean del contrato |
| SUG-13 · m-25414893 | Catálogo | CAT-08 | **Se reescribe:** solo lo ven negocios inmobiliarios |
| SUG-14 · m-25414900 | Sincronización | SIN-07 | **Se conserva**, en la entrega 7 |
| SUG-15 · m-25414901 | Conectores | CON-17 | **Se conserva**, en la entrega 8 |
| SUG-16 · m-25414902 | Sugerencias | SUG-25 | **Se conserva**, en la entrega 6 |

**Tickets de la biblioteca de fotos y videos (épica m-25264110)**

| Ticket actual | Bloque | Historia | Qué cambia |
|---|---|---|---|
| m-25264110 (épica) | Galería | — | **Se cierra apuntando a esta épica.** Su alcance se revisó: une productos, fotos y videos; lo creado sigue en publicaciones |
| m-25264111 | Galería | — | **Terminado** (PR #965) |
| m-25264112 | Galería | — | **Terminado** (PR #969) |
| m-25264116 | Galería | GAL-01 | **A medias:** falta la pantalla. Los productos se suman con CNT-01 |
| m-25369476 | Galería | GAL-02 | **Se conserva.** Lo viejo no se rellena |
| m-25264115 | Galería | GAL-03 | **Se precisa:** baja la versión que guarda Qualify, no el archivo tal como se subió |
| m-25369497 | Galería | GAL-04 | **Se conserva** |
| m-25264113 | Galería | GAL-05 | **Se amplía:** suma productos, origen y «sin usar» |
| m-25264117 | Galería | GAL-06 | **Se condiciona:** medir antes y costo aprobado por el fundador |
| m-25264114 | Galería | GAL-07 | **Se condiciona:** solo si sube el tope o hay evidencia |

**Recuento:**

| Bloque | Historias | Reutilizan ticket | Ticket nuevo |
|---|---|---|---|
| Conectores | 15 | 8 | 7: CON-01, 04, 06, 08, 10, 11, 16 |
| Sincronización | 8 | 2 | 6: SIN-01, 03, 04, 05, 06, 08 |
| Sugerencias | 6 | 2 | 4: SUG-20, 22, 23, 24 |
| Catálogo | 9 | 4 | 5: CAT-03, 04, 05, 06, 09 |
| Contenido | 7 | 1 | 6: CNT-01, 03, 04, 05, 06, 07 |
| Galería | 8 | 7 | 1: GAL-08 |
| **Total** | **53** | **24** | **29** |

- m-25415520 es el ticket de este documento; no cuenta como nuevo.
- Al escribir este documento no se creó, cambió ni cerró ningún ticket.

---

## F. Supuestos y lo que sigue sin comprobar

**Supuestos** (casi todos son un valor en un solo lugar): freno del 30 % con mínimo de 5 · salto de precio del 30 % · 60 días para vencer · 1, 2 y 3 ausencias, separadas por 20 horas · US$ 1 de IA por negocio al mes · 3 fuentes por negocio · 5 «Revisar ahora» al día · lectura completa cada 30 días · límites del archivo · «Todos los días» y «Cada mes» ya marcados · 99 % sobre 200 precios de 5 negocios · tamaños y prioridades, que son estimación.

**Sin comprobar:**
- Nada se ejecutó contra una base de datos ni contra servicios reales.
- La prueba de conectores usó un Google simulado.
- El costo de leer una página y la memoria con un Excel y un video a la vez son estimaciones.
- Solo se revisó el código de una página real. Falta saber cuántas traen datos estructurados, y en qué moneda.
- No se sabe si todos los caminos que crean una publicación conocen su producto. CNT-01 empieza por ahí.
- No se midió cuántos negocios escribieron su página sin conectarla, ni si algún negocio activo es inmobiliario.
- Los duplicados en Meegle se buscaron solo por palabras del título. No apareció ninguno; sí un ticket relacionado, m-24854870.
- En Galería se leyó el código, pero no se probó en un teléfono. Falta comprobar la descarga en iPhone y Android.

---

## G. Decisiones tomadas para cerrar huecos del diseño

Las tomó el equipo, no el fundador. Cualquiera se puede cambiar.

| # | Tema | Decisión |
|---|---|---|
| G1 | Cuándo avisar que una página no responde | Falla temporal: a la quinta. Sin acceso o no existe: tras dos seguidas |
| G2 | Descripción y categoría de un producto que ya existe | Solo se proponen si el dato es exacto. La IA puede redactarlas distinto cada vez y crear preguntas falsas |
| G3 | «Sin cambios» y el vencimiento | Confirma las sugerencias abiertas de esa fuente. Las de un archivo que nadie vuelve a subir vencen a los 60 días |
| G4 | Retiros propuestos por una lista | Pasan a la entrega 4, junto con detener lo programado |
| G5 | Cuándo soltar el precio leído por IA | 99 % de aciertos en 200 precios de 5 negocios, **ningún** precio equivocado que pase los frenos, y la aprobación del fundador |
| G6 | Guardar solo las columnas elegidas | El ADR 53 lo declara como matiz a la regla de conservar lo crudo |
| G7 | Dónde espera el archivo mientras se eligen columnas | En Postgres, con la lectura pendiente, hasta 5 MB. Se borra al confirmar o a las 24 horas. No va a R2, donde hoy no se puede borrar enseguida |
| G8 | Pausar si nadie abre la app en 30 días | Fuera del MVP: no se encontró un registro general de uso. El tope de US$ 1 limita el gasto |
| G9 | Revisión por defecto del negocio piloto | Queda asignada en «Todos los días» y en pausa hasta que el dueño haga la primera revisión |
| G10 | «Publicar igual» cuando ya pasó la hora | Pide una hora nueva |
| G11 | Precio de un producto nuevo aprobado | Sigue la lista desde ese momento |
| G12 | «Dejar como está» en un retiro | Solo vuelve a preguntar si el producto reaparece y falta otra vez |
| G13 | Productos a medio crear | Se reconocen y no se duplican. El historial los distingue de los retirados |
| G14 | Correo cuando falla una fuente | Fuera del MVP: el aviso sale en la app |
| G15 | Origen de lo ya cargado | «No lo sabemos». Solo el dueño puede decirlo |
| G16 | «Tus listas y tu página» antes de la entrega 2 | No se muestra: todavía no hay nada que conectar ahí |

## H. Lo que necesita una respuesta antes de construirse

| Qué | Quién | Antes de |
|---|---|---|
| Firmar el ADR 53: precios que se aplican solos y guardar solo las columnas elegidas | Fundador | Encender SIN-04 y SUG-23 (entrega 3) |
| Confirmar que «pieza» es la referencia y «publicación», lo creado | Fundador, al firmar el ADR 53 | GAL-08 (entrega 3) |
| Nombre del lugar de revisión en Galería; provisional, «Cambios por revisar» | UX | SUG-21 (entrega 2) |
| No leer si la suscripción está inactiva: falta confirmar si Qualify guarda ese dato | Equipo | CON-09 (entrega 5) |
| Prueba con cuentas reales de Google | Fundador, con un sí aparte | CON-15 (entrega 6) |
| Inmueble que desaparece de la página y nadie responde: ¿sale la publicación? Hoy se propone que sí, porque la página no prueba la venta | Fundador | CNT-07 (entrega 7) |
| Estados «reservado» y «retirado» de un inmueble | Fundador | CAT-07 (entrega 7) |
| Costo de las etiquetas propuestas por IA | Fundador, con la medición | GAL-06 |
