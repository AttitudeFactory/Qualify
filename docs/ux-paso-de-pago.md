# Al terminar el pedido, tu cliente elige cómo pagarte (m-24955648)

Especificación de experiencia (ux-designer, 2026-11-05). Base firmada: `docs/opciones-conectar-sistema-de-pedidos.md`
D2–D4, D7, §3, §3.1 e historias 1, 3 y 4. Hoy «Formas de pago» es un texto que nadie usa y el pedido
termina en «Pedido confirmado» (traspaso). Sin componentes ni colores nuevos: `card`, `choice_card`,
`media_thumb`, `chat_bubble`, `dropzone`, `sort_handle`, `drawer`, `step_progress`, `callout`,
`signal_pill`, `tone_badge`, `empty_state`, `rx.switch`. **No se revisó en la app corriendo:** es propuesta.

## 1. Decisiones

1. **Dónde vive: WhatsApp → «Tu número» → «Formas de pago»** (subpestaña nueva, con su dirección propia,
   entre Perfil y Códigos QR). El dueño piensa «lo que mi cliente ve de mi negocio en WhatsApp»: ahí ya
   están Perfil y los QR, y `ux-whatsapp-enviar-imagen.md` §2.4 ya ubicaba ahí «Tus datos de pago»
   (este diseño lo reemplaza). Son **del negocio, no del número**: con dos números se ve la misma lista
   y la línea «Son las mismas para todos tus números». (El §3.1 decía «Ajustes»: pregunta 1.)
2. **Una forma = una tarjeta**, la misma en el menú automático, en el selector del chat y en la vista
   previa: foto del QR (si hay) con pie = instrucciones + total + qué hacer ahora.
3. **Nombre ≤ 20 caracteres** (cabe en un botón de WhatsApp). **Instrucciones ≤ 900**: Qualify agrega
   al pie el total y el cierre (~120); el pie completo nunca pasa de 1024. El motor lo valida al enviar.
4. **Campo nuevo pequeño: «¿Cuándo te paga?»** (`pay_on_delivery`, antes / al recibir). Sin él, al
   efectivo le pediríamos un comprobante que no existe. Va en el PR 1 con la tabla.
5. **Nada se da por pagado solo.** Qualify marca el chat; una persona toca «Pago recibido» y revisa el
   mensaje antes de que salga (N13).
6. **Botones si hay ≤ 3 activas, lista si hay 4 a 10.** Máximo 10 activas (lo que cabe en la lista).

## 2. Formas de pago (el dueño)

**Lista.** Título «Formas de pago»; ayuda «Tu cliente las elige al terminar su pedido y le llegan tus
datos al instante. Tú solo confirmas que el pago llegó.» Fila: asa `sort_handle` + «⋯» (Editar · Primero
· Subir uno · Bajar uno · Último · Borrar), miniatura del QR (`media_thumb`, `alt` «QR de Pago móvil»;
sin QR, icono `banknote` y píldora «Sin QR»), nombre, moneda en palabras («En bolívares»), «Actualizado
el 5 nov.» y el interruptor con etiqueta visible **«La ofreces»** (no solo color). Bajo la lista: «Con
hasta 3, tu cliente las ve como botones; con más, en una lista.» Se guarda al soltar, aviso 6 s
«Listo: «Pago móvil» va primero.» [Deshacer] (igual que `ux-orden-de-productos.md`). Botón **«Agregar
forma de pago»**.
- Activar sin instrucciones ni QR: «Para ofrecerla, escribe cómo te pagan o sube tu QR.» [Editar].
- La 11.ª: «Ya ofreces 10, lo máximo que muestra WhatsApp. Apaga una para ofrecer esta.»
- Borrar: «¿Borrar «Binance»? Tus clientes dejan de verla. Los chats donde ya la enviaste no cambian.»
  [Borrar] [Cancelar].
- **Vacío** (`empty_state`): «Cobra por WhatsApp sin dictar tus datos» · «Carga tu pago móvil, tu llave
  o tu QR una vez. Cuando alguien termine su pedido, le llegan tus datos y tú solo confirmas el pago.»
  [Agregar forma de pago].

**Agregar o editar: 4 pasos** (`drawer` a pantalla completa en el celular, «Paso N de 4», «‹ Atrás» sin
perder nada; al editar, se abre en el paso 4 con «Cambiar» en cada bloque).
1. **«¿Cómo se llama esta forma de pago?»** Atajos (`choice_card`): Pago móvil · Transferencia · Bre-B ·
   Nequi · Binance · Efectivo al recibir · «Otra». Campo «Nombre que ve tu cliente» (pre-lleno, 20/20).
   «¿En qué moneda?» (pre-llena la moneda del negocio; Binance → USDT). «¿Cuándo te paga?»: «Antes de
   recibir (te manda el comprobante)» / «Al recibir el pedido» (Efectivo lo pre-elige).
2. **«¿Qué tiene que saber tu cliente para pagarte?»** Ayuda: «Escribe solo lo que le dirías por
   WhatsApp. Qualify no pide ni muestra más datos que estos.» Área de texto con etiqueta visible y
   contador «0/900», pre-llena con un ejemplo según el atajo (lo de `[ ]` es para reemplazar):
   - Pago móvil: «Banco [nombre] ([código]) · Cédula o RIF: [número] · Teléfono: [número]»
   - Bre-B / Transferencia: «Llave Bre-B: [tu llave] · A nombre de: [titular]» / «Banco [nombre],
     cuenta [número], a nombre de [titular]» (sirve en CO, VE y UY)
   - Nequi: «Nequi al [número], a nombre de [titular]» · Binance: «Binance Pay ID: [número] · Solo USDT»
   - Efectivo: «Pagas en efectivo cuando te llega. Si necesitas vuelto, dinos con cuánto pagas.»
   Con `[` o `]` sin cambiar no deja seguir: «Cambia lo que está entre [ ] por tus datos.»
3. **«¿Tienes un QR para esta forma de pago?»** (opcional) `dropzone` «Sube la foto o captura de tu QR»
   (JPEG/PNG ≤ 5 MB, como las fotos del chat). Botones «Siguiente» y «Sin QR». Si pesa más: «Esa foto
   pesa más de 5 MB. Toma una captura de pantalla del QR y súbela.»
4. **«Así le llega a tu cliente»** `chat_bubble` de salida con la tarjeta de §3 y un total de ejemplo
   («Total: $18 (ejemplo)»). Interruptor «Ofrecerla desde ya» (encendido). **[Guardar]**. Aviso: «Listo:
   tus clientes ya pueden elegir «Pago móvil».» (apagado: «Guardada. Enciéndela cuando quieras.»)

## 3. Lo que ve el cliente en WhatsApp

Va después de la dirección (o después de «Confirmar» si el menú no la pide), solo si hay ≥ 1 activa.
- **Pregunta.** Cuerpo: «¿Cómo quieres pagar? Total: $18». ≤ 3 → botones con los nombres; si hay 1 o 2,
  el último botón es «Otra forma». 4 a 10 → lista, botón «Elegir», filas: título = nombre, descripción =
  moneda en palabras («En bolívares», «En pesos», «En dólares», «En USDT»); si hay ≤ 9, última fila «Otra
  forma de pago» · «Te escribe una persona del equipo».
- **Un solo mensaje** (imagen del QR con pie; sin QR, el mismo texto solo):
  > {instrucciones}
  > Total: $18
  > *(moneda distinta a la del catálogo:)* Te confirmamos el monto en bolívares.
  > Cuando pagues, envíanos el comprobante o el número de referencia por aquí. Una persona del equipo
  > lo revisa y te confirma.
  Al recibir: el cierre es «Pagas al recibir tu pedido. Una persona del equipo te confirma en un momento.»
- Después el chat pasa a «Respondes tú» (como hoy con «Pedido confirmado»). No hay acuse automático:
  el comprobante llega como un mensaje más. El total usa el mismo formato que el resumen del pedido.
- **Escribe otra cosa:** se repite una vez («Elige una de las opciones para seguir.»); a la segunda,
  traspaso con «Forma de pago: no eligió». **«Otra forma»:** traspaso, «Forma de pago: quiere otra».
  **Calla:** nada automático ni recordatorios; queda «Esperando el pago». Forma apagada a mitad: se
  pregunta de nuevo con las que siguen ofrecidas; si no queda ninguna, traspaso.

### 3.1 Después del formulario de pedido (m-25389303)

El pedido se registra y el chat pasa a una persona como siempre («Por responder»). Si el negocio
tiene formas de pago activas, además se pregunta cómo quiere pagar:

- **Pregunta.** «Recibimos tu pedido. Total: $18. ¿Cómo quieres pagar?» cuando el producto está en
  la Galería (no eliminado), conserva el precio y alcanza el stock (un pedido que el dueño ya confirmó
  no vuelve a revisar stock); si no, «Recibimos tu pedido. ¿Cómo quieres pagar?». Botones o lista
  como en §3. El stock **no se reserva**, igual que en el paso de pago del menú.
- **Al elegir:** con total confirmado, la tarjeta con QR («Esperando el pago»; al recibir, «Paga al
  recibir»). Al recibir sin total confirmado: la tarjeta sin total, con el cierre «Pagas al recibir
  tu pedido. Una persona del equipo te confirma el total.» En otro caso no se manda QR ni
  datos: «Listo, anotamos que quieres pagar con {nombre}. Una persona del equipo te confirma el total
  y te manda los datos para pagar.» El dueño ve en el pedido «Faltan los datos de pago» y «Tu
  cliente espera el total y los datos para pagar. Escríbele el total; después toca + y elige Formas
  de pago.», con «Pago recibido» como acción secundaria y sin «No lo encuentro». Al enviar «Formas de
  pago» queda «Esperando el pago». Esa tarjeta omite el total solo en un pedido
  del formulario que el dueño no ha confirmado y cuyo precio ya no es el de la Galería; los pedidos
  del menú y del carrito lo conservan.
- **«Otra forma»:** «Listo. Una persona del equipo te escribe para acordar el pago.»
- **Escribe otra cosa o calla:** lo atiende la persona; no se repregunta. Un botón de un pedido
  anterior, o de un pedido que ya tiene pago anotado, no hace nada. Tocar una forma de pago que el
  dueño apagó entretanto tampoco responde nada: el toque queda en el chat para la persona.
- **Chat devuelto al menú.** Toda respuesta a un toque promete una persona: si el dueño había
  reactivado el menú, el chat vuelve a pausarse y aparece en «Por responder».

### 3.2 Desde «Formas de pago», sin pedido (m-25389784)

En la respuesta «Formas de pago» del menú (y cuando el cliente escribe «datos de pago»), el cliente
elige una forma y le llegan sus datos y su QR sin hacer un pedido. **Se activa por versión del menú**
(`offers_payment_data` en ese paso). **Los menús nuevos ya nacen con ella** (`build_starter_menu`,
m-25396782), y pasar un menú al formulario de pedido (`menus/order_form_upgrade.py`) también la
activa. Los ya publicados siguen igual hasta que se publique una versión que la tenga. El editor la
conserva y no la muestra como opción;
**si el dueño borra «Formas de pago» y la vuelve a agregar, la pierde.** En Respuesta automática, esa
respuesta dice: «Tu cliente elige cómo pagar y recibe tus datos y tu QR».

- **Respuesta.** «Aceptamos Pago móvil (en bolívares) y Zelle (en dólares). Elige una opción y te
  pasamos los datos.» con los botones o la lista de §3. «Otra forma» pasa el chat a una persona. Sin
  formas activas: como en §6.
- **Al elegir:** la tarjeta de §3 **sin total**, una por toque, en cualquier paso del menú. No cambia el
  pedido ni el paso, y no deja nada «Esperando el pago». Cierre: «Si aún no sabes cuánto pagar, no
  pagues todavía: escribe *hablar con alguien*. Cuando pagues, envíanos el comprobante o el número de
  referencia por aquí. Una persona del equipo lo revisa.» Al recibir: «Pagas al recibir tu pedido.» Los
  dos terminan en «Para pedir, escribe *menú*.» solo si en esa versión escribir «menú» abre el menú.
  Las instrucciones del dueño llegan siempre completas (hasta 900 caracteres): si no cabe todo, primero
  se quita esa última frase y, si aún no cabe, el cierre es «Si no sabes cuánto pagar, escribe *hablar
  con alguien*. Luego envíanos el comprobante por aquí.»
- **Forma que ya no se ofrece:** «Esa forma de pago ya no está disponible.» y las que sí; si no queda
  ninguna, una persona. En la pregunta de pago de un pedido (§3) la tarjeta no la contesta: el pedido
  sigue esperando su forma de pago.
- **El comprobante:** después de una tarjeta (salvo al recibir), en cualquier paso, pasa el chat a una
  persona: «Gracias, lo recibimos. Una persona del equipo lo revisa y te responde por aquí.» Cuenta una
  foto, un PDF, un video o una nota de voz; «ya pagué», «ya hice el pago», «transferí»; una referencia
  («ref 00987654»); o un mensaje que es solo un número de cuatro cifras o más. No cuentan una dirección
  o una nota con números («Calle 5 #1234», «llamar al 3001234567»), una cantidad, ni un número solo
  cuando el menú hace otra pregunta (una cédula, un teléfono): si no le sirve, muestra su propio error.
- **Lo que queda.** Nada queda como pagado. Antes de «Confirmar», el carrito se conserva. Después de
  «Confirmar» (cuando el menú pide la dirección o la forma de pago), el pedido queda registrado con lo
  contestado hasta ahí: **si faltaba la dirección, la persona tiene que pedirla.** El paso no se retoma:
  si el chat vuelve al menú, el cliente empieza desde el saludo.
- **Cambiar el carrito después de «Confirmar»** (m-25397971): agregar un producto, cambiar una
  cantidad o dejar una nota quita la confirmación y el paso de pago. Nada se registra hasta que el
  cliente vuelve a confirmar; si pide una persona antes, queda el carrito abierto, sin pedido.
  Si el carrito cambió, el cliente lo lee una sola vez, encima de la respuesta. Si el paso tiene un
  botón que abre el resumen, el aviso lo nombra: «Cambiaste tu pedido. Para enviarlo, toca «Ver mi
  pedido» y confírmalo otra vez.» Si no, dice: «Cambiaste tu pedido. Confírmalo otra vez para enviarlo.»
- **Publicar otra versión del menú con un pedido abierto** (m-25396782). El cliente que está escribiendo
  la dirección, viendo el resumen o eligiendo cómo pagar sigue en ese paso si la versión nueva pregunta
  lo mismo ahí, con las mismas palabras. Si no, el carrito se conserva pero hay que confirmarlo otra
  vez: el mensaje que mandó no se toma como respuesta y, una sola vez, ve «Actualizamos el menú y tu
  pedido sigue guardado. Revísalo antes de confirmar.» sobre el resumen del pedido. Si el menú nuevo no
  tiene resumen, el chat pasa a una persona y ese mensaje lista los productos, sin marcarlos como
  confirmados. Pedir una persona, darse de baja y tocar una forma de pago siguen igual. Un pedido vencido
  o que se quedó sin productos no recibe este aviso. Sin pedido abierto, siempre empieza desde el saludo. Límite aceptado: si el
  negocio publica una pregunta cambiada mientras un cliente que ya confirmó está en ella, y su siguiente
  mensaje es la foto de un comprobante, el chat pasa a una persona sin la tarjeta del pedido.
- **Formulario con un pedido abierto** (m-25396782). Si el menú tiene resumen, el cliente ve primero su
  pedido, con «Ya tienes un pedido empezado. Confírmalo o cancélalo para hacer otro.» Si lo cancela, el
  formulario sale la próxima vez que pida; si lo confirma, el pedido sigue su curso normal. Si igual envía
  un formulario que ya tenía en el chat, el pedido del formulario se registra como siempre y la tarjeta del
  pedido en Chats muestra «Pregúntale si también quiere esto, que dejó pendiente» con los productos y la
  nota. No suman al total ni a la tarjeta de pago.
- **Cuánto dura:** 24 horas desde la última tarjeta. Cuando un chat que tuvo una persona vuelve al menú,
  ya no aplica.
- **En Chats:** «Mandó un comprobante» en la fila y en la cabecera, mientras el chat está «Por responder»
  y nadie lo ha tomado. Se va cuando alguien responde, toma el control o lo devuelve al menú. No es
  «Pago por revisar» (§4), que es el comprobante de un pedido y se confirma con «Pago recibido»; si
  están los dos, se ve ese.

### 3.3 Pasar un menú que ya existe al formulario de pedido (m-25362551)

En «Tu menú de bienvenida», el botón **«Usar mi formulario de pedido»** aparece cuando el menú abierto
no tiene nada por corregir, todavía no abre el formulario y el negocio tiene uno publicado. Sirve para
cualquier negocio y solo mueve los caminos que calcula `menus/order_form_upgrade.py`. Con cambios sin
guardar, en su lugar se ofrece «Guardar mis cambios»: Qualify no los guarda ni los pierde por su cuenta.

1. **«¿Dónde piden tus clientes?»** Solo si no está claro. Nada viene marcado y se puede marcar más de
   uno; lo que cambia junto con lo marcado (por ejemplo, escribir «pedir») se muestra marcado y en gris, no
   se puede cambiar y una sola línea bajo el grupo lo explica.
   Si el menú no tiene lista, avisa que, si ninguno es para pedir, hay que agregar una respuesta. Sin
   botones ni opciones, lo dice y lleva a «Agregar una respuesta».
2. **«¿Cómo quieres que pidan?»** Solo si el menú tiene lista. «Formulario y lista» es lo recomendado
   con el formulario sin precios; «Solo el formulario», con el que muestra productos y precios al día
   (y avisa que recibe un producto por pedido).
3. **«Así va a cambiar tu menú».** Una fila por cambio, con «Hoy» y «Después», incluidos «Agregar más» y
   «Formas de pago». Si queda la lista y un solo botón que cambia nombra el menú («Ver menú y pedir»),
   propone «Hacer un pedido» como cambio opcional, sin marcar.

**«Guardar sin publicar»** crea otra versión, la abre y reinicia la prueba. **Nunca publica:** los
clientes siguen con la versión publicada, y la anterior queda guardada. «Cancelar» no cambia nada. Si el
menú cambió en otra pestaña mientras tanto, no guarda, abre la versión más nueva y lo explica. Un cambio
que llega a la pantalla mientras se guarda nunca se pierde: se queda sin guardar y se avisa.

## 4. Lo que ve el dueño en Chats

- **Estados** (`signal_pill`, texto + tono, en la fila de la lista y en la cabecera junto a «Respondes
  tú»): «Esperando el pago» (neutral) tras la tarjeta · **«Pago por revisar»** (warn) en cuanto el
  cliente manda algo (foto o texto) · «Paga al recibir» (neutral) · «Pago recibido» (ok, ese día).
  Filtro nuevo «Pago por revisar» junto a Abiertos · Cerrados · Sin leer.
- **Tarjeta del pedido** (la de hoy, `_order_card`): fila «Paga con: Pago móvil (en bolívares)» y el
  botón principal **«Pago recibido»** (antes de «Pedido listo»). Al tocarlo, hoja pequeña:
  «¿Ya te llegó el pago de {nombre}?» · «Busca la referencia en tu banco antes de confirmar.» · texto
  editable ya escrito: **«¡Pago recibido, gracias! Ya estamos preparando tu pedido.»** (hipótesis
  para rubros que no son de comida, perfil §5 pregunta 4) · [Enviar y marcar pagado] [Todavía no].
- Secundario **«No lo encuentro»**: no envía; escribe en el cuadro «Todavía no nos aparece tu pago.
  ¿Nos mandas la foto del comprobante o el número de referencia?» y el dueño toca «Enviar».
- **Cómo se limpia:** solo con «Enviar y marcar pagado». La tarjeta dice «Pago recibido · lo confirmó
  Ana a las 3:42 p. m.» No hay deshacer (el mensaje ya salió): por eso la hoja.
- Fuera de las 24 h la hoja no envía: «Ya pasaron 24 horas. Márcalo pagado y avísale con un mensaje
  aprobado.» [Marcar pagado sin avisar].

## 5. «Formas de pago» en el selector del chat (Orbit, m-24955785)

Opción «Formas de pago» · «Tus datos para que te pague, con tu QR.» Pasos: ① qué mandar → ② «¿Cuál
forma de pago?» (`choice_card`: miniatura, nombre, moneda, «Actualizado el …») → ③ «Revisa y envía»:
la misma tarjeta; si el chat tiene pedido, con su «Total»; si no, sin esa línea. El pie **no se edita
aquí** (evita cambiar una cuenta por error): enlace «Cambiar estos datos» → Formas de pago, vuelve con
«‹ Volver al chat». Desde el Orbit abre en ② («Paso 1 de 2»); con una sola activa, directo a ③.
Enviarla en un chat con pedido lo marca «Esperando el pago». Sin formas: «Aún no cargas tus formas de
pago» [Agregar forma de pago].

## 6. Negocio sin formas de pago

El recorrido queda como hoy. Avisos: (a) Respuesta automática, paso del pedido: `callout` info «Tus
clientes pueden elegir cómo pagarte al terminar su pedido.» [Agregar formas de pago]; (b) la respuesta
«Formas de pago» del menú de inicio se arma sola con las activas: «Aceptamos Pago móvil (en bolívares),
Bre-B Bancolombia (en pesos) y efectivo al recibir. Te pasamos los datos al terminar tu pedido.»; sin
ninguna, se queda el texto del dueño; en un menú con §3.2, la última frase cambia por la de ahí; (c) el vacío del selector (§5).

## 7. Maquetas (375 px)

```
① Formas de pago                    ② Paso 4 de 4
┌───────────────────────────────┐   ┌───────────────────────────────┐
│ Estado Perfil [Pagos] QR Act. │   │ ‹ Atrás           Paso 4 de 4 │
│ Formas de pago                │   │ Así le llega a tu cliente     │
│ Tu cliente las elige al termi-│   │        ┌────────────────────┐ │
│ nar su pedido...              │   │        │ [  QR  ]           │ │
│ ⠿ [QR] Pago móvil         ⋯   │   │        │ Banco de Venezuela │ │
│        En bolívares           │   │        │ (0102) · RIF ...   │ │
│        5 nov.   (●) La ofreces│   │        │ Total: $18 (ejem.) │ │
│ ⠿ [QR] Bre-B Bancolombia  ⋯   │   │        │ Te confirmamos el  │ │
│ ⠿ [$]  Efectivo  Sin QR   ⋯   │   │        │ monto en bolívares.│ │
│ Con hasta 3, botones; con más,│   │        │ Cuando pagues, ... │ │
│ una lista.                    │   │        └────────────────────┘ │
│ [ + Agregar forma de pago ]   │   │ (●) Ofrecerla desde ya        │
└───────────────────────────────┘   │ [           Guardar         ] │
                                    └───────────────────────────────┘
③ WhatsApp del cliente              ④ Chat del dueño
┌───────────────────────────────┐   ┌───────────────────────────────┐
│ Bianki: ¿Retiras o te lo...?  │   │ ‹ Chats   María G.            │
│ Tú: Envío · Calle 5 #12       │   │ [Respondes tú][Pago por revisar]│
│ Bianki: ¿Cómo quieres pagar?  │   │ ┌ Pedido confirmado  3 prod. ┐│
│ Total: $18                    │   │ │ 2 Shawarma pollo     $10   ││
│ [Pago móvil][Bre-B][Efectivo] │   │ │ Total               $18    ││
│ Tú: Pago móvil                │   │ │ Paga con: Pago móvil (Bs)  ││
│ Bianki: [QR] Banco de Vzla... │   │ │ [Pago recibido] No lo encuentro│
│ Total: $18 · Te confirmamos...│   │ └────────────────────────────┘│
│ Cuando pagues, envíanos...    │   │ María: [foto] Ref 00987654    │
│ Tú: [foto] Ref 00987654       │   │ Escribe una respuesta…  [Env.]│
└───────────────────────────────┘   └───────────────────────────────┘
```

## 8. Entregas para `reflex-ui-engineer` / `backend-engineer`

- **PR 1 — las formas de pago:** tabla `brand_payment_methods` (§3.1 + `pay_on_delivery`, nombre ≤ 20,
  instrucciones ≤ 900, máx. 10 activas) y la subpestaña «Formas de pago» con lista, orden, interruptor,
  borrar y los 4 pasos con vista previa. No cambia nada de lo que ve el cliente.
- **PR 2 — el cobro:** nodo `payment_method`, tarjeta QR + pie, estados y filtro, «Pago recibido»,
  «No lo encuentro», opción del selector (y del Orbit con m-24955785), avisos de §6.

## 9. Preguntas para el fundador

1. ¿Las formas de pago van en WhatsApp → Tu número (recomendado) o en Configuración, como decía §3.1?
2. Si el cliente elige «Retiro en el local», ¿igual le preguntamos cómo pagar o paga en caja?
   (hipótesis: en Bianki muchos pagan al retirar).
3. Con «te confirmamos el monto en bolívares», la cajera escribe el monto a mano. ¿Sirve así en esta
   versión, o la tasa del día de la carta de Pedidos entra ya?
