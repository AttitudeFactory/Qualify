# ADR 53 — Fuentes de datos del catálogo: conectar, sincronizar y sugerir en capas

**Estado:** `[PROPUESTO — principal-architect, 2026-12-25, pendiente de firma del fundador]`
**Ticket:** m-25415520 · **Épica única:** m-25414879 ([de Conectores a Contenido](epicas-conectores-a-contenido.md)) · **Reemplaza** el resumen de ADR 53 de la [propuesta anterior](epica-sugerencias-sincronizacion.md).
**Numeración:** el 2026-12-25 `origin/main` no tiene `docs/adr-53-*` ni fila 53 en §6 de `docs/arquitectura.md`. La última migración es `0216` (comprobado en `15263e5e9`). Comprobar de nuevo al abrir el PR.
**Evidencia:** `[V]` código leído en `0a1a338f4` y `15263e5e9` · `[SUPUESTO]` criterio nuestro. Detalle: [diseño](diseno-fuentes-catalogo.md). `A/` = `packages/api/src/qualify_api/`.

> **Este ADR no elige una herramienta de conectores.** Python propio y Corsair corrieron la misma lista, **solo con un Google simulado**; con cuentas reales no se ha probado nada. Esa decisión necesita la prueba con cuentas reales (historia CON-15) y la firma del fundador.

## 1. Contexto

El dueño quiere conectar su lista o su página una vez y mantener al día sus productos. Hoy:

- Los productos se cargan a mano, o una sola vez con IA desde una foto, un PDF o una página (`A/whatsapp/menus/import_ai.py`) `[V]`. Esa carga crea solo los de nombre nuevo y **no guarda la dirección ni el origen** (`Qualify/whatsapp_menu_provider.py:754-813`) `[V]`. No existe sincronización de la página ni un módulo de sugerencias.
- **De ningún producto se sabe de dónde vino.** `create_product` no recibe ese dato (`A/catalog/service.py:396`) `[V]`; solo quedan quién y cuándo.
- `brand_products` no guarda fuente, identificador externo ni quién editó cada campo (`A/catalog/models.py:44-86`) `[V]`.
- 21 archivos fuera de `catalog` consultan esa tabla directamente `[V]`.
- El precio se escribe sin comprobar el valor visto; solo las existencias tienen ese control (`A/catalog/service.py:451`) `[V]`.
- Quien publica no revisa si el producto sigue vigente (`A/planner/publishable.py`) `[V]`.

**Decisiones del fundador (2026-12-25) que este ADR aplica:**

- Solo los precios se aplican solos, con aviso y deshacer. Lo demás se aprueba.
- Un precio que la IA lee en una página se aprueba hasta medirlo.
- Si el precio escrito a mano y el de la lista no coinciden, se pregunta una vez. Al aprobar, sigue la lista. La primera sincronización no cambia ninguno sola.
- Una publicación programada de algo que ya no se vende se detiene y se pregunta.
- Se conecta en «Tus conexiones», con «Tus redes» y «Tus listas y tu página». Los datos se eligen en Galería.
- El dueño elige cada cuánto se actualiza **al conectar**.
- La página con la que ya se cargaron los productos del negocio piloto pasa a este módulo, con una sincronización por defecto. Se refiere a la **carga de productos**, no a la conexión de visitas: lo aclaró el mismo día.
- Hay que saber de qué conexión o fuente vino cada pieza, y volver al concepto de «pieza» para lo que sirve de referencia.
- Todo va en una sola épica, junto con la biblioteca de fotos y videos de la Galería.

## 2. Decisión

1. **Seis bloques, dos módulos nuevos.** `A/sources` (Conectores) y `A/catalog_updates` (Sincronización y Sugerencias, con contratos separados dentro del mismo paquete). `catalog` sigue siendo la única versión vigente y ya contiene la Galería. Contenido no cambia de lugar.
2. **Dirección.** `catalog_updates` importa `sources` y `catalog`; ninguno lo importa a él. Lo cuidan `test_module_cycles.py`, que ya rechaza las dependencias inversas `[V]`, y una prueba de capas nueva.
3. **El conector no conoce el tipo de catálogo.** Recibe nombres y descripciones de campos; entrega registros como texto, si la lectura fue completa, fecha y errores. El pedido lleva la lectura anterior; una lectura a medias es `ok` con `completa: false`; una espera dice cuándo reintentar.
4. **La fuente y su uso son cosas distintas.** Una fuente admite varias sincronizaciones; un producto, vínculos con varias. **La frecuencia es de la fuente**: diaria, semanal o a mano en páginas y enlaces (diaria por defecto); en un archivo subido es un recordatorio. Se cambia y se pausa cuando se quiera.
5. **Seis tablas:** `data_sources`, `data_source_reads`, `catalog_syncs`, `catalog_sync_items`, `catalog_suggestions` y `catalog_changes`. Todas con `tenant_id` y RLS forzada. Las colas son filas de Postgres; el trabajo corre como un segundo bucle en el contenedor de `media-worker`, sin servicio nuevo, con reintentos espaciados, pausa tras fallas repetidas y tope de gasto reservado antes de llamar a la IA.
6. **Contrato de lectura del catálogo** (`CatalogItem`), propiedad de `catalog`, para todos los que consumen productos. Los lectores actuales pasan por grupos, sin reescritura.
7. **Producto e inmueble comparten `brand_products`**, con `kind` y una tabla de detalle 1:1. No se agrega hasta que los lectores hayan pasado al contrato.
8. **Por campo, manda quien lo escribió por última vez.** Sin historial, el campo es del dueño. La diferencia se pregunta una vez; aprobarla hace que el campo siga la lista.
9. **Qué se aplica solo:** el precio exacto de un campo que ya sigue la lista, con frenos, aviso y deshacer. El precio leído por IA se aprueba hasta que haya una medición y el fundador la acepte. Lo demás se aprueba. **Una lista no propone retiros hasta que exista detener lo programado** (punto 13).
10. **Una lectura fallida, parcial o sin acceso nunca crea bajas ni cierra sugerencias por ausencia.** Desconectar no borra productos.
11. **Las sugerencias tienen cuatro estados** (abierta, aplicada, rechazada, cerrada) y un motivo de cierre. Pueden vencer; el reloj se detiene si la fuente falla.
12. **Cada publicación guarda la referencia y la copia** de los productos que usó.
13. **Una publicación programada de algo que ya no está se detiene** hasta que el dueño decida. Los anuncios no se pausan y el catálogo de WhatsApp lo sube una persona (ADR 48).
14. **«Tu página web» es una fuente de productos.** La dirección es `brand_business_info.website`, sin otra copia; si cambia, se pausa y se pregunta. Una página que ya se usó para cargar productos se conecta, se enlazan los que existen y queda con revisión diaria **en pausa** hasta la primera revisión del dueño. Esa primera lectura no cambia ningún producto. Las visitas de la página no entran: siguen en su módulo, sin cambios.
15. **Cuenta como cambio solo lo que importa.** La huella ignora los montos en otra moneda y la tasa del día. La moneda se fija en la sincronización y nunca se convierte.
16. **«Pieza» y «publicación»** `[A CONFIRMAR AL FIRMAR]`. *Pieza* es cada cosa de la Galería que sirve de referencia para crear: un producto, una foto, un video; un inmueble en la fase 2. *Publicación* es lo que se crea con piezas. Es nuestra lectura de lo que pidió el fundador. En pantalla cada tipo lleva su nombre. Primero los textos que hoy llaman «pieza» a lo creado pasan a «publicación» (GAL-08). Las tablas y el código no se renombran.
17. **Toda pieza guarda de dónde vino, al crearse y por cualquier camino.** Sin origen no se crea.
    - **Productos:** fila «creado» de `catalog_changes`, en la misma transacción, con el nombre y la dirección copiados. `create_product` la exige.
    - **Fotos y videos:** columnas en `business_media`, donde ya están el archivo y el corte.
    - Lo usan solo la ficha y el filtro de Galería; `CatalogItem` no lo lleva. Desconectar una fuente no lo borra.
    - Lo ya cargado dice «No lo sabemos». No se adivina. El dueño puede decirlo, y queda como dicho por él.
    - Es distinto de quién manda hoy en cada precio (punto 8).

## 3. Alternativas descartadas

| Alternativa | Por qué no |
|---|---|
| Archivos y páginas dentro de `connections` | Esa tabla exige una app de Meta o TikTok y permisos; habría que debilitar reglas de los ADR 22 y 25 |
| Cinco módulos de código, uno por concepto | Comparar, cerrar y vincular van en una transacción; separarlos la esconde o exige mensajería |
| Un solo módulo para todo (diseño anterior) | Mezcla el acceso a la fuente con el uso: una fuente no podría alimentar dos sincronizaciones |
| Fuente e identificador como columnas de `brand_products` | Solo admite una fuente por producto |
| Tabla propia para inmuebles | Cinco tablas apuntan a `brand_products`; cada una necesitaría una segunda referencia |
| Atributos en JSON | Sin validación ni filtros confiables |
| Frecuencia en la sincronización | La lectura es de la fuente: dos sincronizaciones pedirían dos horarios para una misma lectura, y el dueño la elige antes de decidir qué datos usar |
| Traer las visitas de la página a esta épica | Son datos de otra clase y no traen productos; el fundador aclaró que no las pidió |
| Origen como columnas de `brand_products` | Lo tendrían a mano los 21 lectores, que no deben conocerlo; y al llenar lo antiguo se confunde lo registrado con lo dicho después. Solo gana en el filtro, que con decenas de productos por marca no pesa |
| Deducir el origen de lo ya cargado por fecha o nombre | Sería inventar un dato |
| Un módulo de código para la Galería | Las fotos y los videos ya viven en `catalog` |
| Huella de la página completa | Con varias monedas cambia cada día: una lectura con IA diaria y sugerencias falsas |
| Un servicio nuevo para revisar a diario | El servidor tiene unos 4 GB y `media-worker` ya tiene la cola |
| Vincular solo por parecido de nombre | Cambia el precio del producto equivocado |
| Avisar a Contenido con eventos | Contenido ya compara al leer; un bus agrega partes sin beneficio |
| Pasar todos los lectores antes de empezar | No hace falta para productos; solo para inmuebles |
| Una plataforma externa para Excel y web | El MVP no la necesita, y agrega un servicio en un servidor de unos 4 GB |

## 4. Relación con otros ADR

- **21c (asistido, nunca autónomo):** aplicar un precio de la lista del dueño no envía ni publica nada, pero lo que el cliente ve en el menú cambia al instante. El fundador ya aprobó «solo los precios»; con la firma confirma también este efecto. Detener una publicación es dejar de actuar, no actuar.
- **23, 29, 38:** sin cambios. Instagram, anuncios y WhatsApp siguen en `connections`.
- **31 (un Postgres):** se cumple. Con 1.000 negocios a diario son 365.000 lecturas al año, casi todas sin cambios; esas se borran a los 90 días `[SUPUESTO]`.
- **46:** la tabla de `docs/arquitectura.md` dice PROPUESTO y el archivo dice FIRMADO. No afecta esta decisión; conviene corregirlo.
- **48:** sin cambios. Los precios automáticos harán más frecuente que el catálogo de Meta quede atrasado.

## 5. Consecuencias

**A favor.** Una fuente nueva solo toca `sources`; un tipo nuevo solo toca `catalog`. Hay historial y deshacer. Cada dato aplicado sin aprobación individual lleva fuente, lectura y versión. De cada pieza nueva se sabe de dónde vino. Una revisión sin cambios no cuesta nada.

**En contra.** Seis tablas, dos módulos y cinco columnas de origen (cuatro en `business_media`, una en `gallery_jobs`). El origen obligatorio de un producto lo cuidan una función y las pruebas, no la base de datos. Hay que cambiar todos los caminos que hoy crean piezas. Dos consultas para mostrar un producto con su procedencia. La primera sincronización siempre pide revisión. Los inmuebles esperan a que terminen de pasar los lectores. Mientras no haya medición, en una página los precios **no** se aplican solos, aunque se revise a diario. La revisión periódica entra en el MVP y lo alarga.

**Obligatorio antes del precio automático:** guardar un precio solo sobre el valor visto (CAT-01) e historial (CAT-02).

**Procedencia.** La excepción de `docs/arquitectura.md` §1.6 cubre lo aprobado uno por uno. Un precio automático o aprobado en grupo no entra: guarda lectura, versión del lector y, si hubo IA, modelo e instrucción. Esa excepción no exime del origen: un producto aprobado uno por uno también dice de dónde vino.

**Privacidad.** Se guardan solo las columnas elegidas. Es un matiz a la regla de conservar lo crudo, porque un Excel puede traer costos o datos de personas. El archivo entero espera en Postgres solo mientras el dueño elige columnas, y se borra al confirmar o a las 24 horas. La dirección de una página se guarda sin lo que va después de «?».

## 6. Qué lo reabriría

- Otro productor de sugerencias que no sea una sincronización: separar Sugerencias en su propio módulo.
- Un tercer tipo de catálogo, o más de la mitad de los campos fuera de lo común: revisar la tabla compartida.
- Una sola aplicación automática de un precio equivocado que llegue a un cliente: volver a aprobación hasta entender la causa.
- Más de 100 sincronizaciones atrasadas o falta de memoria en `media-worker`: evaluar un proceso aparte, con tabla de opciones.
- La medición del precio leído por IA, con la aceptación del fundador: pasar a aplicarlo solo.
- El gasto de IA de un negocio llega al tope con pocos cambios reales: revisar la huella.
- Si alguien fuera de la Galería necesita el origen de los productos, o filtrar por él resulta lento: copiar la clase de origen a una columna.
- El resultado de CON-15 con cuentas reales: puede agregar un conector de terceros **dentro** de `sources`, sin cambiar el resto.

## 7. Pendiente de confirmar

- El significado de «pieza» (punto 16): se confirma al firmar. Si se firma, hay que ajustar la regla que hoy prohíbe esa palabra en la Galería (`docs/epica-ux-navegacion-experiencia.md:516`).
- Elección de la herramienta para hojas privadas: falta revocación, permiso limitado a un archivo y renovación con cuentas reales.
- Umbrales: freno de 30 % con mínimo de 5, vencimiento de 60 días, 3 lecturas para una baja en la web, frecuencia por defecto y frenos de reintento `[SUPUESTO]`.
- Costo real de leer una página y memoria de abrir un Excel en producción: sin medir.
- El orden de lo que sigue al MVP (enlaces, inmuebles, hojas privadas): es recomendación nuestra.
