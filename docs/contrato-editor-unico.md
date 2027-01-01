# Contrato del editor único: el bloque «parte con IA»

`[CONSTRUIDO EN PR 1]` · m-25129405 · ADR 50 §13.2 y §13.6 (firmados por Deivid el 2026-11-26) · plan: `docs/plan-editor-unico-clip-partes.md`.

Este documento es el contrato contra el que la sesión del editor hace los PR 6 a 8 (§13.7). El PR 1 solo trae **funciones puras**: no escribe filas, no paga nada y no tiene migración. Crear el Clip con sus partes (PR 2), cambiarlas después de crear (PR 3), aprobar y pedir los finales (PR 4) y pasar del plan a los bloques (PR 5) vienen después.

## 1. El interruptor

| Variable | Valor | Qué hace |
|---|---|---|
| `QUALIFY_CLIP_AI_PARTS` | `off` (por defecto, en `.env.example` y `deploy/.env.prod.example`) | Cualquier bloque `ai_part`, o cualquier entrada de `media.ai_parts`, se rechaza con `switched_off` **antes de leer nada** (ni la biblioteca de efectos). Un Clip sin partes con IA se lee igual que antes. |
| | `on` | Corren las reglas del §3. Hasta el PR 2, `create_draft` igual rechaza el bloque (`recipe_unavailable` en `segments[i]`): el Clip con partes con IA lo crea su propio servicio. |

- Cualquier valor que no sea `on`, `off` o vacío se lee como apagado y queda en el registro.
- La pantalla necesita además `QUALIFY_CLIP_EDITOR` encendido. El servidor solo lee `QUALIFY_CLIP_AI_PARTS`.
- Se enciende con las condiciones del §13.8 y el OK de Deivid.

Código: `qualify_api.creative.video_pipeline.ai_parts` (`CLIP_AI_PARTS_SWITCH`, `clip_ai_parts_on()`).

## 2. La forma del bloque

Un bloque «parte con IA» es un `SourceSegment` más en `media.segments` del Clip, en su lugar de la línea de tiempo:

```json
{
  "kind": "ai_part",
  "key": "ai_part:0",
  "start_s": 0,
  "end_s": 5,
  "speed": 1,
  "rotate": 0,
  "transition_in": {"effect_id": "fundido", "version": 2, "params": {"duration_s": 0.5}}
}
```

- **`key`**: no es un archivo. Es `ai_part:<n>`, donde `n` es la posición (desde 0) de su entrada en `media.ai_parts`. Para armarla: `qualify_creative.schemas.ai_part_key(n)`. Para leerla: `SourceSegment.ai_part_at` (None en una foto o un video propio).
- **`start_s`** es siempre 0 y **`rotate`** siempre 0: el tipo rechaza otra cosa (`ValidationError`; la pantalla nunca los escribe).
- **`end_s`** es lo que dura el bloque en el video: los `seconds` de su entrada (1 a 10, enteros).
- **`speed`** es 1: un bloque con IA va siempre a ×1 (`ai_part_with_speed`).
- **`transition_in`** es su unión con el bloque anterior, igual que la de cualquier bloque (§10 del ADR 50). Sin unión (`None`) es «Corte».

Cada bloque apunta a **una** entrada de `media.ai_parts`, y cada entrada tiene **un** bloque:

```json
"ai_parts": [
  {
    "mode": "reference",
    "seconds": 5,
    "description": "Una arepa recién salida de la plancha",
    "analysis_id": null,
    "shot_indexes": [],
    "trim_start_s": null,
    "trim_end_s": null,
    "clip_image_keys": null,
    "mode_rule_version": 1,
    "mode_reason": "no_source"
  }
]
```

- Cada entrada es un `VideoPartPlan` **sin cambios**: modo (`reference` = «Nueva», `edit` = «Igual al original», `extend` = «Sigue a la anterior»), segundos, recorte, descripción, fotos, análisis del reel, avisos y motivo del modo.
- Una entrada **no** lleva receta propia: sin `effects`, `text_layers`, `segments` ni `transition_in`. Los textos y los efectos van en las pistas del Clip, en segundos del video final; la unión va en el bloque (`ai_part_own_recipe`).
- La guía «Video o audio tuyo» de la parte viaja en la entrada, en `clip_video_keys` y `clip_audio_keys` (§3.1).
- Una entrada nunca es `local` (`ai_part_local`): lo que se hace con fotos y videos del dueño va como bloques propios.
- `SEGMENT_KINDS` sigue siendo `("video", "photo")`: son los tipos que el editor escribe hoy. El editor agrega `ai_part` a su copia del contrato (`Qualify/editor_preview_contract.py`) en el PR 6; la prueba de paridad se ajusta en ese mismo PR.

## 3. Las reglas, sus códigos y sus textos

Todas viven en `validate_recipe` y en `validate_brief_recipe` (la que llama el servidor en cada pedido nuevo, por medio de `refuse_unbuilt_recipe`). Cada problema llega como `RecipeProblem(code, part, field, duration_s)`. En un Clip, `part` es `None` y `field` dice dónde está: `segments[i]` es el bloque `i + 1` que ve el dueño y `ai_parts[n]`, la entrada `n`. Los textos están en `AI_PART_TEXTS` y se piden con `ai_part_text(code)`.

| Código | Cuándo | `field` | Texto para el dueño |
|---|---|---|---|
| `switched_off` | Hay un bloque con IA o una entrada en `ai_parts` y el interruptor está apagado. Sale solo, antes de leer nada | `segments[i]` (o `ai_parts`) | Las partes con IA todavía no están disponibles. Quítalas para crear tu video. |
| `too_many_blocks` | Más de 8 bloques entre propios y con IA (`SEGMENTS_MAX`). **Es defensa:** con 9 bloques el tipo (`MediaInputs.segments`, `max_length=8`) responde antes con `ValidationError`; solo llega aquí una receta armada sin validar. La pantalla nunca debe mandar más de 8 | `segments` | Tu video puede tener hasta 8 fotos, videos o partes con IA. Quita una para seguir. |
| `too_many_ai_children` | Más de 6 hijos de IA: partes con IA + escenas del personaje (+ avatares que el Clip espera). Comparten `part_index` 1 a 6 | `ai_parts` | Entre partes con IA y escenas del personaje puedes tener hasta 6 en un video. Quita una para seguir. |
| `extend_needs_block_before` | Una parte «Sigue a la anterior» al principio del video, sin nada antes (§3.2) | `ai_parts[n].mode` | «Sigue a la anterior» necesita una parte con IA justo antes. Pon esta parte después de una, o elige «Nueva». |
| `extend_after_own_media` | Una parte «Sigue a la anterior» justo después de una foto o un video del dueño: hoy no se puede continuar material propio (§3.2) | `ai_parts[n].mode` | «Sigue a la anterior» solo continúa una parte con IA, no una foto o un video tuyo. Pon una parte con IA justo antes o elige «Nueva». |
| `extend_not_same_moment` | Una parte «Sigue a la anterior» que el plan no partió del mismo momento del reel que la parte con IA de antes (§3.2). Solo se ofrece «Nueva»: «Igual al original» no es una salida segura aquí (§3.2) | `ai_parts[n].mode` | «Sigue a la anterior» solo sirve si esta parte y la anterior salen del mismo momento del video de inspiración. Elige «Nueva». |
| `extend_own_video_speed` | Con `QUALIFY_CLIP_EXTEND_OWN_VIDEO` encendido (PR 2): una parte «Sigue a la anterior» justo después de un video propio que no va a ×1 | `ai_parts[n].mode` | Ese video va rápido o lento. Déjalo a velocidad normal para continuarlo. |
| `extend_own_video_short` | Con `QUALIFY_CLIP_EXTEND_OWN_VIDEO` encendido (PR 2): una parte «Sigue a la anterior» justo después de un video propio de menos de 2 s | `ai_parts[n].mode` | El tramo que usas del video que subiste dura menos de 2 segundos. Alarga el tramo o elige «Nueva». |
| `extend_own_video_past_end` | m-25188613: lo dice el productor antes de gastar — el final marcado del video propio pasa más de 50 ms del final del archivo | `ai_parts[n].mode` | El video que subiste termina antes del final del tramo que marcaste. Acorta el tramo o elige «Nueva». |
| `edit_needs_reel_window` | Una parte «Igual al original» sin el análisis del reel y sus cortes (`analysis_id` y `shot_indexes`) | `ai_parts[n].shot_indexes` | «Igual al original» solo sirve con partes que vienen de un video de inspiración. Elige «Nueva». |
| `ai_part_with_speed` | Un bloque con IA a otra velocidad que ×1 | `segments[i].speed` | Las partes con IA siempre van a velocidad normal. Quita la cámara rápida de esta parte. |
| `own_media_too_short` | El Clip lleva partes con IA **y** escenas o avatares, y menos de 3 s entre sus fotos y videos propios **y** sus partes con IA (§14.6 del ADR 50: una parte con IA cuenta como material propio). Un Clip de solo partes con IA, o de avatar más partes con IA, es válido; uno de solo avatares sigue rechazado (`avatar_needs_own_media`) | `segments` (con `duration_s`) | Con un personaje en tu video necesitas al menos 3 segundos de tus fotos o videos. Agrega más o alarga los que ya tienes. |
| `ai_parts_mismatch` | Un bloque apunta a una entrada que no existe o que ya usa otro bloque, o una entrada no tiene bloque | `segments[i]` o `ai_parts[n]` | Tuvimos un problema con una de tus partes con IA. Quítala y agrégala de nuevo. |
| `ai_part_length_mismatch` | El bloque no dura los `seconds` de su entrada | `segments[i].end_s` (con `duration_s`) | Una parte con IA no dura lo que marcaste. Cambia sus segundos para que coincidan. |
| `ai_part_outside_clip` | Un bloque con IA o `ai_parts` fuera de un Clip normal armado con bloques (`clip_reference_mode="local"`): en una parte de un video por partes, en un Clip hecho por Seedance o en otro tipo de pieza | `segments[i]` o `ai_parts` | Las partes con IA solo se pueden usar en un video que armas con tus fotos y videos. Quita esta parte para seguir. |
| `ai_part_local` | Exactamente cuando una entrada de `ai_parts` está en modo `local` (hecha con fotos y videos del dueño); ningún otro caso da este código | `ai_parts[n].mode` | Para usar tus fotos y videos no necesitas una parte con IA. Agrégalos directo en tu video. |
| `ai_part_own_recipe` | Una entrada con efectos, textos, tramos o unión propios | `ai_parts[n]` | Los textos, efectos y uniones van en tu video, no dentro de la parte con IA. Quítalos de esta parte y agrégalos al video. |
| `ai_part_guide_type` | «Video o audio tuyo» que no es un video `.mp4`/`.mov` ni un audio `.mp3`/`.wav` (§3.1) | `ai_parts[n].clip_video_keys[i]` o `ai_parts[n].clip_audio_keys[i]` | No podemos usar ese archivo como guía. Sube un video MP4 o MOV, o un audio MP3 o WAV. |
| `malformed_key` / `foreign_key` (de siempre) | Un archivo de guía o una foto de la entrada que no es una ruta del negocio, o que es de otro negocio (§3.1) | `ai_parts[n].clip_video_keys[i]`, `…clip_audio_keys[i]` o `…clip_image_keys[i]` | Los textos de siempre de esos códigos. |

### 3.1 «Video o audio tuyo»: la guía de cada parte con IA

Deivid pidió en el diseño firmado (m-25026602) mantener «Video o audio tuyo» como guía **por cada parte con IA**; en la pantalla va en «Más opciones» del panel del bloque. **Ya existe** en el flujo de partes de hoy y viaja igual en la entrada de `media.ai_parts`, sin cambiar `VideoPartPlan`:

```json
{
  "mode": "reference",
  "seconds": 5,
  "description": "Alguien baila con la arepa en la mano",
  "clip_video_keys": ["uploads/<negocio>/mi-baile.mp4"],
  "clip_audio_keys": ["uploads/<negocio>/mi-cancion.mp3"]
}
```

Respuestas para el carril B, comprobadas en el código de `main` (2026-11-26):

1. **¿Se aceptan `clip_video_keys` y `clip_audio_keys` en una entrada `ai_part`, y el PR 2 los pasa a Seedance igual que hoy?** Sí. Son campos de `VideoPartPlan` (`_PartSource`, hasta 3 videos y 3 audios, `CLIP_MAX_VIDEOS` / `CLIP_MAX_AUDIOS`) y la entrada los guarda sin cambios. Hoy `parts._child_brief` los copia al brief del hijo y el productor los manda como `reference_videos` y `reference_audios` (`media.MediaProducer`: los videos van preparados a 720p y recortados al límite del modelo; con guía, el prompt de la parte es el de «referencias», `PART_REFERENCE_MEDIA_PROMPT_VERSION*`). El PR 2 reusa ese hijo y ese productor sin tocarlos (§13.2), así que la guía llega a Seedance igual que hoy.
2. **¿En qué modos valen?** Solo en **«Nueva» (`reference`)**, confirmado:
   - «Sigue a la anterior» (`extend`): el tipo rechaza cualquier video o audio propio (`ValidationError`, «an extend part cannot use its own reference video or audio»; también `parts_plan` con `PLAN_MODE_FORBIDDEN`). Seedance continúa el bloque anterior.
   - «Igual al original» (`edit`): el tipo acepta **un** video y **ningún** audio, pero ese video es **la ventana del reel** que se copia (cortada antes, VE-09), no una guía del dueño. Un `edit` con audio o con más de un video no se puede ni leer (`ValidationError`).
   - Por eso **la pantalla ofrece «Video o audio tuyo» solo en «Nueva»**. Estos rechazos son del tipo (estructurales, sin `code`): la pantalla nunca debe escribirlos. Si el dueño cambia una parte con guía a otro modo, la pantalla quita la guía antes de guardar.
3. **¿Se revisa que las claves sean del negocio?** Sí. `validate_recipe(…, tenant_id=…)` (y por lo tanto `refuse_unbuilt_recipe` en cada pedido nuevo) revisa cada clave de `clip_video_keys`, `clip_audio_keys` y `clip_image_keys` de cada entrada con `owned_by`: `malformed_key` si no es una ruta del negocio y `foreign_key` si es de otro, en `ai_parts[n].clip_*_keys[i]`. Es la misma regla que hoy aplica `media` a las partes (`media._key_problems`, que también revisa el brief del hijo cuando se crea; esa lista todavía no recorre `media.ai_parts` del Clip, y el PR 2 la amplía).

**Qué más se valida:**

- **Tipo de archivo** (puro, en `ai_parts.guide_problems`): video `.mp4` o `.mov`, audio `.mp3` o `.wav` — los tipos que el productor manda (`media._REFERENCE_TYPES`). Otro: `ai_part_guide_type`.
- **Cantidad y modo:** los del tipo, de siempre (arriba).
- **Largo:** no se puede revisar sin leer el archivo, así que, como hoy, se mide al hacer la parte: el productor recorta cada video de guía al límite del modelo (Seedance 2.0: 2 a 15 s cada uno y 15 s en total; 2.5: 2 a 30 s y 30 s en total) y lo que dura entra en el cálculo del precio. Nada de esto cambia en el PR 1.

Nada de la v1 queda fuera: la guía va en «Nueva» y la pantalla puede ofrecerla desde el PR 6.

### 3.2 «Sigue a la anterior» en la v1

Se revisó el productor de hoy (VE-13: `MediaProducer._extend_brief` y `_new_extend_source` en `qualify_api/creative/media.py`). Seedance continúa **el archivo que el proveedor entregó para la parte anterior**, copiado byte a byte (BytePlus solo acepta una cara en sus propias salidas sin editar), y lo busca entre las partes hermanas (`_previous_parts`). **No sabe continuar un video ni una foto del dueño.** Además, `parts_plan` (`_editable_match`, m-24984421) y `parts.check_extend_parts` solo dejan «Sigue a la anterior» en una parte que el plan partió de una misma toma larga del reel y que empieza en el último corte de la parte de antes. La pantalla de hoy lo dice con `EXTEND_SPLIT_ONLY_REASON`.

Por eso, en la v1, una entrada `extend` vale solo si:

- tiene algo antes en la línea de tiempo (`extend_needs_block_before`);
- lo de antes es **una parte con IA**, no una foto ni un video del dueño (`extend_after_own_media`);
- nació «Sigue a la anterior» en el plan (`original_mode="extend"`), es del mismo reel que la parte de antes y empieza en su último corte (`extend_not_same_moment`).

**Por qué `extend_not_same_moment` solo ofrece «Nueva».** Se revisó si «Igual al original» sería una salida válida en ese caso, y no lo es:

- Una parte sin reel no puede ser «Igual al original» (`edit_needs_reel_window`).
- Una parte que el plan partió de una toma (`original_mode="extend"`) y pasa a «Igual al original» necesita una ventana del reel cortada de antemano en `clip_video_keys`. Sin ella, el tipo la rechaza («a converted split part cannot edit the public source without offsets», `_PartSource`).
- Aunque tenga reel, `parts_plan._can_edit_source` exige además que el reel se pueda editar (vertical, con fuente disponible y cortes aptos).

«Nueva» siempre se puede.

**`extend_after_own_media` es temporal.** Deivid eligió «Construirlo ya en el PR2» (2026-11-26, en la sesión del coordinador):

- En la v1 (este PR) se mantiene el rechazo, porque hoy el productor no sabe continuar un video propio.
- El PR 2 (m-25129406) construye «Sigue a la anterior» después de un video propio, tras una medición pagada que Deivid aprueba aparte, y levanta este código.
- Mientras tanto, la pantalla no ofrece «Sigue a la anterior» después de una foto o un video del dueño. Con `QUALIFY_PARTS_EXTEND` apagado, «Sigue a la anterior» sigue sin ofrecerse, como hoy (`EXTEND_REASON`).

### 3.3 La palabra «bloque» se queda en pantalla

**Deivid decidió (2026-11-26, en la sesión del coordinador) que «bloque» se queda en pantalla**, como había dicho el 2026-11-24. La regla D1 de las maquetas, que la prohibía, queda retirada. Por eso este PR no cambia ningún texto que ya existía solo para quitar «bloque»: los avisos de las uniones (`recipe.py`), el de «Cada bloque puede tomar hasta 1 minuto…» (`local.py` y su copia en `Qualify/clip_editor_vm.py`), `TOO_SHORT`, `FIND_HINT`, `HELP` y `NO_ROOM` quedan con las palabras de `main`. Este PR no toca `Qualify/`.

- Los textos nuevos de `AI_PART_TEXTS` no necesitan «bloque» y no lo usan.
- Tampoco dicen «línea de tiempo» (revisión de UX); lo fija `test_every_code_has_its_spanish_words`.
- El único texto que ya existía y que cambia es `local.LOCAL_TRANSITION_FAILED_TEXT`: «…las transiciones de tu video…» pasa a «…las uniones de tu video…», por la revisión de UX y no por «bloque».
- `{block}`, en `transitions_longer_than_block_text`, es la posición del elemento en la pista desde 1, la misma que muestra la pantalla. Ahora cuenta también las partes con IA.

**Reglas que ya existían y ahora también cuentan los bloques con IA** (mismos códigos y textos de siempre):

- El Clip dura de 3 a 60 s contando los bloques con IA a ×1, menos lo que se comen sus uniones (`local_length_out_of_range`, con `duration_s`).
- Las uniones de un bloque con IA son las de cualquier bloque: `transition_on_first_block`, `transitions_longer_than_block` (con `transitions_longer_than_block_text(bloque)`), y `recipe_unavailable` en `segments[i].transition_in` con `QUALIFY_CLIP_BLOCK_TRANSITIONS` apagado. La pantalla puede ofrecer solo lo que cabe con `block_transition_room_s(part, bloque)`.
- La clave de un bloque con IA nunca se revisa como archivo del negocio (`malformed_key`, `foreign_key` solo miran fotos y videos propios).

Los códigos se agregaron al final de `RecipeRefusal` (`qualify_creative.schemas.RECIPE_REFUSALS`) y no se reordenan.

### 3.4 Pistas de referencias `[CONSTRUIDO EN PR A Y PR B]` · m-25142725

Debajo del Clip, el dueño pone fotos, videos y audios en pistas, en segundos del video final. Cada parte con IA toma las que quedan debajo de ella. El PR A trae solo el contrato (forma, reglas y textos), sin migración: todo va en el JSON del brief. Crear los hijos con estas referencias es el PR B (detrás de `QUALIFY_CLIP_AI_PARTS`, ver «Al crear» más abajo).

**Forma.** `MediaInputs.clip_references` (hasta 40, `CLIP_REFERENCES_MAX`) y `MediaInputs.references_version` (0 = brief de antes; 1 = usa pistas):

```json
"references_version": 1,
"clip_references": [
  {"kind": "photo", "key": "uploads/<negocio>/arepa.png", "start_s": 0, "end_s": 14, "row": 0,
   "origin": "product", "product_id": "<uuid del producto>"},
  {"kind": "video", "key": "uploads/<negocio>/mi-baile.mp4", "start_s": 4, "end_s": 9, "row": 1,
   "origin": "owner", "product_id": null}
]
```

- `kind`: `photo`, `video` o `audio`. `start_s` ≥ 0 y `end_s` > `start_s`, en segundos del video final. `row` es solo de la pantalla (y desempata el orden).
- `origin` (m-25143472): de dónde viene. `source_id` es texto libre (1 a 500 caracteres), tal como lo tiene la pantalla, y no se escribe cuando no hay, así que un brief guardado antes se lee y se escribe igual. El servidor no inyecta nada: solo revisa que la clave sea del negocio.

  | Origen | `product_id` | `source_id` | Tipos |
  |---|---|---|---|
  | `owner` (lo eligió el dueño; todas las de antes) | no | no | foto, video, audio |
  | `product` (foto de un producto del Catálogo) | sí | no | foto |
  | `piece` (de una pieza del negocio) | no | sí: el id de la pieza | foto, video |
  | `gallery` (de la Galería) | no | opcional: el id del archivo | foto, video |
  | `stock` (de Inspiración) | no | sí: `pixabay:<id>`, solo los dígitos o el `asset_id` de `stock_assets` | foto, video |
  | `pinterest` (importada de un Pin) | no | sí: el `pin_id` | foto |

  Una clave de stock (`t/<negocio>/stock/…`) solo puede ir con `origin` `stock`, y `stock` solo con una clave de stock: una copia marcada `owner` no se puede leer. Una referencia `pinterest` necesita su Pin en `source_pins` (`image_key` igual a su `key`). Los roles no cambian: `product` da `product` y los demás orígenes `unroled_image_role`.
- Una referencia es un elemento suelto, con sus propios segundos: nada la ata a una parte. **Cuando el dueño mueve una parte con IA, la pantalla mueve con ella las referencias que quedan enteras debajo** (Deivid, 2026-11-27); el contrato no lo impide ni lo hace.
- La misma clave puede estar en `segments` (como bloque propio) y en `clip_references`, salvo un archivo de stock o la imagen de un Pin: esos solo guían a la IA y nunca entran al video (Deivid, 2026-11-14; `reference_not_for_video`). Copiar de un lado al otro copia la cadena, nunca el archivo.

**Qué recibe cada parte** (`ai_parts.references_for_parts(brief, model=None)`, pura; la pantalla la puede llamar antes de «Crear»):

- El tramo de la parte es el de su bloque `ai_part`, en segundos del video que sale: los bloques en orden y a su velocidad, como los pone `clip_avatar.virtual_brief` (los avatares que el Clip espera cuentan con su largo estimado), y cada bloque empieza donde termina el anterior menos lo que se come su unión. El final del Clip es el de `recipe.clip_seconds` sobre esos mismos bloques, avatares incluidos (`ai_parts.reference_timeline`): los rechazos de las pistas se miden con la misma cuenta. Lo mismo vale para los tiempos de sus textos y efectos y para sus uniones (m-25460092): se revisan sobre esos bloques, así que el `segments[i]` de un rechazo de unión cuenta los avatares. Como un avatar se puede quitar o fallar, el Clip también tiene que valer sin ellos: el largo se mide sobre `segments` (el total con avatares lo revisa `refuse_unbuilt_recipe` sobre `clip_avatar.virtual_brief`, antes de cobrar) y las uniones se revisan además sobre `segments`. Los archivos, su dueño y las partes con IA se revisan sobre `segments`.
- **Al crear (PR B):** las referencias de cada hijo se calculan una sola vez en «Crear», sobre ese mismo tramo (`references_for_parts`). `clip_avatar.fit_plan` y el armado (`clip_ai_parts.resolve`) mueven los textos y efectos a los largos reales y los recortan donde terminan los bloques ya unidos (`recipe.joined_end_s`, m-25460092), pero no mueven `clip_references`: las referencias nunca se vuelven a calcular sobre el brief ya ajustado. Con avatares (Clip mixto, ver «Clip mixto» más abajo) el tramo se calcula sobre el brief virtual con los avatares puestos; las escenas del personaje siguen rechazadas, así que sin avatares el tramo es el de `segments`.
- Una referencia aplica si se solapa con la parte más de 0,05 s (`REFERENCE_OVERLAP_MIN_S`).
- Las fotos aplican en todos los modos. Los videos y audios, solo en «Nueva» (`reference`).
- Orden: `(start_s, row, posición en la lista)`. La misma clave del mismo tipo cuenta una sola vez.
- Devuelve un `PartReferences` por parte (`entry_at`, `block_at`, `mode`, `start_s`, `end_s`, `photos`, `videos`, `audios`, `problems`). Nunca corta a un tope: si la parte se pasa, `problems` trae su `too_many_references`, **que bloquea** («Siguiente» y «Crear» apagados con su texto).

**Lo que recibe cada hijo al crear** (PR B, `clip_ai_parts.child_brief`). Solo en un brief con `references_version` 1; uno con 0 se crea igual que antes.

- `clip_image_keys` = las fotos que le aplican, en su orden; `clip_image_roles` = `product` si su `origin` es `product`, y si no `unroled_image_role` del Clip. Si no le aplica ninguna foto, va con una tupla vacía: ya no hereda las fotos del Clip.
- `clip_video_keys` y `clip_audio_keys` = los videos y audios que le aplican (solo en «Nueva»).
- `PartRef.references` guarda las referencias que tomó (procedencia); `media._key_problems` revisa también esas claves antes de leer nada.
- El hijo nunca lleva las pistas del Clip: `clip_references` vacío y `references_version` 0, porque sus pistas ya quedaron resueltas en sus propias claves.
- **Las claves del Clip van vacías en v1.** El Clip v1 manda vacíos `clip_image_keys`, `clip_image_roles`, `clip_video_keys` y `clip_audio_keys`: sus fotos y videos propios van en `segments`, que es lo que arma `produce_local`. Nada de la creación, la espera, el armado ni la aprobación lee esas claves en un Clip `local`. `unroled_image_role` no lee los roles, solo la versión del compilador y el producto.
- **`source_pins` en v1.** Un origen de Pinterest puede nombrar una foto de las pistas, y al crear va solo al hijo que tomó esa foto. Un origen que no nombra ninguna foto se sigue rechazando.
- **«Igual al original» en v1.** Su entrada puede traer `clip_video_keys`, que es la ventana del reel que cambia (por ejemplo con `people_unclear`). Esa ventana es la fuente de la parte, no una referencia: el hijo la conserva y no cuenta en `PartRef.references`. En cualquier otro modo, `clip_video_keys` en la entrada sigue siendo `references_and_old_fields`.
- **Después de «Crear».** Las pistas solo alimentan a los hijos. La receta que se revisa después (`remaining_brief`, al quitar una parte) y el Clip armado van sin pistas: `clip_references` vacío y `references_version` 0. El brief que mandó el dueño las conserva como registro.
- **Cambiar el modo de una parte** (`clip_ai_part_actions`, con `clip_ai_parts.entry_in_mode`). La parte conserva sus fotos. Sus videos y audios de referencia se mantienen solo si sigue en «Nueva». Una referencia nunca se convierte en la fuente de «Igual al original».
- Pasarse del tope rechaza la creación entera antes de escribir o cobrar nada (`too_many_references`); `child_brief` también lo rechaza si se llama sin pasar por «Crear».

**Topes por modelo** (Deivid, 2026-11-27). Cada modelo declara los suyos en `qualify_creative.reference_caps.REFERENCE_CAPS_BY_MODEL`. Hoy, Seedance 2.x (todas sus familias): 9 fotos, 3 videos y 3 audios por parte. Magi-2 tendrá 10/5/5 cuando llegue (todavía no está en la tabla). Son topes del producto, no los del proveedor (la API de Seedance 2.5 acepta 30/10/10). Sin `model`, se usa el modelo de video activo (`QUALIFY_SEEDANCE_REFERENCE_MODEL`, o su valor por defecto). Un modelo sin fila da `ValueError`: no se adivina. Cuando entre un modelo con más de 9 fotos, el PR que lo active sube también `CLIP_MAX_IMAGES` del hijo.

**Rechazos** (`RecipeProblem`, `part=None`). Los revisa `validate_brief_recipe` y, por lo tanto, `refuse_unbuilt_recipe` en cada pedido nuevo; desde `validate_recipe` hay que pasar `media=`.

| Código | Cuándo | `field` | ¿Bloquea? | Texto para el dueño |
|---|---|---|---|---|
|  `too_many_references` | Una parte con más fotos, videos o audios que el tope de su modelo | `ai_parts[n].references.<photo\|video\|audio>` | Sí | Esta parte con IA tiene más de {tope} fotos de referencia. Quita o acorta alguna para seguir. (Con videos y audios: «…más de {tope} videos/audios de referencia. Quita o acorta alguno para seguir.»)  |
|  `reference_type` | Una foto que no es JPG/PNG, un video que no es MP4/MOV o un audio que no es MP3/WAV | `clip_references[i].key` | Sí | No podemos usar ese archivo como referencia. Usa una foto JPG o PNG, un video MP4 o MOV, o un audio MP3 o WAV.  |
|  `reference_out_of_clip` | Una referencia que termina después del final del Clip (`clip_seconds`, ya sin lo que se comen las uniones y contando los avatares por crear con su largo estimado; con 0,05 s de margen) | `clip_references[i]` | Sí | Esta referencia queda fuera del video. Muévela o acórtala para seguir.  |
|  `references_and_old_fields` | Pistas en un brief sin `references_version` 1, o un brief v1 que todavía trae `clip_image_keys`, `clip_video_keys` o `clip_audio_keys` del Clip, o `ai_parts[n].clip_*_keys` (salvo `clip_video_keys` en «Igual al original», que es la ventana del reel) | `references_version`, `clip_*_keys` o `ai_parts[n].clip_*_keys` | Sí | Vuelve a abrir el editor para seguir.  |
|  `reference_not_for_video` (m-25143472) | Un archivo de stock (por su clave) o la imagen de un Pin (por `source_pins`) que es también un bloque propio (`photo`/`video`) de `segments`, esté o no en las pistas. Lo decide la clave, no el `origin`. Solo al revisar una receta antes de crear o volver a generar (`validate_brief_recipe`), nunca al leer un brief guardado; una parte en modo «Nueva» (`reference`) solo sigue sus tramos, así que no se rechaza | `clip_references[i].key` y `segments[j].key` (la misma clave puede dar los dos) | Sí | Esta imagen es solo para guiar a la IA y no puede ir dentro del video. Quítala del video o usa una foto o un video tuyo.  |
|  `malformed_key` / `foreign_key` (de siempre) | Una clave que no es ruta del negocio, o que es de otro | `clip_references[i].key` | Sí | Los textos de siempre. `media._key_problems` también las revisa antes de leer.  |
|  `ai_part_outside_clip` (de siempre) | Pistas en algo que no es un Clip normal `local` | `clip_references` | Sí | El de siempre.  |
|  `switched_off` (de siempre) | Pistas con `QUALIFY_CLIP_AI_PARTS` apagado | `clip_references` | Sí | El de siempre.  |

**Avisos que no bloquean** (`ai_parts.reference_notices(brief)` → `ReferenceNote(code, field, entry_at, scene_at)`; nunca salen de `validate_recipe`):

| Código | Cuándo | Texto |
|---|---|---|
| `reference_mode_ignored` | Un video o audio debajo de una parte que no es «Nueva»: esa parte no lo usa (`entry_at` dice cuál) | Esta parte no usa videos ni audios de referencia. |
| `reference_unused` | Una referencia que no queda debajo de ninguna parte con IA | Esta referencia no está debajo de ninguna parte con IA. |
| `reference_over_scene` | Una referencia sobre una escena del personaje (`scene_at`) | Se decide en el PR 4 (m-25129408); hasta entonces `reference_text` da `None`. |

Para que un aviso bloquee, se agrega su código al final de `RecipeRefusal` y a `REFERENCE_NOTICES_THAT_BLOCK` (hoy vacío).

**Qué llama la pantalla:**

| Función | Para qué |
|---|---|
| `ai_parts.reference_caps(model=None)` | `{"photo": 9, "video": 3, "audio": 3}` del modelo (el activo por defecto), para mostrar el tope. |
| `ai_parts.references_for_parts(brief, model=None)` | Qué toma cada parte y si se pasa del tope (`PartReferences.problems`). |
| `ai_parts.reference_notices(brief, model=None)` | Los avisos. |
| `ai_parts.reference_text(code, kind=None, model=None)` | Las palabras de cada código; `too_many_references` necesita `kind` (el final de su `field`) y dice el tope real. |
| `ai_parts.plan_references(media, segments=None, model=None)` | Lo mismo desde un `MediaInputs`, con partes, rechazos y avisos juntos. |
| `video_pipeline.validate_recipe(..., media=media, reference_model=None)` | Avisar en cada cambio, como el resto del §3. |

## 4. Qué llama la pantalla

### Hoy (PR 1)

| Función | Para qué |
|---|---|
| `qualify_creative.schemas.ai_part_key(n)` | Armar la `key` del bloque que apunta a `ai_parts[n]`. |
| `SourceSegment.ai_part_at` | Leer a qué entrada apunta un bloque. |
| `video_pipeline.validate_recipe((part,), video_by_parts=False, ai_parts=media.ai_parts, other_ai_children=n)` | Avisar en cada cambio, antes de «Crear» y gratis. `other_ai_children` = escenas del personaje + avatares (`ai_parts.ai_children_of(media)` lo cuenta desde un `MediaInputs`). |
| `video_pipeline.validate_brief_recipe(brief)` | Lo mismo desde el brief entero; es lo que revisa el servidor. |
| `ai_parts.ai_part_text(code)` / `AI_PART_TEXTS` | Las palabras de cada código de este contrato. |
| `ai_parts.guide_problems(entry, n, tenant_id)` | Revisar solo la guía «Video o audio tuyo» de una entrada al elegir el archivo (§3.1). |
| `ai_parts.own_seconds(segments)` | Cuánto dura el material propio (sin los bloques con IA), para avisar la regla de 3 s. |
| `ai_parts.clip_ai_parts_on()` | Si mostrar «Agregar → Parte con IA». |
| `recipe.clip_seconds(part)` | Cuánto dura el video armado, ya con los bloques con IA y sus uniones. |

### PR 2 (m-25129406) · crear `[CONSTRUIDO]`

Código: `qualify_api.creative.clip_ai_parts`. Sin migración; el interruptor sigue apagado.

**Crear.** La pantalla llama:

```python
ClipAiPartsService(content).create_clip_with_ai_parts(
    tenant_id=..., brand_id=..., user_id=..., brief=clip_brief, request_key=uuid,
) -> ClipWithAiParts(clip_id, part_ids)
```

- `brief` es el Clip tal como lo armó el dueño: bloques propios y bloques `ai_part` en `media.segments`, sus entradas en `media.ai_parts` (§2). Nada más: el servidor escribe el resto.
- Crea el Clip (`drafting`) y **un hijo `CLIP` por bloque con IA**, el mismo hijo de hoy de «Video por partes» (`media.part`, hecho por el productor de Seedance sin cambios). Todo en una transacción, bajo el candado del negocio. Se despacha después de confirmar: primero los hijos y al final el Clip.
- **El lugar del hijo** (`part_index`, de 1 a 6) es el orden de su bloque entre los bloques con IA de la línea de tiempo (`ai_part_slots`). Así, la parte que continúa «Sigue a la anterior» es siempre el hijo de lugar anterior, como la busca hoy el productor. `part_ids` va en ese orden.
- **Cobro:** el precio del Clip (un armado local, 0 creaciones) más **1 vista previa por hijo**, todo o nada (`charge_many`). Si no alcanzan las vistas previas para todos, no se escribe nada (`NotEnoughCreations`). Los segundos se cobran al aprobar: PR 4.
- **Una parte sin foto propia** (`clip_image_keys=None`) usa las fotos del Clip (`parts._child_brief`, el padre ahora es el Clip).
- `request_key`: el mismo «Crear» otra vez devuelve lo que ya hizo y no despacha nada.
- `create_draft` sigue rechazando un Clip con bloques con IA (`recipe_unavailable`): solo este servicio lo crea.

**Rechazos, todos antes de escribir y de pagar:**

| Qué | Excepción · código | Texto para el dueño |
|---|---|---|
| Interruptor apagado y todas las reglas del §3 | `RecipeRefused` (`problems`, con los códigos del §3) | Los del §3 |
| Una parte sin descripción y sin video de inspiración (o con el aviso `describe_it` sin descripción) | `ClipAiPartsRefused` · `ai_part_needs_description` (`block` = lugar del bloque en la pista, desde 0) | Cuéntanos qué se ve en cada parte con IA antes de crear tu video. Escríbelo en la parte que está vacía. |
| Un Clip que no es vertical 9:16 | `ClipAiPartsRefused` · `ai_part_outside_clip` | Las partes con IA solo funcionan en videos verticales. Cambia el formato a vertical para usarlas. |
| Partes con IA y escenas del personaje en el mismo video (hasta el PR 4, que junta los dos caminos) | `ClipAiPartsRefused` · `ai_parts_with_scenes` | Por ahora un video no puede tener partes con IA y escenas de tu personaje a la vez. Quita una de las dos para crearlo. |
| «Sigue a la anterior» con `QUALIFY_PARTS_EXTEND` apagado | `PartsExtendUnavailable` | El de siempre |
| Una toma del reel dividida que no se puede comprobar | `PartsSourceInvalid` | El de siempre |
| El tope de dólares del negocio | `PartsOverBudget` | El de siempre |
| El tope de 10 armados al día | `LocalDailyCapReached` | El de siempre |
| Sin creaciones o vistas previas | `NotEnoughCreations` | El de siempre |

El tope de dólares se compara antes de escribir nada con una estimación. La de una parte «Sigue a la anterior» cuenta además el video que continúa (que aún no existe: se calcula desde el plan) y el mínimo que BytePlus cobra cuando recibe video (m-25420006).

**Espera y armado.**

- Mientras un hijo se hace, el Clip **espera** en `drafting` (`ClipBlocksWait`, con latido cada pasada, sin leer, escribir ni pagar nada propio). Cuando termina un hijo, el Clip se despierta (`mark_parent_dirty`); además se reintenta solo cada 30 s.
- Con todos los hijos hechos, el Clip recibe **un brief nuevo** (el que mandó el dueño queda guardado, `derived_from_brief_id`): cada bloque con IA pasa a ser un tramo de video del hijo, a ×1, con el intervalo que guarda la unión de «Video por partes» (`part_span`: el recorte, la ventana de «Igual al original», lo que repite «Sigue a la anterior»), nunca más largo que sus `seconds`, con su unión. Los textos y efectos se mueven al largo real. Se arma **una sola vez** con `produce_local` y `block_join` de siempre.
- **El armado automático no cuenta en los 10 armados del día** (§13.5): no escribe fila de cobro. Solo cuenta el «Crear».
- El video sale `ai_generated=True`. `params.local.ai_parts` guarda, por cada parte que se ve: borrador, revisión y asset del hijo, proveedor, modelo y versión del prompt, modo y `mode_reason`, reel y cortes, segundos pedidos, hechos y vistos, tarea y costo. `ai_sources` la marca con `ai_part: true`.
- **Cambiado por el PR 3 (m-25129407):** un hijo que falla ya no hace fallar el Clip de inmediato; el Clip espera la elección del dueño 72 h (ver «PR 3» más abajo). Lo que sigue describe lo que construyó el PR 2. **Un hijo que falla hace fallar el Clip de inmediato** (decidido el 2026-11-26), con `ai_part_failed` («Tu video no se pudo armar porque una de sus partes con IA falló. No se descontó nada de tu plan. Vuelve a crear el video cuando quieras.»). En la misma escritura vuelven **las vistas previas de todas sus partes** (hechas, fallidas o sin empezar) y, con la devolución de siempre, las creaciones del Clip: el dueño no recibió ningún video. Devolver dos veces no devuelve nada más. La espera de 72 h del §11 vuelve con el PR 3 (m-25129407), junto con «Intentar de nuevo», «Hacerla nueva» y «Quitar». La falla se lee **antes** que la espera: una «Sigue a la anterior» que espera a una parte fallida nunca deja el Clip esperando para siempre.
- `produce_local` nunca recibe un bloque con IA sin resolver: si llega uno, falla cerrado. Por eso los dos `validate_recipe` que nombraba el review-agent (`clip_avatar.place_block` y `produce_local`) no cambian: después de resolver, el brief ya no tiene bloques con IA ni `ai_parts`.
- `media._key_problems` ya recorre los archivos de `media.ai_parts` y salta las claves `ai_part:<n>`.

**Aprobar: ya funciona.** Un Clip con partes con IA y avatares se aprueba y se cobra todo o nada en `ContentService.approve` (#871, `test_clip_mixed_db.py`); no se regala ningún segundo de video. `refuse_ai_parts_approval` (`ClipAiPartsRefused` · `ai_parts_approve_unavailable`) era la guarda del PR 3: ya no se llama desde producción y queda solo como función con su prueba.

**Texto de cada hijo.** Un hijo de un Clip se hace antes de que el Clip tenga texto: lleva uno vacío, sin llamar a Claude y a costo 0 (`clip_ai_part_without_text`). El Clip lleva el texto.

**«Sigue a la anterior» después de un video propio** (decisión de Deivid, 2026-11-26: «Construirlo ya en el PR2»). Construido detrás de un interruptor nuevo, `QUALIFY_CLIP_EXTEND_OWN_VIDEO`, **apagado** en `.env.example` y `deploy/.env.prod.example`:

- Apagado, nada cambia: `extend_after_own_media` como en el PR 1.
- Encendido, una parte «Sigue a la anterior» justo después de un **video** propio vale si ese video va a ×1 y dura al menos 2 s; si no, `extend_own_video_speed` («Ese video va rápido o lento. Déjalo a velocidad normal para continuarlo.») o `extend_own_video_short` («El tramo que usas del video que subiste dura menos de 2 segundos. Alarga el tramo o elige «Nueva».»). Una parte que **falló** por `extend_own_video_short` o `extend_own_video_past_end` no lee estos textos sino uno sin acción (`qualify_creative.enums.OWN_VIDEO_FAILED_TEXTS`, m-25188613): «El tramo que usas del video que subiste dura menos de 2 segundos y no se puede continuar.» / «El video que subiste termina antes del final del tramo que marcaste y no se puede continuar.» Después de una **foto**, sigue `extend_after_own_media`, con el texto «"Sigue a la anterior" no puede continuar una foto. Pon una parte con IA o un video tuyo justo antes, o elige «Nueva».» (`ai_part_text` lo elige con el interruptor encendido).
- El hijo guarda ese tramo en `media.part.extend_own`. El productor corta **los últimos segundos** de ese video (hasta 10 s, segundos enteros, derecho y sin audio, con `cut_window`), los guarda en la carpeta del hijo y Seedance los continúa (`extend`). La procedencia queda en `extend-source.json` y en `params.part.extend` con `source_kind="own_video"`.
- **No se enciende** hasta la medición pagada que Deivid apruebe: BytePlus puede rechazar una cara real que no salió de sus propios videos. Medida el 2026-11-30 como [EXTPROPIO-001](modelos-generativos/pruebas.md#extpropio-001): un solo caso (`producto`, sin personas), aceptado por US$0,55; faltan los juicios de Deivid y Herwin, y los casos con una persona y del local no se corrieron. Banco: `just eval-extender-propio` (`packages/api/evals/extender_video_propio/`). Tres videos del negocio (con una persona, solo el producto, solo el local), una tarea `extend` de 5 s a 480p (borrador de Seedance 2.5) cada uno. Cotización con la guarda de precios y la tabla `v10`: US$0,92 por tarea con 10 s de entrada, **US$2,77 en total** (reserva con 10 % de margen: US$3,04; tope propuesto: US$3,10).

### PR 3 (m-25129407) · después de crear `[CONSTRUIDO]`

Código: `qualify_api.creative.clip_ai_part_actions` (`ClipAiPartActions`, sobre `ClipAiPartsService`) y la espera en `clip_ai_parts.ai_parts_gate`. Interruptor: el mismo `QUALIFY_CLIP_AI_PARTS`, apagado. Sin migración.

**La espera del §11 vuelve.** Si una parte con IA falla mientras el Clip espera su primer armado, el Clip **sigue esperando** la elección del dueño (`AiPartsWait("part_failed")`, con `wait_until`). El plazo es de **72 h desde la última falla** que vio el servidor (`CLIP_AI_PART_OWNER_WAIT`; la hora es la más reciente entre la última escritura de la fila de la parte, la devolución de su vista previa en esa revisión y el fin de su trabajo en la cola, porque una falla no siempre escribe la fila). Si se vence, el Clip falla con `ai_part_expired` («Tu video no se armó porque una de sus partes con IA no salió y pasaron 3 días sin una elección. No se descontó nada de tu plan. Créalo de nuevo cuando quieras.») y vuelven las vistas previas de todas sus partes, en su revisión actual, como en el PR 2. Una parte que nunca se creó, o hecha sin su video, sigue haciendo fallar el Clip de inmediato (`ai_part_failed`): no hay nada que el dueño pueda elegir. Por ahora no sale correo de falla (el de los avatares, m-25120319, no se extendió a las partes).

| Acción | Cuándo | Qué hace | Cobro | Tope de 10 armados |
|---|---|---|---|---|
| `retry_part` «Intentar de nuevo» | Clip esperando, parte fallida | La misma parte otra vez | 1 vista previa | No cuenta: el «Crear» ya contó ese armado |
| `retry_part(changes=…)` «Cambiar» | Igual | Primero su descripción o fotos | 1 vista previa | No cuenta |
| `make_part_new` «Hacerla nueva» | Igual, solo «Igual al original» donde la regla de partes lo ofrece | Pasa a «Nueva» | 1 vista previa | No cuenta |
| `change_part_mode` | Clip esperando (parte fallida) o Clip armado (parte hecha) | Otro modo; ver reglas abajo | 1 vista previa | Cuenta solo con el Clip armado |
| `remove_part` «Quitar» | Clip esperando, parte fallida | Se marca quitada (`part_removed_at`), el Clip se arma sin su bloque | 0 | No cuenta |
| `redo_part` «Rehacer esta parte» | Clip armado, parte hecha (o una versión rehecha que quedó fallida) y en el video | Otra versión de la parte (descripción o fotos; nunca el modo) y otra versión del Clip que la espera | 1 vista previa | Cuenta 1 |
| `trim_part` «Recortar parte» (m-25205615) | Clip armado (`generated` o `rejected`; aprobado: `clip_busy`), parte hecha y en el video | El tramo que el video toca de esa parte: inicio y fin en pasos de ½ s, dentro de lo que se creó (`made_seconds`), de 1 s como mínimo (una parte `extend` sin largo medido no se recorta: `trim_unknown_length`, «Si la rehaces con «Rehacer esta parte» (usa 1 vista previa), luego podrás recortarla»); deslizar mantiene el largo, acortar lo cambia (textos y efectos se mueven; el video sigue en 60 s o menos). El intervalo queda en `params.part` del archivo y el Clip se arma de nuevo con sus partes reusadas | 0 | Cuenta 1 |
| `trim_parts` (m-25388633) | Igual que `trim_part`, con varias partes | Valida todas antes de escribir y hace **una** versión del Clip (todo o nada). Una parte repetida: `trim_repeated_part`. Los intervalos sin cambios se ignoran; si ninguno cambia no se arma nada. `trim_part` es el caso de una sola | 0 | Cuenta 1 en total |
| `rearrange` | Clip armado | Orden, recortes, uniones, quitar un bloque, textos y efectos | 0 | Cuenta 1 |
| `parts_view` | Siempre | Lo que la pantalla muestra de cada parte y qué botones ofrece | Gratis | — |

**Todo se revisa antes de escribir o pagar** (criterio 1): el interruptor, las reglas de la parte (las de «Video por partes», `part_actions._refusal`: una «Nueva» rechazada por sus fotos no se vuelve a pedir con las mismas), el interruptor de «Sigue a la anterior», que las fotos nuevas sean del negocio, el tope de dólares, el tope de 10 armados y el mes (`NotEnoughCreations`). El cobro es la primera escritura y es todo o nada (`charge_many`: la parte y, con el Clip armado, la fila de armado local del Clip). Todo pasa en una transacción con el candado del negocio, después de la valla del Clip (sus eventos del calendario y su fila: una publicación en curso, programada o un Clip purgado rechazan) y de la fila de la parte; si algo cambió entretanto, se rechaza con `clip_moved` sin escribir nada. Se despacha después del commit, primero la parte y luego el Clip. Un doble toque hace un solo intento.

**Guardar «Editar video» con `rearrange`** (m-25389196). Vale también para un Clip sin partes con IA: la receta actual y la nueva tienen que ser `local` (`is_local_recipe`), así nada acaba en una generación pagada. El interruptor `QUALIFY_CLIP_AI_PARTS` se exige si el Clip tiene partes con IA, contando las quitadas. La pantalla envía siempre `expected_revision`, la versión que el dueño editó: si hay otra (otra pestaña, un reintento tardío, un doble toque) no se escribe nada (`clip_moved`; mientras se arma, `clip_busy`). La comparación y la escritura usan la misma lectura, dentro de la valla del Clip (eventos del calendario y su fila). Antes de guardar: el recorte cambiado de una parte con IA sigue las reglas de «Recortar parte» (`trim_*`; un tramo que no cambia no se revisa; una parte repartida en dos tramos distintos no se recorta, `trim_part_split`). A diferencia de `trim_parts`, no escribe `params.part`: el corte vive en la receta, y rehacer la parte, agregar otra y el 1080p lo conservan; el avatar va a ×1 (`avatar_block_speed`) y los efectos no pueden cruzarlo (`avatar_block_effect`; se rechaza solo el que lo toca tanto contando los largos como en el video ya unido, así nada que antes se armaba deja de armarse; el avatar solo se mueve o se quita, sin volver a generarse ni cobrarse dos veces: recortarlo, alargarlo o usarlo más veces que la receta actual se rechaza (`avatar_trim`), porque aprobar cobra una sola vez los segundos que toca su tramo; una receta que ya lo traía recortado conserva ese corte); el archivo de una parte quitada solo vale si la receta actual ya lo toca; y cada archivo de la receta nueva se comprueba fuera de toda transacción, en paralelo y con un límite corto: si falta, `files_missing` con los bloques (`ClipFilesMissing.blocks`); si no se pudo preguntar, `files_unchecked` (temporal). Un Clip con escenas de personaje (`character_scenes`) o sin receta `local` (`not_local`) se rechaza («Este tipo de video no se puede editar.»). Las piezas aprobadas siguen fuera (`clip_busy`).

**La pantalla «Editar video»** (m-25389196). Vive sobre el detalle, en `/drafts/<id>?editar=video`, con su propio estado (`ClipMadeEditorState`): no toca el borrador de «Crear» ni «Recortar partes». Lee el Clip una vez (`read_made_clip`), lo cambia en memoria (`clip_made_editor_vm`) y lo guarda entero con una sola llamada a `rearrange`, siempre con la versión leída. Usa la línea de tiempo, la vista previa y los paneles de «Arma tu video». Se puede mover, quitar, recortar y cambiar uniones; un avatar solo se mueve o se quita; velocidad y giro no se cambian; los textos y efectos siguen al bloque donde empiezan y también se cambian, se agregan y se quitan, con los paneles de «Crear» y sin las sugerencias con IA (nada pagado sale de aquí); un efecto nunca va sobre un avatar. «Deshacer» devuelve solo el último «Quitar», con los textos y efectos que se fueron con él. Los cambios que quedan hoy se leen al abrir con la misma cuenta que usa el servidor al guardar (`check_local_daily_cap`). Si un guardado falla, los cambios se quedan y se relee la versión: solo se adopta si la receta guardada es la misma; con otra receta el siguiente intento se rechaza con `clip_moved` y se ofrece «Abrir la versión nueva». Si el rechazo llega con otra pieza abierta, se avisa y los cambios vuelven al abrir esa otra vez. Un guardado de más de 3 minutos (`SAVE_HOLD_S`, un reinicio del servidor) se da por perdido y no retiene la pantalla. Los textos encimados se calculan de nuevo en cada cambio, así que siguen señalados hasta que se separan. Una parte con IA quitada no se ofrece en «Rehacer» ni «Recortar partes» (`unplayed_parts`, la misma regla del cobro). El botón del detalle sale con `QUALIFY_CLIP_EDITOR` encendido (la constante `BUTTON_ON` lo apaga para todos sin tocar el entorno); donde se puede usar, sustituye a «Recortar partes» en «Por aprobar». Va bajo el video, con su sitio reservado mientras se lee, y espera apagado mientras «Editar texto» está abierto: abrir el editor, también por la dirección, borraría lo escrito. Con cambios sin guardar, un enlace de la app pregunta antes (`assets/leave-links.js`).

**Mover textos y logo en «Editar video»** (m-25454613, m-25454614). Los textos y el logo se arrastran en la vista previa, o se mueven con las flechas, igual que en «Crear»: un texto movido guarda `position` en su capa y el logo guarda `clip_logo` (centro y ancho). El logo se agrega, se cambia, se achica y se quita desde la misma pantalla y viaja en `rearrange` como `LogoEdit`, solo si cambió: abrir y guardar sin tocarlo deja la receta igual. No llama a la IA ni cobra. Quitarlo borra también `brand_logo_key`: un brief con archivo y sin `clip_logo` se lee como un Clip de antes, y sus partes con IA rehechas volverían a salir con el logo que el dueño quitó (`parent_logo_key`). En un Clip de antes, cuyo logo va pintado en sus partes con IA, quitarlo no cambia nada; si el dueño agrega otro encima, la pantalla avisa de que se verá dos veces y lo deja guardar.

**Lo que se cobra al quitar una parte guardando** (m-25389196). Guardar no la marca como quitada. Una parte con IA cuyo video no suena en el Clip en ninguna de sus versiones (480p, 1080p guardado, versiones no activas), ni en la receta ni en el video mostrado, no se cobra ni recibe 1080p: una sola lista (`ContentService._clip_ai_children`) la leen aprobar, la cifra previa, los finales, su armado y «Intentar de nuevo». Ante la duda (parte sin archivo, algún video visible sin tramos registrados, bloques sin armar) se queda y aprobar rechaza como antes. La vista previa usada no se devuelve; lo cobrado antes ni se devuelve ni se repite. Usar una versión anterior la trae de vuelta. La regla es una sola consulta (`pieces.unplayed_parts_sql`). Basta que la receta o el video nombren la carpeta de la parte para que cuente. La copia de un Clip aprobado no la copia como parte ni le pide 1080p. Esa parte tampoco cuenta en el aviso de Inicio y su lista ni frena «descartar» si no tiene un final en camino, no se vuelve a pedir su final en la noche (uno ya enviado se termina y se guarda) ni frena los reintentos de las demás; si su final falla o vence, sus segundos vuelven como los de cualquiera. Las escenas del personaje no cambian. Un avatar ya hecho que un video del Clip tocó y la receta ya no, deja de apartar segundos (`pending_block_seconds`); uno en proceso, o hecho y sin colocar, los sigue apartando.

**Reusar los hijos** (criterio 2). Después de armado, el brief del Clip toca cada parte como un tramo del archivo de su hijo. `rearrange` cambia solo ese brief: ningún hijo se vuelve a pedir, ni se cobra, ni cambia de revisión. Al armar de nuevo, `refresh_gate` revisa que cada tramo de una parte sea de su **versión activa**: si el dueño rehízo la parte, el tramo viejo se cambia por el archivo nuevo, y el Clip espera mientras la parte se hace. El corte (m-25390354) se mantiene respecto a donde empieza el intervalo propio de cada archivo sin el recorte del dueño (0 en «Nueva», la ventana del reel en «Igual al original», lo que repite una «extend»), con el mismo largo, velocidad y unión, dentro de todo lo creado (`made_seconds`, no solo los segundos planeados): si no cabe al final se corre hacia atrás, y si el archivo nuevo es más corto que el tramo se usa entero (ese largo queda hasta que el dueño lo vuelva a recortar). Si la versión nueva no sale, la parte conserva la anterior (la regla de siempre de la generación) y el Clip sale como antes, nunca sin su parte.

**El texto de la publicación se conserva** (m-25388633). `trim_part` / `trim_parts`, `rearrange`, colocar un bloque de avatar (`place_block`), `add_part`, `redo_part` y otro modo con el Clip armado dejan en el brief nuevo una marca del servidor (`media.owner_rebuild`: la revisión que la conserva). Al armar **esa** revisión se copian los textos de la versión que se veía, con las ediciones del dueño encima y su procedencia (`inherited_from`, modelo y revisión), primero el elegido (si no, el primero que pasó): sin llamada a Claude, sin fila de uso, costo 0. «Pedir otra versión» y el primer «Crear» escriben texto nuevo; sin texto que copiar, se escribe como siempre. `new_draft_inputs` borra cualquier marca que llegue en un brief. Los textos copiados (`inherited_from`) no cuentan entre los 8 recientes que Claude evita repetir.

**Si la versión nueva no sale** tras `trim_part(s)`, `rearrange` o `place_block`, en la misma transacción que conserva la versión anterior se vuelve a lo que había justo antes del cambio: el brief que tenía el Clip (no el de la versión visible, que puede ser anterior a una parte ya pagada) y el intervalo de `params.part` de cada parte recortada. Pedir lo mismo vuelve a armar. Solo en el Clip raíz (una parte nunca lleva la marca ni deshace nada) y, si el brief no se puede leer, el fallo se cierra sin deshacer. Nunca se pisa un cambio más nuevo (se compara la revisión). Los reembolsos no cambian.

**El tope** (criterio 3). Cuentan el «Crear», «Rehacer esta parte», otro modo con el Clip armado, `trim_part(s)` y `rearrange` (una fila `local_video` del Clip por revisión). No cuentan los armados automáticos: cuando termina un hijo, ni el que espera una parte rehecha.

**Reglas de otro modo** (`mode_change_problem`): el mismo modo no (`mode_unchanged`); «Igual al original» solo para una parte que el plan hizo así desde el reel (`original_mode == "edit"`, `edit_needs_reel_window`); «Sigue a la anterior» solo si el bloque justo antes en la línea de tiempo es la parte con IA anterior (`extend_needs_block_before`; un video o foto propios en medio no se continúan) y salida de la misma toma (`extend_not_same_moment`, la regla del contrato), con los cortes del reel comprobados como en el «Crear» y su interruptor; «Nueva» siempre.

**Cómo se mueven los textos y efectos** (m-25460992, `clip_avatar.retime_on_joined`). Sus tiempos son segundos del video **ya unido**, donde cada transición superpone dos bloques; la misma regla sirve para «Crear» y el armado (avatares y partes con IA), «Rehacer», «Recortar parte» y la revisión de «Quitar».

- El **inicio** pertenece al último bloque planeado que lo contiene y el **final** al primero (a partir del bloque del inicio): en una unión, el inicio es del bloque que entra y el final del que sale.
- **Dentro de un bloque que queda**, lo que está sobre sus uniones planeadas guarda su distancia a ese borde del bloque y lo del medio se corre en proporción. La unión con el bloque siguiente cuenta solo si ese bloque queda, y el bloque que pasa a ser el primero (se quitó todo lo de antes) ya no tiene unión de entrada. Así, entre dos bloques que quedan, dos tiempos del mismo instante (el final de un texto y el inicio del siguiente) van al mismo lugar aunque el bloque cambie de largo.
- **Unión nueva** (dos bloques quedan juntos porque se quitó todo lo que había entre ellos): un inicio o un final sobre lo quitado va adonde termina el bloque de antes; un inicio del bloque de después que caería antes de ese punto va a ese punto, o sea que empieza cuando termina la transición, también humo, brasas y vapor. Si no queda ningún bloque antes, el inicio sobre lo quitado va a 0 y el bloque que pasa a ser el primero conserva sus desplazamientos. Sin ningún bloque que quede entre el inicio y el final, desaparece.
- **Orden:** si un texto o efecto terminaba antes de que empezara otro (o justo ahí), sigue igual después. Un humo, brasas o vapor que no pisaba un avatar en el video unido no lo pisa después.
- En una unión con transición, un tiempo a menos de 1 ms fuera de un bloque cuenta como suyo (los tiempos se guardan al milisegundo). Al agregar una parte vale además en un corte, si hay una transición antes.
- Se recorta donde terminan los bloques unidos. Sin transiciones el resultado es el de sumar los bloques punta a punta. El límite de 60 s sigue midiendo los bloques punta a punta.
- El armado mueve en dos pasos, primero los avatares y después las partes con IA; la revisión de «Quitar» hace los mismos dos pasos en el mismo orden.
- **Agregar una parte** a un Clip armado (`clip_ai_part_actions.with_block_added`) mide sobre el video ya unido: lo que empieza donde empezaba el bloque que queda después (o más tarde) se corre lo que creció el video (los segundos del bloque nuevo menos su transición de entrada), y lo que termina después de donde acababa el bloque de antes termina más tarde. Con una transición antes del lugar, también si ahí hay un corte, los dos bordes se comparan con esa tolerancia de menos de 1 ms. Tres bloques de 5 s con «Fundido» de 0,5 s, al agregar 5 s antes del tercero: su texto [9-14] pasa a [14-19]. Si la parte agregada no llega (falla, vence o se quita), su unión no es nueva: el bloque agregado no se adueña de un tiempo que otro bloque contiene ni hace esperar a que termine la transición (`LineBlock.added`), y los tiempos vuelven a sus segundos.

**«Quitar».** No se quita lo último que queda (`last_block`), y la receta que queda se revisa como en el «Crear», **como se va a armar** (m-25460987): lo quitado (partes con IA y avatares) deja de durar y los textos y efectos que van después se corren con su escena, con la misma regla del armado (`clip_ai_parts.remaining_brief`). Lo que cae entero sobre lo quitado desaparece, también con transiciones (ver «Cómo se mueven los textos y efectos»). «Quitar» también se rechaza, sin escribir nada, si un humo, brasas o vapor ya corrido quedara sobre un avatar por hacer, con el texto de siempre de «no se puede quitar esta parte». Esos efectos pueden entrar hasta 1 ms en el tramo del avatar (los tiempos se guardan al milisegundo y una parte a ×3 no termina en uno exacto); la misma tolerancia vale al crear, al reintentar y al armar. «Intentar de nuevo» de un avatar revisa la misma receta. Solo cambia la revisión: la receta guardada sigue en los tiempos planeados y el armado la mueve una sola vez. Una «Sigue a la anterior» justo después que continúa la parte quitada pasa a «Nueva», sin cobro (m-25389771): si solo esperaba, sus datos congelados también cambian y se despierta para crearse. Si ya se le pidió al proveedor (petición guardada, tarea suya o trabajo tomado), «Quitar» no se ofrece y se rechaza (el texto de siempre de «Video por partes»). Una que continúa un video propio no depende de la quitada: ni la bloquea ni cambia.

**Rechazos** (`ClipAiPartsRefused`, con `code` y `owner_message`):

| Código | Texto para el dueño |
|---|---|
| `switched_off` | Las partes con IA no están disponibles por ahora. Tu video queda como está. |
| `clip_not_waiting` | Ya no hace falta elegir nada para esta parte. Abre tu video de nuevo para ver cómo va. |
| `clip_busy` / `clip_not_made` | Tu video se está armando. Cuando termine, podrás cambiarlo. |
| `clip_failed` | Este video no se pudo armar. Créalo de nuevo cuando quieras. |
| `clip_moved` | Tu video cambió mientras tanto. Vuelve a abrirlo y elige otra vez. |
| `part_not_failed` | Esta parte ya salió bien. No hace falta intentarla de nuevo. |
| `part_not_ready` | Esta parte todavía se está creando. Cuando termine, podrás rehacerla. |
| `part_being_made` | Esta parte se está creando. Cuando termine, podrás quitarla. |
| `part_not_in_video` | Esta parte ya no está en tu video. |
| `last_block` | Si quitas esta parte, tu video se queda sin nada que mostrar. Intenta de nuevo o cámbiala. |
| `mode_unchanged` | Esta parte ya está así. Elige otra opción. |
| `edit_needs_reel_window` | «Igual al original» solo funciona en partes que salen de un momento del video de inspiración. Elige «Nueva». |
| `extend_needs_block_before` | «Sigue a la anterior» necesita una parte con IA justo antes. Elige «Nueva». |
| `extend_not_same_moment` | «Sigue a la anterior» solo funciona si esta parte y la anterior salen del mismo momento del video de inspiración. Elige «Nueva». |
| `ai_part_file_not_owned` | No pudimos usar una de esas fotos. Elige otra de tus fotos o súbela de nuevo. |
| `ai_part_added` | Por ahora no puedes agregar partes con IA a un video ya armado. Crea un video nuevo para usarlas. |
| `stretch_not_of_clip` | Uno de los bloques de tu video ya no está disponible. Vuelve a abrir tu video e inténtalo de nuevo. |
| `part_action_refused` | El texto de «Video por partes» (`part_actions`) |

**«Sigue a la anterior» después de rehacer la parte anterior** (Deivid, 2026-11-27): la parte no se rehace sola. `parts_view` la marca con `follows_old_version: true`, el aviso `follows_old_version` y el texto «Esta parte sigue a una versión anterior. Rehazla para que continúe la nueva.». El dueño elige qué hacer. La marca se calcula cada vez con la regla de «Video por partes» (`part_extend.extend_is_stale`: el archivo que continuó ya no es el de la parte anterior), así que desaparece cuando el dueño la rehace o le cambia el modo.

El texto de una parte fallida sin palabras propias (`PART_FAILED_TEXT`, en `parts_view`): «Esta parte no salió. Puedes intentarla de nuevo, cambiarla o quitarla. Tu video te espera 3 días.»

Además, con sus textos de siempre: `PartChangeRefused` (programado, publicándose, purgado, la parte que sigue se está haciendo), `PartsExtendUnavailable`, `PartsSourceInvalid`, `PartsOverBudget`, `LocalDailyCapReached`, `NotEnoughCreations` y `RecipeRefused`.

**Agregar una parte con IA nueva a un Clip ya armado** (m-25142982, `ClipAiPartActions.add_part`): solo en «Por aprobar» (generado o rechazado), nunca aprobado ni mientras algo del video se crea. Crea UN hijo en el lugar siguiente a todos los del Clip (`part_index`, 1-6, contando quitados y escenas) y una versión nueva del Clip con su bloque en la posición que pidió el dueño; las demás partes se reusan. 1 vista previa, todo o nada con la fila del Clip, antes de escribir; cuenta en el tope local del día; idempotente con `request_key`. Topes: 6 hijos con IA, 8 bloques, 60 s. «Sigue a la anterior» solo justo después de la parte que continúa (las reglas de «Rehacer»). Si la parte nueva falla, el Clip espera la elección del dueño (72 h) y, al vencer, se arma sin ella: nunca falla por ella. `rearrange` sigue rechazando un bloque con IA nuevo (`ai_part_added`). En un Clip pedido sobre las pistas de referencias (`references_version` 1), la parte nueva toma lo que las pistas del brief pedido tienen bajo su bloque (`part_references`), con `PartRef.references` y sus pines; el hijo queda en versión 0, sin pistas. Los tiempos de las pistas se leen sobre la línea de tiempo actual del video armado (que puede haberse corrido respecto de la de «Crear»), una aproximación aceptada. Una parte nueva con archivos propios en ese Clip se rechaza (`references_and_old_fields`), como en «Crear». «Hacerla nueva» y «Cambiar a…» conservan lo que la parte tomó (`entry_in_mode`), sin volver a leer las pistas.

**La pantalla de «Agregar parte con IA»** (m-25142982) vive en el detalle del Clip «Por aprobar», junto a «Rehacer esta parte» y «Recortar partes», también en un Clip sin partes con IA, detrás de `QUALIFY_CLIP_AI_PARTS` (apagada no lee nada). `ClipAiPartActions.add_part_offer(tenant_id, clip_id)` es la única regla (`can_add_part` la usa): `None` si no se ofrece; `reason` con el texto con el que `add_part` rechazaría (primero el lugar, después los 8 bloques) y `on_tracks`. También trae `clip_revision`, la versión del Clip con la que se calculó, y es `None` si sus archivos se purgaron. Es gratis y no escribe; la pantalla la llama con lecturas que no bloquean filas. La pantalla envía esa versión como `expected_revision` a `add_part`: si el Clip cambió (otra pestaña), se rechaza con `clip_moved` sin cobrar; vuelve a leer la oferta, cambia juntas la lista de lugares y la versión, «¿Dónde va?» queda sin elegir y el panel dice «Tu video cambió mientras tanto. Elige de nuevo dónde va esta parte.» (si la relectura no permite elegir de nuevo, queda el texto del servidor). El tope de 60 s lo dice la pantalla, con un texto si el dueño ve «Recortar partes» y otro si no (el editor de «Crear publicación» conserva el suyo); el mes y el tope del día siguen siendo rechazos de `add_part`. El panel pide descripción y fotos (sin campo de fotos sobre las pistas de referencias), 1 a 10 s (5, o lo que quepa) y el lugar (`position` cuenta todos los bloques; «Al final» por defecto; se nombra «Después de la foto n», «del video n» o «de la parte con IA n», la foto y el video por su lugar entre todos los bloques, la parte con IA como en «Rehacer» y «Recortar», y un avatar del propio Clip «Después del avatar n», contado entre los avatares como en la línea de tiempo del editor; con menos de 4 s avisa que se crea de 4 s y usa 4 s del mes); la parte sale siempre «Nueva» y con corte simple. Una `request_key` por panel abierto; un rechazo deja el panel con lo escrito.

**La pantalla mientras el Clip espera (m-25026640, ED-08b, entrega 1)** `[CONSTRUIDO]`: el detalle de la pieza (`Qualify/clip_parts_wait_*`) lista cada parte con lo que dice `parts_view` y ofrece solo los botones de `actions`.

**Rehacer una parte de un Clip armado (m-25026640, entrega 2)** `[CONSTRUIDO]`: en «Por aprobar», sobre «Recortar partes» (`Qualify/clip_made_edit_*`), cada parte que `parts_view` ofrece tiene «Rehacer esta parte». «Descripción y fotos» (`redo_part`) y «¿Cómo la hacemos?» (`change_part_mode`) son dos paneles con un botón cada uno: un toque, una acción, un cobro. Los dos paneles «Cambiar» suben fotos nuevas. **Aprobar un Clip con partes con IA (m-25026640, entrega 3)** `[CONSTRUIDO]`: con el bloque del Clip en `finish = clip_final`, la pantalla de la publicación, la Galería, Variaciones y «Revisa el video» leen `ContentService.clip_final_view` (`creative_provider.clip_final_video`) y en la publicación y en «Revisa el video» dicen los textos del servidor (en la Galería y Variaciones, el aviso emergente es el rótulo con «Ver publicación»); si todo lo que falta quedó para la madrugada, dicen lo mismo que cualquier otro video («Video final mañana»). En «Revisa el video» y en «Tu semana», «No salió a las…» y «Vencido» se dicen primero. Con el final listo siguen el mismo camino que cualquier video. Si falla una parte, debajo se nombra («No salió: parte con IA 2.», numerada como en «Recortar partes»; una escena del personaje no se nombra). La tarjeta de aprobar, en un Clip con partes con IA, dice que el video en alta calidad «puede estar en unos minutos o mañana temprano» y que se mira y se confirma antes de salir; con una parte recortada, que se cuentan sus segundos completos. Un Clip vencido y ya devuelto ofrece «Crear otra publicación» (desde cero, sin copiar). La pantalla mira `CLIP_FINAL_POLL_WINDOW_SECONDS` (una ventana por cada una de las 6 partes y otra para el armado). El final a 1080p de verdad no se ha probado (gasta IA).

### PR 4 (m-25129408) · aprobar y finales

- **Mientras se hacen los finales al aprobar, el Clip queda bloqueado para edición** (decidido en el diseño firmado, m-25026602). La pantalla no deja cambiar bloques, textos, efectos ni uniones hasta que estén los finales (o hasta que uno falle y el dueño elija qué hacer). Lo construye el PR 4; este contrato no trae todavía el estado ni el código de rechazo.

### PR 5 (m-25129409) · del plan a los bloques `[CONSTRUIDO]`

Código: `qualify_api.creative.plan_blocks`. Funciones puras: no escriben, no pagan y no llaman a ningún proveedor.

| Función | Para qué |
|---|---|
| `blocks_from_analysis(analysis, products=…, extend_on=…)` | «Hacer uno parecido»: `plan_from_analysis` y luego `blocks_from_plan`. |
| `blocks_from_proposal(proposal, after=…, other_ai_children=…)` | «Pedir una idea»: lo que devolvió `propose_parts` (ya cobrado y trazado allí), con su `PartsProvenance`. |
| `blocks_from_plan(plan, analysis, after=…, other_ai_children=…)` | Cualquier plan de partes → `ClipBlocks` (`segments`, `ai_parts`, `text_layers`, `effects`, `provenance`). |
| `ClipBlocks.of_media(media)` | La pista que el Clip ya tiene, para pasarla en `after`. |
| `ClipBlocks.media_fields()` | Los campos del `MediaInputs` del Clip `local`, con `parts_provenance` (modelo, versión del prompt y `proposal_id` de la idea; m-25026636): el Clip la guarda, una parte hija o un Clip que no es `local` la rechazan. |
| `ClipBlocks.problems(other_ai_children=…, tenant_id=…)` | Lo que dice el contrato del §3 (`validate_recipe`); con el interruptor apagado, solo `switched_off`. |
| `ClipBlocks.seconds` | Cuánto dura el video armado (`clip_seconds`). |

- Cada parte `local` pasa a ser sus propios bloques, en orden; su unión con lo anterior queda en el `transition_in` de su primer bloque. Cada parte de otro modo pasa a ser **un** bloque `ai_part` (`key = ai_part_key(n)`, ×1, de 0 a sus `seconds`, con la unión de la parte) y la entrada `n` de `ai_parts`: la misma parte, sin receta propia.
- **Textos y efectos** pasan a las pistas del Clip en segundos del video final, con la colocación de `merged_recipe`: «toda la parte» se vuelve su tramo explícito, y el mismo efecto (o el mismo texto) que sigue de una parte a la siguiente queda como uno solo. La ventana de una parte en el Clip va desde el inicio de su primer bloque hasta el inicio de la parte siguiente (la última, hasta el final del Clip). Así, lo que dura una unión es de la parte que entra, y dos textos nunca se pisan en ella.
- Antes de nada se revisa el plan contra su reel, como en el flujo de partes (`check_edited_plan`): el mismo reel, cortes que existen, «Igual al original» solo donde el reel se puede editar y «Sigue a la anterior» justo después de la parte que sigue. Si falla, sale `PartsPlanRefused` o `ExtendTooShort` con sus códigos de siempre.
- **«Pedir una idea» con la pista ya armada agrega las partes al final, sin borrar nada** (diseño firmado, m-25026602): los bloques que ya existen conservan su `ai_part:<n>` y las entradas nuevas se suman al final de `ai_parts`. Lo que no cabe se rechaza con `PlanBlocksRefused` (`reason` y, cuando existe, el mismo código de receta en `problems`); nunca se corta en silencio. Los textos para el dueño están en `PLAN_BLOCKS_TEXTS`:

| `reason` | Cuándo | Texto para el dueño |
|---|---|---|
| `too_many_blocks` | Más de 8 bloques en total | El de `too_many_blocks` del §3. |
| `too_many_ai_children` | Más de 6 hijos de IA, contando escenas y avatares (`other_ai_children`) | El de `too_many_ai_children` del §3. |
| `too_many_texts` | Más de 3 textos en el Clip | Tu video puede tener hasta 3 textos y estas partes traen más. Quita alguno para seguir. |
| `too_many_effects` | Más de 8 efectos en el Clip | Tu video puede tener hasta 8 efectos y estas partes traen más. Quita alguno para seguir. |
| `span_lost` | Un texto o un efecto que empieza donde termina la ventana de su parte | Un texto o un efecto queda justo en el cambio a la parte siguiente y no se vería. Muévelo un poco antes o quítalo. |

- Al agregar, los textos y efectos que ya tenía la pista terminan donde empieza la primera parte nueva: si esa parte entra con una unión, la unión es suya, y «hasta el final» era el final de antes. Una parte agregada no puede ser «Sigue a la anterior» (`extend_order`; `propose_parts` nunca la propone). Queda la procedencia de la última idea pedida (`parts_provenance` guarda una); el costo de cada llamada sigue en su propio registro.
- Los 60 s y el resto de las reglas del §3 los dice `ClipBlocks.problems`, con sus códigos de siempre.

### «Ver qué quedó fuera» (m-25143223, PR A: servidor) `[CONSTRUIDO]`

Código: `qualify_api.creative.left_out`. Funciones puras: no escriben, no pagan, no llaman a ningún proveedor y no procesan video. No hay migración: todo sale del análisis guardado. El interruptor `QUALIFY_CLIP_AI_PARTS` sigue apagado. La pantalla (PR B) es del carril B.

Qué puede quedar fuera de «Hacer uno parecido»: lo que pasa del tope de 6 partes (`plan[:PARTS_MAX]`), las colas de un corte de más de 10 s y lo que el análisis no cubrió. `plan_from_analysis` no cambió: ahora arma cada grupo de cortes con `parts._parts_for_group` (`proposed_groups` da todos los grupos antes del tope), y una prueba lo compara con la versión anterior.

| Función | Para qué |
|---|---|
| `left_out_spans(analysis, used, *, products=(), extend_on=None) -> LeftOut` | Los tramos del reel que el Clip **de ahora** no usa, en el orden del reel, y los totales del aviso. |
| `span_entry(analysis, left_out_id, *, products=(), extend_on=None, used=None) -> VideoPartPlan` | La parte de ese tramo, con la misma regla del plan. |
| `check_after_swap(blocks, *, other_ai_children=0, tenant_id=None)` | Lo mismo que `ClipBlocks.problems()`. Se llama después de poner la parte. |

- **`used`** es lo que el Clip usa hoy: sus `ClipBlocks` (solo cuentan las entradas a las que apunta un bloque), sus entradas `VideoPartPlan` o los índices de corte que usan sus partes (uno por parte: un corte largo usado por su cabeza y una cola va dos veces). No sirve el plan de la primera vez, porque el dueño pudo quitar o cambiar partes. Solo cuentan las entradas de **ese** análisis.
- **`LeftOut`**: `spans`, `reel_seconds` (lo que dura el reel), `used_seconds` (lo que duran en el Clip las partes que salen de ese reel: sus bloques con `ClipBlocks`, si no sus `seconds`), `ai_parts` (cuántas partes con IA tiene el Clip) y los topes que explican por qué algo quedó fuera: `max_seconds` (60) y `max_parts` (`PARTS_MAX`, 6). Con índices sueltos, `used_seconds` y `ai_parts` se cuentan con las partes del plan. En pantalla, los segundos van enteros («del segundo 12 al 18»).
- **`LeftOutSpan`**: `id`, `start_s`, `end_s` (segundos del reel), `seconds` (lo que duraría la parte), `description`, `reason`, `mode_hint` (`edit`, `reference` o `extend`; None si no se analizó), `thumbnail_key` y `shot_indexes`. También tiene `swappable`.
  - `id` estable mientras el reel original siga guardado: `cut:<corte>` para una parte (si junta varios cortes, el índice del primero), `cut:<corte>.<k>` para la cola k de un corte de más de 10 s, y `uncovered:start` / `uncovered:end` para lo que no se analizó. Cuando se purga el original (`source_available` en falso), ningún corte puede ser «Igual al original», los cortes se agrupan distinto y los ids pueden cambiar: la pantalla vuelve a pedir la lista y no guarda ids viejos.
  - Las colas no llevan número propio (un `VideoPartPlan` dice el corte, no qué pedazo es), así que **se cuentan**: un Clip con n colas de un corte usa sus n primeras colas. Es exacto para «Sigue a la anterior» (cada una sigue a la parte de antes) y para las colas nuevas (son la misma parte, hecha de nuevo con la misma descripción).
  - `reason`: `parts_cap` (una parte del plan que no está en el Clip, porque pasó el tope o porque el dueño la quitó), `split_tail` (una cola; como «Sigue a la anterior» solo entra justo después del pedazo anterior) o `not_analyzed` (se muestra, pero no se puede cambiar). Los textos de la pantalla están en `LEFT_OUT_REASON_TEXTS` (aprobados por Deivid, m-25143223): «No cupo en tu video, o lo quitaste.», «Es la continuación del tramo anterior: solo puede ir justo después de él.» y «No revisamos este tramo del reel, así que no se puede usar.». `mode_hint` se muestra con las etiquetas que el dueño ya conoce («Igual al original», «Sigue a la anterior»…). Vocabulario: **tramo** es del reel y **parte** es del video del dueño («Usar este tramo en la parte 3»).
  - `thumbnail_key`: la clave en R2 de un cuadro que el análisis ya guardó dentro de los segundos del tramo (el del medio; si ninguno cae ahí, el de `representative_frame` de sus cortes). Si no hay, o si se purgaron, es None. La pantalla firma la miniatura con `part_thumbnail_path(analysis, span.shot_indexes)`.
- **`span_entry`** arma la parte con `_parts_for_group`: «Igual al original» (`edit`) con su ventana del reel (`analysis_id` + `shot_indexes`), o nueva, con sus `seconds`, descripción, avisos y `mode_reason`. Cumple el contrato v1: sin referencias propias, `clip_video_keys` solo como la ventana del reel en `edit` (`REEL_WINDOW_ENTRY_FIELD`) y sin receta propia. **La pantalla la pone en el lugar de la parte que reemplaza** (la entrada de `ai_parts` y el `end_s` de su bloque); el servidor no rehace el plan ni los bloques. Para `used` se pasa el Clip **sin** la parte que sale.
- **Después de poner la parte**, la pantalla llama `check_after_swap(blocks)` (o `blocks.problems()`). Ahí salen los 60 s (`local_length_out_of_range`), los 8 bloques, los 6 hijos de IA y «Sigue a la anterior» fuera de lugar, con sus textos de siempre.

| `SpanRefused.reason` | Cuándo | Texto para el dueño (`SPAN_TEXTS`) |
|---|---|---|
| `span_unknown` | El id no existe en ese análisis o es un tramo sin analizar | Ese tramo del reel ya no está disponible. Elige otro. |
| `span_in_clip` | Con `used`: el Clip ya usa ese tramo | Ese tramo ya está en tu video. Elige otro. |
| `extend_order` | Con `used`: una cola «Sigue a la anterior» (`mode` `extend`) cuyo pedazo anterior no está en el Clip. Una cola hecha nueva (interruptor apagado) entra sola. | Ese tramo continúa otro que no está en tu video. Pon primero el tramo anterior. |

### Clip mixto: avatar y partes con IA (m-25354788) `[CONSTRUIDO]`

Amparado por el §14 del ADR 50 (firmado el 2026-12-17). Sin migración. Un mismo Clip lleva bloques de avatar y partes con IA a la vez.

- **Un solo «Crear»:** `ClipAiPartsService.create_clip_with_ai_parts(..., avatar_blocks=[ClipAvatarPlacement…])`. `ClipAvatarService.create_clip_with_blocks` rechaza un Clip con bloques `ai_part` (`ClipAvatarRefused` · `avatar_with_ai_parts`): para un Clip mixto o con partes se entra siempre por `create_clip_with_ai_parts`. Una transacción, un candado, un tope diario, una revisión del saldo del mes.
- **Lugares (`part_index`):** las partes con IA ocupan 1..M en el orden de la línea de tiempo; los avatares, M+1..M+A. Así un «Sigue a la anterior» nunca queda detrás de un avatar.
- **Una sola espera conjunta:** el Clip espera en `drafting` a sus partes y a sus avatares y se arma **una vez**, cuando los dos tipos están listos (primero `fit_plan`, después `resolve`; `fit_plan` no toca los bloques `ai_part`, y descuenta los segundos estimados de los avatares quitados, m-25460092). No se escribe ningún brief intermedio. Dos relojes de 72 h, uno por tipo: el Clip falla cuando vence el primero (`avatar_block_failed` o `ai_part_expired`).
- **Dinero:**
  - **Al crear:** un solo `charge_many`, todo o nada: el precio del Clip más 1 vista previa por parte con IA y 1 por avatar (sin creaciones; m-25420979). Se conservan el tope diario de avatares (3) y la revisión del saldo del mes; el armado local cuenta una sola vez.
  - **Si falla una parte o un avatar:** se devuelve solo la vista previa de ese intento.
  - **Si falla el Clip entero** (por ejemplo, venció un avatar): se devuelven las vistas previas de **todas** las partes y de los avatares, también las que salieron bien, y las creaciones del Clip.
  - **Al aprobar:** los segundos del avatar y los de las partes se cobran juntos en **un solo cobro todo o nada**. Los finales de 1080p son solo de las partes; el tramo del avatar queda como está. Aprobar otra versión no vuelve a cobrar.
- **Un correo mixto por Clip y por pasada:** si en la misma pasada fallan avatares y partes, sale **un** correo (`mixed_failure_mail`, `qualify_api.mail.clip_ai_part`) que nombra las dos fallas, cada una con sus acciones. Clave de idempotencia por Clip y por pasada. Usa los tipos de correo que ya existen (0186 y 0193).
- **P5:** una parte con IA cuenta como material propio del dueño. Avatar más partes con IA es válido sin 3 s de fotos o videos; un Clip de solo avatares sigue rechazado.
- **Topes e interruptores:** 60 s, 8 bloques (el avatar cuenta como bloque) y 6 hijos de IA (los avatares cuentan ahí: `too_many_ai_children`). Se piden encendidos `QUALIFY_CLIP_AI_PARTS` **y** el interruptor del avatar; con cualquiera apagado se rechaza como hoy. Las escenas del personaje siguen rechazadas con partes o con avatar (`ai_parts_with_scenes`). Los efectos sobre un avatar siguen rechazados y las uniones junto a un avatar son solo «Corte».
- **Acciones sobre un Clip mixto:** `ClipAiPartActions.add_part` y las demás (rehacer, quitar, cambiar modo, reordenar) valen con los dos tipos presentes; ya no se rechaza añadir una parte a un Clip con avatares.

### «Probar esta parte» (m-25205601, PR 1: servidor) `[CONSTRUIDO]`

Amparado por el §13 del ADR 50. Migración `0195` (`content_drafts.try_key`). El dueño crea **una sola** parte con IA (un borrador de 480p, 1 vista previa) **antes** de que exista el Clip. Este PR hace la prueba y su cobro; que «Crear» la adopte, el vencimiento y la cadena de «Sigue a la anterior» son los PR 2 y 3 (`[PROPUESTO]`).

```python
ClipAiPartsService(content).try_ai_part(
    tenant_id=..., brand_id=..., user_id=..., brief=clip_brief, entry_at=n, try_key=uuid,
    avatar_blocks=[ClipAvatarPlacement…],   # los mismos que «Crear»
) -> AiPartTry(draft_id, fingerprint, status, expires_at)
```

- `brief` es el Clip tal como lo tiene el editor; `entry_at` es la entrada de `media.ai_parts` que se prueba. Hace el **mismo hijo** que haría «Crear» (`_prepare_ai_parts`, con el lugar que el bloque tiene hoy en la línea de tiempo en `media.part.index`).
- **Qué es una prueba:** un borrador `CLIP` **sin padre y sin `part_index`**, con `try_key` (la CHECK de la 0119 ya lo permite). `service.check_part_link(..., try_key)` solo deja una parte suelta con `try_key`. La prueba **no es una pieza**: ninguna lista ni contador del dueño la ve (`creative.pieces.top_level_piece` / `TOP_LEVEL_PIECE` / `orm_top_level_piece`; la prueba estática `test_top_level_piece_guard.py` impide volver a escribir `parent_draft_id IS NULL` a mano). La purga de retención **sí** la barre, como a cualquier borrador.
- **Cobro:** 1 vista previa (`charge_many`, una fila) en la misma transacción que el borrador, bajo el candado del negocio; el despacho va después de confirmar. **Sin tope diario**, y no cuenta en los 10 armados locales. Sin vistas previas, nada se escribe (`NotEnoughCreations`).
- **Idempotencia:** `try_key` es la clave (índice único `(tenant_id, try_key)`). La misma clave otra vez devuelve la misma prueba, sin cobrar ni despachar, aunque el brief haya cambiado. Una prueba **viva** (haciéndose o hecha, de menos de 5 días, con sus archivos) con la misma huella (`part_fingerprint`) también se devuelve sin cobrar: la pantalla dice «Ver la prueba».
- **Huella (`part_fingerprint`):** sha256 del brief hijo estampado, sin su lugar en la línea de tiempo (tampoco cuentan los segundos ni la fila de sus referencias, `start_s`, `end_s` y `row`; los segundos de `extend_own` sí cuentan, porque dicen qué tramo se continúa), con las versiones de voz y de proceso, el peso de precio y la versión de la tabla de precios. Se calcula, no se guarda.
- **Si falla** (proveedor, moderación, segador) se devuelve su vista previa, como la de cualquier parte; los reembolsos de «Clip fallido» no le aplican. **Si sale bien y no se usa**, vence a los 5 días (`CLIP_AI_PART_TRY_TTL`, `AiPartTry.expires_at`); no se devuelve nada (el dueño recibió su video) y los archivos se purgan a los 90 días.
- **Una prueba no se aprueba, ni se regenera, ni se «crea otra vez» sola** (`TryNotAPiece`, código `ai_part_try_not_a_piece`, lanzada por `approve`, `reject(regenerate=True)` y `recreate`): se aprueba con su Clip. El repositorio no tiene un manejador de errores de la API para los rechazos de creative (la pantalla Reflex llama al servicio directo y atrapa las excepciones por tipo): la pantalla de la prueba debe atrapar `TryNotAPiece`; si algún día hay API HTTP, es un 409.
- **Sin texto y como parte:** la prueba no le pide texto a Claude (toma el texto vacío de una parte con IA, costo 0), y las reglas VE-09 de «solo partes» (el rechazo `refused: <código>`, el código de falla de Seedance, `raw_key`) la cubren igual que a una parte.

**Rechazos, todos antes de escribir y de pagar:** los de «Crear» para esa parte (interruptor apagado → `RecipeRefused`; regla de la receta; `PartsExtendUnavailable`; `PartsOverBudget`; `BrandNotReady`; `RouteBlockedByPolicy`) y estos:

| Qué | Código | Texto para el dueño |
|---|---|---|
| «Sigue a la anterior» justo después de un avatar | `extend_needs_block_before` | «Sigue a la anterior» necesita una parte con IA justo antes. Elige «Nueva». |
| «Sigue a la anterior» justo después de otra parte con IA, con más de 2 pruebas por hacer (PR 3) | `ai_part_try_chain_too_long` | Primero prueba la parte N; después podrás probar esta. |
| Aprobar o regenerar una prueba suelta | `ai_part_try_not_a_piece` | Una prueba no se aprueba sola: úsala dentro de tu video. |

«Sigue a la anterior» tras un video propio del dueño se prueba sin cadena (y se rechaza antes de cobrar con el interruptor apagado, como en «Crear»).

### «Probar esta parte» (m-25205601, PR 2: «Crear» la adopta) `[CONSTRUIDO]`

Sin migración. Al tocar «Crear», las pruebas que no cambiaron **entran al Clip sin cobrarse otra vez**. Lo hace `create_clip_with_ai_parts`, dentro de su transacción, bajo el candado del negocio (D10 y D11 del plan):

1. **Candidatas, con candado de fila.** `SELECT … FOR UPDATE` (`live_tries` y `lock_tries`) de las pruebas de la misma marca con `try_key`, sin padre, en `drafting` o `generated`, de menos de 5 días (`CLIP_AI_PART_TRY_TTL`), con sus archivos (`media_purged_at` vacío). El candado también detiene al worker que termina o falla una prueba en ese momento. Cada parte que «Crear» iba a hacer toma la candidata de **su misma huella** (`part_fingerprint`, la del hijo que haría «Crear»); una prueba sirve a **una** parte. Nada la ofrece el cliente: el servidor decide qué se adopta.
2. **Cobro de lo que no se adopta.** `prices`, el saldo (`shortfall`) y `charge_many` se arman **después** de elegir: lo adoptado no se cobra ni se vuelve a despachar (ya tiene su fila de cobro y su trabajo). Con saldo para N−1 partes y 1 prueba, «Crear» pasa.
3. **Un solo `UPDATE`.** Si el dueño reordenó, el brief de la prueba se escribe de nuevo con el `media.part.index` nuevo (`replace_brief`, igual que «Crear otra versión»). Después, **un** `UPDATE content_drafts SET parent_draft_id = :clip, part_index = v.slot FROM (VALUES …) v(id, slot) WHERE d.id = v.id AND d.parent_draft_id IS NULL AND d.try_key IS NOT NULL RETURNING d.id` (`adopt_tries`). Si devuelve menos filas de las elegidas (otro «Crear» la tomó), `CheckpointError` y la transacción se deshace entera: nunca queda media adopción. Un «Crear» rechazado (saldo, tope del avatar, un fallo al cobrar) deja la prueba suelta y sin tocar.
4. **Qué pasa después.** La prueba adoptada es una parte más del Clip (`parts_of` la ve; conserva su `try_key`, pero tiene padre, así que ya no se trata como suelta: se puede pedir «otra versión» y ninguna regla de «una prueba no es una pieza» la rechaza). Si estaba `drafting`, el Clip la espera como a cualquier parte. Si falla, vuelve su vista previa y el Clip espera la elección del dueño (72 h). **Si el Clip falla o vence, su vista previa vuelve con las demás partes**, una sola vez (`_fail_waiting_clip` y `_give_back_ai_parts_of_failed_clip` leen las partes por el padre). Una prueba **no adoptada** queda fuera de esos filtros: no tiene padre, nada la devuelve ni la toca. Al aprobar el Clip se cobran los segundos como a toda parte; su vista previa ya estaba pagada.
5. **Se repite el mismo «Crear»** (`request_key`): no cobra ni despacha nada; responde con el Clip y sus partes, la adoptada incluida.
6. **Vencimiento:** una prueba de más de 5 días no se adopta; «Crear» hace la parte de nuevo. No se devuelve nada de la vencida.
7. **Dos textos nuevos** (`qualify-copy-es`): si otro «Crear» tomó la prueba al mismo tiempo, `ClipAiPartsRefused` con código `ai_part_try_taken` y «Otra creación usó esta prueba al mismo tiempo. Vuelve a tocar «Crear».» (la transacción se deshace entera); si se pide `try_ai_part` con la `try_key` de una prueba que ya es parte de un Clip, `ai_part_try_adopted` y «Esta prueba ya está en tu video.», sin cobrar ni despachar.
8. **El tope en dólares** de «Crear» cuenta solo las partes que no se adoptan (una adoptada no hace otra llamada al proveedor). El candado de fila (`lock_tries`) toca solo las pruebas elegidas y vuelve a comprobar su estado y su edad bajo el candado.
9. **Una parte que sigue a otra parte con IA** se adopta junto con su anterior (la cadena, PR 3, más abajo).

**Lectura para la pantalla (ED-08a):**

```python
ClipAiPartsService(content).tries_of(tenant_id, brand_id) -> tuple[AiPartTry, ...]
```

Las pruebas **vivas** de la marca (haciéndose o hechas, de menos de 5 días, con archivos, sin Clip), la más nueva primero, cada una con `draft_id`, `fingerprint`, `status` y `expires_at` (`created_at` + 5 días). Una fallida, vencida o ya adoptada no sale. La pantalla compara la `fingerprint` con la que da `try_ai_part` para decir «Ver la prueba» o «Algo cambió desde que la probaste. Pruébala otra vez para ver cómo queda.». Una sola lectura por `tenant_session`.

**Textos del botón** (para el PR de la pantalla, `qualify-copy-es`): «Probar esta parte · 1 vista previa»; si ya hay una prueba viva idéntica, «Ver la prueba». Con la cadena (PR 3): «Probar las 2 partes · 2 vistas previas», la ayuda «Esta parte sigue a la anterior, así que la probamos también.», «Primero prueba la parte N; después podrás probar esta.» y «El costo cambió: ahora son N vistas previas. Revísalo y vuelve a tocar.». El PR 3 los deja como constantes y funciones puras (`try_button_text`, `TRY_CHAIN_HINT`, `chain_too_long_text`, `quote_changed_text`).

### «Probar esta parte» (m-25205601, PR 3: «Sigue a la anterior» probada) `[CONSTRUIDO]`

Sin migración. Una parte en modo «Sigue a la anterior» justo después de **otra parte con IA** se prueba **encadenada** a la prueba de esa parte (decisiones D13 a D21 del plan; respuestas P2 a P6 de Deivid). Después de un video propio del dueño no hay cadena (se prueba suelta, como en el PR 1); después de un avatar sigue rechazada (`extend_needs_block_before`).

```python
service.try_quote(tenant_id=..., brand_id=..., brief=clip_brief, entry_at=n, avatar_blocks=[…]) -> TryQuote(previews, slots, reused, refusal)
service.try_ai_part(..., expected_previews=quote.previews) -> AiPartTry(draft_id, fingerprint, status, expires_at, charged_previews, chain)
```

1. **El vínculo.** `PartRef.follows_try: UUID | None`, válido **solo** con `mode == "extend"`. Lo escribe solo el servidor: un brief del cliente que lo traiga se rechaza (`ValueError`) antes de leer o cobrar nada. Una parte sin vínculo se guarda exactamente como antes.
2. **El recorrido (`chain_links` y `walk_chain`, puros).** Desde el bloque tocado se camina hacia atrás mientras la parte sea un «Sigue a la anterior» justo después de otra parte con IA. Se para en la **primera prueba viva con la huella encadenada igual** (el ancla: se reusa y no se cobra) o en la raíz (una parte que no es «Sigue a la anterior», o uno que sigue a un video propio). Se hacen las partes que quedan entre el ancla y el bloque tocado. **Tope: 2 por toque.** Con más se rechaza antes de cobrar y sin escribir (`ai_part_try_chain_too_long`, «Primero prueba la parte N; después podrás probar esta.», con **N** el número que el editor muestra en la **primera parte sin probar del tramo**; probarla cuesta 1 vista previa y nunca se rechaza). Con una prueba viva idéntica del bloque tocado no se hace nada (P5 = A): se devuelve y el botón dice «Ver la prueba».
3. **La huella encadenada.** La de un «Sigue a la anterior» lleva además la huella de la anterior (`part_fingerprint(..., previous=)`): un cambio en la anterior cambia las dos. Una prueba que sigue a otra solo cuenta como **viva** mientras la otra lo está (`tries_of`).
4. **Una sola transacción, todo o nada.** Bajo el candado del negocio se vuelve a recorrer la cadena (otro toque pudo crear un ancla), se revisa el saldo de las N vistas previas, se escriben los N borradores de la raíz al tocado —cada uno con `follows_try` = el anterior— y **un** `charge_many` de N filas. Sin saldo para todas: `NotEnoughCreations` y nada escrito. `expected_previews` (lo que mostró la pantalla) distinto de N: `ai_part_try_quote_changed` y nada escrito; si ya no queda nada por hacer (otro toque la hizo), se devuelve la prueba viva sin cobrar, sea cual sea `expected_previews`. El despacho va después, en orden.
5. **Claves.** El eslabón tocado lleva la `try_key` del toque; los que se crean detrás, `uuid5(TRY_CHAIN_NAMESPACE, f"{try_key}:{huella}")`. Repetir el toque da las mismas claves: devuelve la cadena entera (`chain`, de la raíz al tocado), sin cobrar ni despachar (`charged_previews == 0`). Dos toques a la vez con otra clave sobre la misma cadena: el segundo, bajo el candado, encuentra las pruebas del primero y las reusa.
6. **El archivo anterior.** `DbPreviousParts` sin padre lee la prueba que nombra `follows_try` como la única parte anterior (`pick_previous_of_try`); con padre (ya adoptada) usa el camino de siempre por hermanos, que encuentra el mismo borrador y el mismo archivo porque la adopción deja a la anterior justo antes. Mientras la anterior se hace, la prueba espera sin llamar al proveedor; cuando se asienta, el gancho de «parte asentada» (`release_next_try_extend`, solo si el borrador tiene `try_key`) la despierta.
7. **Si la anterior no salió** (falló, se purgó o venció) la prueba falla **sin llamar al proveedor** y su vista previa vuelve **una sola vez**; en una cadena larga cae en cascada, cada eslabón devuelve lo suyo. Quien falla una prueba despierta a la que la espera: el gancho de FAILED, el segador (`reap_stale_drafts`) y un Clip que detiene sus partes (`stop_children`, `release_try_followers`). Una anterior ya hecha cuyo borrador del proveedor venció, o sin archivo, también cuenta como no disponible. Texto para el dueño: «La parte anterior ya no está disponible, así que esta no se pudo hacer. No se descontó nada de tu plan.».
8. **«Crear».** Adopta cada cadena por su **prefijo válido más largo**, en el mismo `UPDATE … FROM (VALUES …)` de las pruebas sueltas: un «Sigue a la anterior» solo es candidato si su `follows_try` es **exactamente** la prueba elegida para la parte anterior en ese mismo «Crear». Si la anterior cambió, venció, falló o la tomó otro, ni ella ni nada después se adopta y esas partes se hacen y se cobran. Si el `UPDATE` devuelve menos filas de las pedidas, `ai_part_try_taken` y todo se deshace: nunca un Clip con media cadena.
9. **Vencimiento.** Cada eslabón tiene sus 5 días (`CLIP_AI_PART_TRY_TTL`) desde su creación; `AiPartTry.expires_at` de un eslabón es el **mínimo** entre el suyo y el de todos los anteriores. Si vence la anterior y la siguiente no, la siguiente ya no se adopta (no se devuelve nada: salió bien) y «Crear» hace y cobra las dos.
10. **Devoluciones.** Una prueba adoptada vuelve con el Clip si este falla o vence (D12), una vez cada eslabón; si el último seguía esperando, `_fail_waiting_clip` lo marca fallido y cancela su trabajo en la misma transacción.

| Qué | Código | Texto para el dueño |
|---|---|---|
| Más de 2 pruebas por hacer en un toque | `ai_part_try_chain_too_long` | Primero prueba la parte N; después podrás probar esta. |
| La cola de generación está apagada (`QUALIFY_CREATIVE_DISPATCHER` no es `queue`, o tiene un valor inválido): vale para «Probar esta parte» y para «Crear» con partes con IA o avatares, que se rechazan antes de escribir o cobrar; `try_quote` la devuelve como `refusal` para esconder el botón | `queue_off` | Ahora no podemos crear con IA. Inténtalo más tarde; mientras, puedes armar tu video con tus fotos y videos. (el texto vive en `queue_dispatch.QUEUE_OFF_TEXT`; la pantalla lo importa de ahí) |
| La cola de generación está apagada: también en las acciones sobre un Clip ya hecho (`add_part`, `retry_part`, `make_part_new`, `change_part_mode`, `redo_part`, `trim_part`, `remove_part`, `rearrange`, `retry_block`), que cobran o rearman el video dentro del proceso de la pantalla | `queue_off` | El mismo texto de arriba |
| El costo ya no es el que mostró la pantalla | `ai_part_try_quote_changed` | El costo cambió: ahora son N vistas previas. Revísalo y vuelve a tocar. (con 1: «ahora es 1 vista previa») |
| La anterior no salió (la prueba falla sola) | `part_failed` | La parte anterior ya no está disponible, así que esta no se pudo hacer. No se descontó nada de tu plan. |

**Textos del botón** (`try_button_text`): «Probar esta parte · 1 vista previa»; «Probar las 2 partes · 2 vistas previas»; «Ver la prueba» (cuando no hay nada que cobrar). Línea de ayuda con 2: «Esta parte sigue a la anterior, así que la probamos también.».

### «Editar» un video aprobado (m-25388360, PR 2: servidor) `[CONSTRUIDO]`

Guardar un recorte sobre un Clip aprobado crea una **pieza nueva** en «Por aprobar»; el aprobado (aprobado, programado, publicándose o publicado) solo se lee: ni sus filas, ni las de sus partes, ni su calendario ni sus archivos cambian. Clase: `creative.clip_approved_edit.ClipApprovedEdit(content)`. Las dos llamadas bloquean (base de datos y R2): la pantalla las corre fuera del bucle de eventos.

**Lectura** — `approved_edit_view(tenant_id=, clip_id=) -> ApprovedEditView | None` (None: no es un Clip de este negocio). `can_edit`; `code` + `owner_message` cuando no; `copied_from` (`draft_id`, `revision`, `version_id` de la pieza de la que es copia); `open_copy_id` (ya hay una copia sin aprobar); `parts` (por parte activa: `part_id`, `usable_s` o `code`/`owner_message`). En una pieza que no está aprobada: `can_edit=False`, `code=""`.

**Guardar** — `trim_approved(tenant_id=, user_id=, clip_id=, trims=((part_id, start_s, end_s), …), attempt_key=) -> ApprovedTrim`. Los `part_id` son los del **original**. `attempt_key`: un UUID por toque; repetirlo devuelve la misma copia.

| `outcome` | `draft_id` | Qué pasó |
|---|---|---|
| `created` | la copia | Copiada en `generated` y recortada; su armado queda en cola |
| `open_copy` | la copia que ya esperaba | **No se recortó nada**: la pantalla la abre |
| `unchanged` | `None` | Los recortes no cambian nada: no se creó pieza |

Se revisa todo antes de copiar archivos (reglas del recorte, `plan_trims`, la misma función de `trim_parts`); luego, en **una** transacción bajo el candado del negocio: que el original siga igual y con archivos, la copia (partes, textos con sus ediciones y el elegido, fotos usadas) y `trim_parts` sobre las partes copiadas. Si algo se rechaza no queda pieza. No se copian aprobación, calendario, publicaciones, anuncios ni cobros. Sin migración.

**Rechazos** (`ClipAiPartsRefused`, `code`), en el orden en que se miran (lo que nunca se podrá, antes que lo que solo hay que esperar):

| Código | Texto |
|---|---|
| `open_copy` (solo en la lectura) | Ya tienes una versión editada de este video en «Por aprobar». Ábrela para seguir con ella. |
| `purged` | Los archivos de este video ya se borraron, así que ya no puedes editarlo. Crea un video nuevo para empezar otra vez. |
| `no_parts` | Este video no tiene partes creadas con IA para recortar. Crea uno nuevo para hacer cambios. |
| `avatar` | Los videos con avatar todavía no se pueden editar después de aprobarlos. Tu video aprobado no cambia. |
| `character_scenes` | Los videos con escenas del personaje todavía no se pueden editar después de aprobarlos. Tu video aprobado no cambia. |
| `not_local_clip`, `legacy_files` | Este video no se puede editar después de aprobarlo. Crea uno nuevo para hacer cambios. |
| `part_final_expired` (gana sobre `part_final_failed`) | La vista previa de una parte de tu video venció, así que ya no puedes editarlo. Crea un video nuevo para hacer cambios. |
| `part_final_failed` | No pudimos preparar una parte de tu video. Abre el video y toca «Intentar de nuevo»; cuando esté lista, podrás editarlo. |
| `part_final_pending` | Una parte de tu video todavía se está preparando. Podrás editarlo cuando esté lista. |
| `final_failed` | No pudimos preparar tu video final. Abre el video y toca «Intentar de nuevo»; cuando esté listo, podrás editarlo. |
| `final_pending` | Tu video final todavía no está listo. Podrás editarlo cuando termine. |
| `final_gone` (gana sobre los cuatro anteriores de finales, salvo `part_final_expired`): el detalle ya no ofrece «Intentar de nuevo» ni queda nada que esperar (en duda, cancelado, sin intentos o sin plazo, o pagado sin cerrar tras 24 h) | El video final de esta publicación ya no se puede preparar, así que no puedes editarlo. Crea un video nuevo para hacer cambios. |
| `not_approved` | Este video ya no está aprobado, así que no guardamos tu recorte. Recarga la página para ver cómo quedó. |
| `original_changed` | Este video cambió mientras guardábamos tu recorte, así que no lo guardamos. Recarga la página y vuelve a intentarlo. |
| `copy_failed` | No pudimos guardar tu recorte. Tu video aprobado no cambió. Vuelve a intentarlo en un momento. |
| `destination_clash`, `source_path_left` | Este video no se puede editar por ahora. Tu video aprobado no cambió. (Defecto nuestro: queda en el registro de errores) |

Además pasan los de `trim_parts` (`trim_*`, `part_not_in_video`, `switched_off`, `queue_off`) y `LocalDailyCapReached` (`local_daily_cap_reached`).

**Lo que hace la pantalla** `[CONSTRUIDO]` (el detalle de la publicación, `Qualify/clip_made_edit_*`, con `QUALIFY_CLIP_EDITOR` y `QUALIFY_CLIP_AI_PARTS` encendidos):

- El botón es «Recortar partes», con la misma lista de partes y el mismo recorte de «Por aprobar». No sale con `no_parts`, `not_local_clip`, `legacy_files`, en piezas no aprobadas, ni si ninguna parte trae `usable_s`.
- Los demás motivos salen al tocarlo, con el texto del servidor (con «Abrir» si ya hay una copia). El detalle es la misma pantalla donde está «Intentar de nuevo».
- El botón de guardar es «Guardar como video nuevo», y debajo: «Gratis. Usa 1 de tus {cap} cambios de hoy. Creamos un video nuevo en «Por aprobar» y tu video aprobado no cambia.»
- `created`: se abre el video nuevo con «Creamos un video nuevo con tu recorte. Lo estamos armando.» `unchanged`: se cierra el recorte, como en «Por aprobar».
- Si el video aprobado sigue programado (una fecha que «Tu semana» deja cancelar y que no venció), con el aviso sale además: «Tu video aprobado sigue programado. Si prefieres el nuevo, abre «Tu semana» y toca «Cancelar publicación» en el anterior.» Sigue visible mientras el video nuevo esté en «Por aprobar» en esa sesión, se vuelve a leer al cargar la página y no cancela nada solo.
- Si al guardar vuelve `open_copy`: «Ya tenías una versión editada de este video en «Por aprobar», así que no guardamos este recorte. Ábrela para seguir con ella.» Botón «Abrir».
- Tope del día: «Ya usaste los {cap} cambios de hoy. Mañana podrás editar este video.»
- Un `attempt_key` nuevo en cada intento; si no llegó respuesta, repetir el mismo recorte usa la misma clave.

**Límites conocidos** (van aparte):

- Si dos pestañas guardan a la vez, o la transacción falla y nadie reintenta, quedan en R2 archivos copiados sin pieza; nada los borra.
- Una copia rechazada no cuenta como abierta: si se crea otra y luego se recorta la rechazada, quedan dos copias abiertas del mismo original.

**Costo:** copiar, 0. Recortar y armar, 0 creaciones y 1 armado del día. Aprobar la copia, 0 segundos: una parte que muestra su versión copiada (la activa es la 1 y el brief de **esa versión** lleva `media.copied_from`, aunque un cambio posterior haya fallado) no se cobra; una parte rehecha en la copia se cobra como cualquiera.

**Procedencia:** `media.copied_from`, solo del servidor (`new_draft_inputs` la borra); en la copia del Clip apunta al Clip y en cada parte a su parte de origen.

## 5. Textos con IA (m-25367364, PR 1: servidor) `[CONSTRUIDO]`

Sin migración y sin pantalla (la pantalla es el carril B, después de m-25112921 y m-25367033). El dueño recibe una sugerencia que puede aceptar, editar o descartar, nunca algo automático. Aplica a tres textos: el guion del avatar de cada parte, el texto en pantalla (de una parte o del Clip) y la descripción de la publicación (el *caption*) del Clip. Queda fuera la línea del personaje (m-25129386, que sigue como está), las respuestas automáticas y los subtítulos.

**Pantalla, texto de publicación (PR 1) `[CONSTRUIDO]`:** la tarjeta «Mejorar con IA» sale bajo «Texto de la publicación» al editar un Clip, solo con el interruptor encendido (`DraftVM.clip_text_ai`). El `subject_key` de la descripción es fijo por Clip (recargar no reinicia el tope de 10) y el bloqueo por tope se levanta a la medianoche del negocio. La versión elegida queda en el campo y se guarda con «Guardar», como un texto escrito a mano. El guion y el texto en pantalla están abajo.

**Pantalla, guion del avatar y texto en pantalla (PR 2) `[CONSTRUIDO]`:** la misma tarjeta sale en el editor de Clip bajo «Escribe lo que dirá tu avatar» y bajo «Qué dice» del texto en pantalla, solo con el interruptor encendido (`CreativeState.clip_text_ai_on`).

- `about` es «¿De qué trata tu video?» y el producto, el elegido; no hay borrador todavía.
- `seconds`: guion = el tiempo que el dueño fijó a mano en el bloque; si no fijó ninguno, hasta 15. Texto = lo que se ve ese texto. El texto nunca pasa de 120 caracteres.
- `subject_key` = `uuid5(sesión de la pestaña, "c{n}:{target}:{id}")`: `n` cuenta los videos que tuvo el editor, así `t1`/`a1` de otro video no comparten tope; recargar la página o quitar y volver a poner el texto en el mismo lugar no lo reinicia. El tope de 10 es por texto **y por pestaña/sesión del editor** (una pestaña nueva o un video nuevo dan clave nueva); el límite real es el de 30 al día por negocio.
- Las versiones son del texto que está: al quitar un texto o avatar (o crear otro en su lugar) su tarjeta empieza de cero (conserva el tope); si había una petición en curso, no se paga una segunda y su respuesta no se muestra. Vaciar el campo a mano no borra las versiones ya pedidas. Un envío atrasado del guion no pisa la versión elegida (`ai_rev`).
- Elegir pone el texto como si se escribiera: el bloque del avatar sigue sus reglas de duración y el campo se repinta. Nada se crea ni se cobra. El editor no tiene deshacer: vale «Volver a mi texto».
- **Marca de procedencia:** se guarda la versión elegida junto al texto; la marca (`suggested`, `prompt_version`, `model_id`) sale solo mientras el texto sea esa versión. Si el dueño lo cambia, deja de salir (es suyo). Sin migración.
- **Antes de «Crear»:** filas en el resumen («Avatar 1» o «Texto en pantalla»), sin bloquear, solo por un dato que **no dice ningún guion ni texto en pantalla de ese video** (mismo comparador de significados del servidor, sin IA; no cuentan textos vacíos ni avatares quitados). Si dos textos hechos con IA pierden el mismo dato, un solo aviso, en el primero. Dentro de la tarjeta se sigue avisando por versión. Los datos guardados solo alimentan esos avisos.
  - Avatar: «No incluye tu precio: $20. Puedes crear tu video así o tocar «Cambiar» para agregarlo.»
  - Texto en pantalla: «Dice «Ven hoy». No incluye tu precio: $20. Puedes crear tu video así o tocar «Cambiar» para agregarlo.» Con varios datos, las frases seguidas y un solo cierre con «agregarlos».
- **Contador en el editor** (en vez de «Te quedan N sugerencias…»): «Puedes pedir versiones N veces más hoy para este texto.» si manda el tope del texto, «Puedes pedir versiones N veces más hoy.» si manda el del negocio (con 1, «1 vez»); con 0, los textos del servidor. La publicación no cambia.
- **Sin nada de qué partir** (guion y texto en pantalla): «Escribe arriba, en una frase, qué quieres decir y te proponemos el texto.»
- Etiquetas: «Más directa», «Más cercana», «Más llamativa», «Más corta», «Invita a comprar o escribir», «Despierta curiosidad».

**Interruptor:** `QUALIFY_CLIP_TEXT_AI` (`1`/`on`/`true`; apagado en todos los entornos). **Condición para encenderlo (Deivid, 2026-12-22): no se enciende sin el aviso en pantalla de qué dato falta** (`missing`); en `TEXTOS-CLIP-003` una versión de guion perdió el horario del dueño y se aceptó el fallo con esa condición. Apagado, el servidor rechaza con `switched_off` antes de leer nada. La pantalla pregunta por `Qualify.creative_provider.clip_text_on()`.

**La llamada:**

```python
ClipTextService.suggest(tenant_id, brand_id, user_id, subject_key, request_key, ask: ClipTextAsk) -> ClipTextSuggestion
# desde la pantalla: creative_provider.suggest_clip_text(tenant_id, brand_id, user_id, subject_key=…, request_key=…, target=…, text=…, about=…, product_id=…, draft_id=…, seconds=…)
```

- **`ClipTextAsk`:** `target` (`avatar_script`, `on_screen`, `caption`), `text` (lo que el dueño ya escribió; vacío = «Escribir con IA»), `about` (de qué trata su video), `product_id` (opcional), `draft_id` (el Clip; obligatorio para el caption) y `seconds` (avatar: cuánto habla, entero de 1 a 30, obligatorio; texto en pantalla: cuánto se ve). El servidor lee el producto, el Brand Kit y el título del borrador por `tenant_session`; el precio del catálogo nunca se manda al modelo.
- **`ClipTextSuggestion`:** `texts` (de 1 a 3 enfoques; primero los que conservan todos los datos del dueño y, entre iguales, en el orden de las tarjetas), `approaches` (la clave del enfoque de cada texto, para su etiqueta), `missing` (por cada texto, lo que perdió; ver abajo), `target`, `prompt_version`, `model_id`, `cost_usd`, `left_today`, `subject_cap_binds` (si el tope que manda es el del texto), `seconds_estimate` (avatar: lo que tarda el primero en voz alta) y `left_today_text` (qué se muestra: «Te quedan N sugerencias hoy.»).
- **Datos del dueño** (v3): los prompts piden conservar en las tres versiones del guion y la descripción el precio, la promoción, la fecha y el horario que escribió el dueño, y que cada una nombre qué se ofrece y quién; en el texto en pantalla el orden es precio o promoción, fecha u horario, producto, y el negocio solo si cabe. El servidor lo comprueba sin IA (`missing_owner_data(texto_del_dueño, versión, about)`): `missing[i]` es una tupla de `OwnerDatum(kind, text)`, con `kind` en `price`, `promo`, `date`, `schedule` y `text` tal como lo escribió. Se comparan significados, no letras (`creative/clip_text_data.py`): «$25.000», «25 mil» y «veinticinco mil» son el mismo precio (con decimales; si los dos dicen la moneda, debe coincidir, y «$» vale para pesos o dólares); «6 pm» y «18:00», «de 8 a 5» y «de 8:00 a 17:00», «2x1» y «dos por uno», «1 de mayo» y «primero de mayo» también; un rango es un solo dato. Los datos salen de `text` y de `about` a la vez, sin repetirlos (decisión del 2026-12-27: en un Clip el texto del campo suele haberlo escrito Qualify). La pantalla los calcula igual y, si el dueño retoca una versión y pide otras, los vuelve a leer de lo que dejó escrito. Un dato que el retoque ya no menciona se sigue avisando, pero no se envía al modelo: se envían solo las palabras del dueño. La versión **no se descarta**: la pantalla avisa. **Límites:** no distingue precios intercambiados o repetidos; no ve «Corte a 8», «24/7», «lun a vie», «hoy», «mañana», un mes sin día, un rango que sube sin señal de hora ni uno escrito con guion. Los dos campos nuevos tienen valor por defecto `()`.
- **Tres enfoques por toque** (P2): como «Mejorar mi texto». La tarjeta los muestra y el dueño elige uno, lo edita o descarta todo. «Otras versiones» pide tres nuevas, con otro `request_key`. Solo salen los que pasan las revisiones; si ninguno pasa es `text_suggestion_failed`.
- **Campo vacío** (P4): «Escribir con IA» parte de `about` y del producto. Con texto escrito, el botón es «Mejorar con IA».
- **Largo del avatar:** `script_seconds = ceil(caracteres / 15)`, como el resto del Clip, y a lo sumo 30 s. El prompt apunta a un 10 % menos y pide caracteres y palabras, con un ejemplo. Nunca se recorta en silencio: se muestran solo los enfoques que caben (P6).
- **Largo del texto en pantalla:** unos 12 caracteres por segundo visible, entre 25 y 120. El prompt pide una sola frase y nunca apunta a más de 60.
- **Caption:** pasa por `check_hard_rules` de la marca (palabras y afirmaciones prohibidas, largo y emojis). Los hashtags los elige el dueño aparte.
- **Sin hechos nuevos:** una cifra que no estaba en lo que escribió el dueño ni en la marca (nombre, posicionamiento, audiencia y categoría del producto). Una cifra que solo está en la marca se acepta si el texto la usa como la marca (cuenta lo mismo, en las dos es una hora del mismo momento del día, sigue a la misma palabra, la expresión está igual y no va junto a «gratis» ni a una palabra de precio, o es parte del nombre; una hora con minutos se lee entera y debe ser la misma; «gratis» o «garantía» solo si la marca lo dice), nunca junto a moneda o %, ni como «2x1», ni junto a una palabra de descuento (oferta, promo, bono, gratis…); «desde AÑO» con un múltiplo de 50 exige la misma palabra delante que la marca, o que nada lo siga; los minutos en letras («y media», «y cuarto», «y treinta») se leen como hora. Un precio que el dueño no escribió se descarta aunque esté en la marca (el símbolo de moneda solo vale si lo escribió el dueño), o un hecho que el modelo mismo lista como agregado, descarta el enfoque (o el toque entero).

**Costo y topes** (P1): gratis para el dueño, que nunca ve dinero. Cada toque es **una** fila de `creative_usage_events` (`unit = 'clip_text_suggestion'`, `subject_key` = la clave estable del texto) que reserva US$0,02 antes de llamar y se liquida con los tokens reales; si no se cobró nada, se anula (`clip_text_suggestion_released`). También queda en el libro de consumo (`textos-video-ia`). Un toque cuenta una sola vez aunque devuelva tres versiones. Tope: 10 por texto y 30 por negocio al día, compartidos entre los tres tipos y aparte de los del personaje; el día es el del negocio (`tenants.timezone`), y además manda el tope mensual en dólares de la marca. Un doble toque (`uuid5(negocio:subject_key:request_key)`) devuelve `suggestion_repeated` sin llamar al modelo. El libro es `suggestion_ledger.PostgresSuggestionLedger`, el mismo del personaje con sus valores por parámetro.

**Modelo y procedencia:** `claude-haiku-5-5`, esfuerzo bajo, `max_retries=0`. Prompts `clip-guion-v3`, `clip-texto-pantalla-v3`, `clip-caption-v3`. La fila de uso guarda el modelo, la versión de la tabla de precios, los tokens y el costo; el libro de consumo guarda la versión del prompt. Aceptar cuenta como entrada manual (excepción del 2026-11-04). Aun así, el esquema trae una marca liviana, siempre opcional: `AvatarBlockRequest.script_suggested` / `script_prompt_version` / `script_model_id` y `VideoTextLayer.suggested` / `prompt_version` / `model_id` (no se serializan mientras estén sin usar, así un borrador viejo se lee igual). El caption no lleva marca en `CopyPayload`: su versión de prompt queda en el libro de consumo y la fila de uso guarda el `draft_id` del Clip (`creative_usage_events.draft_id`), así un caption aceptado queda ligado a su versión de prompt.

**La marca del avatar llega al brief del bloque:** `block_brief` la copia a `media.own_script_suggested` / `own_script_prompt_version` / `own_script_model_id`.

**`subject_key`:** la pantalla lo deriva estable, `uuid5(ns, f"{borrador_o_sesión}:{lugar}:{target}")`, uno por campo y el mismo en cada toque de ese campo. Una clave nueva en cada toque saltaría el tope de 10 por texto (cada clave nueva tiene sus 10 propios); el de 30 por negocio se mantiene; el `request_key`, en cambio, sí es nuevo en cada toque.

**Un caption aceptado en un Clip ya aprobado** (P3): se aplica con `edit_variant` y el Clip vuelve a «Por aprobar»; la pantalla lo avisa antes.

**Textos de la tarjeta** (la pantalla los usa tal cual):

- Nota fija sobre las versiones (*Propuesta de UX; los textos los aprueba Deivid con la pantalla*): «Revísala antes de usarla: puede faltar algo que escribiste.» La pantalla nunca dice que la versión incluye todos los datos, aunque `missing` venga vacío.
- Etiquetas de los enfoques, en femenino y nunca las claves internas del prompt: «Más cercana», «Más corta», «Más directa», «Más descriptiva».
- Etiqueta de cada clave de `approaches`, y las tres que faltaban (*Propuesta de UX; los textos los aprueba Deivid con la pantalla*):
  - Guion: `directo` «Más directa», `cercano` «Más cercana», `con_gancho` «Más llamativa».
  - Texto en pantalla: `corto` «Más corta», `llamado` «Invita a comprar o escribir», `curioso` «Despierta curiosidad».
  - Descripción: `directa` «Más directa», `descriptiva` «Más descriptiva», `cercana` «Más cercana».
- Aviso por cada dato de `missing`, con `{dato}` = `OwnerDatum.text` (*Propuesta de UX; los textos los aprueba Deivid con la pantalla*):
  - `price`: «No incluye tu precio: {dato}.»
  - `promo`: «No incluye tu promoción: «{dato}».» Si es solo «gratis»: «No dice que es gratis.»
  - `date`: «No dice el día o la fecha: «{dato}».»
  - `schedule`: «No dice el horario: «{dato}».»
  - Varios: «No incluye: {dato} · {dato}.»
- Botón de cada versión: «Usar esta versión», con la ayuda «Se pone en tu video y puedes cambiarla».
- «Otras versiones» (pide tres nuevas) y «Cerrar las versiones» (guarda la lista; nunca toca el campo). Solo «Volver a mi texto» cambia el campo, y devuelve lo que había antes de cualquier versión.
- Contador debajo de la tarjeta, también después de un fallo: `left_today_text` («Te quedan N sugerencias hoy.»).
- Aviso antes de usar un caption en un Clip aprobado: «Si la usas, tu video vuelve a «Por aprobar» para que lo revises otra vez.»
- Los botones siguen siendo «Mejorar con IA» y «Escribir con IA» (aprobados por Deivid). La pantalla los esconde si `clip_text_on()` es falso.
- **Texto de publicación, como quedó en pantalla** (PR 1; Deivid aprobó las sugerencias de UX el 2026-12-27; donde difiera de lo anterior, manda esto):
  - Orden: campo, aviso de guardar, datos que faltan, «Volver a mi texto», versiones. Al usar una versión la vista va al campo.
  - Con una versión elegida y sin guardar: «Todavía no está guardada. Toca «Guardar cambios».»
  - Mientras llega: «Preparando tus versiones…»; al llegar se anuncia «Listo: N versiones para elegir» o «Lista: 1 versión para elegir».
  - Nombres: «Más directa», «Con más detalles», «Más cercana»; sin nombre, «Versión 1», «Versión 2»…
  - Quedan: «Puedes pedir versiones N veces más hoy para este video.» / «… 1 vez más …».
  - Límite del video (todas sus variantes): «Ya usaste las 10 sugerencias de hoy para este video. Escríbelo tú o pide más mañana.»
  - Se avisa de más a propósito: los datos de `about` se siguen pidiendo aunque el dueño haya cambiado ese valor en el campo.
  - Sin nada de qué partir: «Escribe arriba, en una frase, de qué trata tu video y te proponemos el texto.»
  - Si cambió el texto mientras tanto: «Cambiaste el texto mientras tanto. Toca «…» de nuevo.», con el nombre del botón.

**Rechazos** (`ClipTextRefused.code` y `.owner_message`; la pantalla lee el código y muestra el texto):

| Código | Cuándo | Texto para el dueño |
|---|---|---|
| `switched_off` | `QUALIFY_CLIP_TEXT_AI` apagado | Las sugerencias de textos aún no están listas. Mientras tanto, escríbelos tú. |
| `text_nothing_to_use` | No hay texto, ni «de qué trata», ni producto, ni título del video | Cuéntanos en una frase de qué trata tu video y te proponemos el texto. |
| `avatar_seconds` | Avatar sin segundos enteros de 1 a 30 | El avatar puede hablar de 1 a 30 segundos. Cambia la duración y pide la sugerencia otra vez. |
| `product_missing` | El producto no existe, está retirado o es de otra marca | No encontramos ese producto en tu catálogo. Elige otro o pide la sugerencia sin producto. |
| `draft_missing` | El borrador no existe, es de otra marca, o el caption se pide sin borrador | No encontramos este video. Ábrelo de nuevo y vuelve a pedir la sugerencia. |
| `text_daily_cap` | 10 toques del mismo texto en el día del negocio | Ya usaste las 10 sugerencias de este texto hoy. Escríbelo tú o pide más mañana. |
| `text_business_daily_cap` | 30 toques del negocio en el día | Ya usaste tus 30 sugerencias de hoy. Escribe tú los textos; mañana tienes más. |
| `text_budget_cap` | El tope mensual en dólares de la marca no alcanza para la reserva | Por ahora no podemos sugerir más textos. Escríbelos tú; tu video sigue igual. |
| `suggestion_repeated` | El mismo `request_key` del mismo texto ya está | Ya estamos preparando esa sugerencia. Espera unos segundos; si no llega, pídela de nuevo. |
| `text_suggestion_failed` | El modelo se negó, listó hechos nuevos o ningún enfoque pasó las revisiones (cuenta para el tope: se pagó) | No nos salió una buena sugerencia esta vez. Pide otras o escríbelo tú. |
| `text_suggestion_unavailable` | Sin clave, error del proveedor o el medidor de dólares no dejó enviar | Ahora no podemos sugerir textos. Inténtalo en unos minutos o escríbelo tú. |

Los códigos `switched_off`, `text_nothing_to_use`, `avatar_seconds`, `product_missing`, `draft_missing` y los de `text_suggestion_unavailable` por falta de clave no escriben ni cuentan nada. Una llamada que no cobró nada (error sin respuesta) devuelve la reserva y el mismo toque puede volver a pedir; una conexión cortada puede haberse cobrado y la reserva queda (se cuenta de más, nunca de menos).

**Medición** (`qualify-measure`): `packages/api/evals/textos_clip/` (`just eval-textos-clip`), 39 casos inventados (13 por tipo, 7 de desarrollo y 6 de prueba). Umbrales: el guion cabe en el 95 % o más; el texto en pantalla nunca pasa de 120; ninguna cifra inventada; ninguna palabra prohibida; nada en inglés; el 80 % o más de los textos en pantalla con 60 caracteres o menos; ningún caso sin sugerencia por una cifra que sí está en la marca; ninguna versión de guion o descripción pierde un precio, promoción, fecha u horario del dueño, ni una de pantalla un precio o promoción (informado por tipo de texto y de dato); y 7 de 10 o más usables según el dueño, a ciegas. La corrida en vivo (unos US$0,05 a 0,10) solo con el OK escrito del dueño; el interruptor no se enciende sin esa medición.

## 6. Lo que este PR no hace

- Escenas del personaje con partes con IA siguen sin juntarse (§12.4). La regla de 3 s propios de un Clip de solo avatares (`avatar_needs_own_media`) no cambia; con partes con IA vale la del «Clip mixto».
- `character_scenes` (§12, m-25128784) todavía no está en `main`. `ai_children_of` la cuenta cuando exista; mientras tanto cuenta 0 escenas.
- `PartRecipe.has_own_video` sigue siendo «tiene bloques». Un Clip hecho solo de partes con IA lo pasa, como decidió Deivid (§13.10, respuesta 3).
