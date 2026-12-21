# Estado: noche del 2026-12-20, sistema visual de la marca

Autorizado por el fundador (vía /loop): subir ramas, abrir PRs, crear o mover tickets. **No**
fusionar, desplegar, tocar producción ni hacer llamadas pagadas.
Plan: `docs/plan-ejecucion-sistema-visual-marca.md` (sección «Esta noche»).

## Arranque
- Entorno OK: venv principal (reflex 0.10.0), Postgres/Redis del compose arriba.
- 2 pruebas de `test_video_upload_preview.py` ya fallan en local sobre `main`.

## Historias
| Ticket | Qué | Rama | Estado |
|---|---|---|---|
| m-25371316 | Plan + corrección de la épica | `docs/m-25371316-plan-sistema-visual` | PR #972 abierto y revisado |
| m-25042544 | Esquema y validador | `feat/m-25042544-esquema-estilo` | PR #973 abierto y revisado |
| m-25042541 | Precio en la imagen | `fix/m-25042541-precio-en-imagen` | PR #979 abierto y revisado |
| m-25195038 | Logo desde la red social | `feat/m-25195038-logo-desde-perfil` | PR #976 abierto y revisado |
| m-25017301 | Destacados por API | — | resuelto (investigación) |
| m-25042547 | `brand_still` | `feat/m-25042547-brand-still` | PR #978 abierto (sin fuentes; ticket sigue abierto) |
| m-25017286 | «Usar mi foto» | `feat/m-25017286-usar-mi-foto` | PR #981 abierto y revisado |
| m-25017288 | Cambiar texto sin generar | `feat/m-25017288-cambiar-texto` | PR #983 abierto y revisado |
| m-25192165 | Tablas del estilo | `feat/m-25192165-tablas-estilo` | PR #982 abierto y revisado |

## m-25017301: resultado (2026-12-21)
La API de Instagram no permite crear destacados, agregarles historias ni poner portadas; sí publica
historias (`publishing/client.py:82`, ya en uso). Fuentes, leídas el 2026-12-21:
`developers.facebook.com/docs/instagram-platform/content-publishing/` y las referencias
`ig-user/media`, `ig-user/stories` y el changelog de `instagram-platform`. Sin prueba en vivo.
Para m-25042562: Qualify genera íconos y portadas para descargar y guía al dueño a ponerlos a mano.
Va al plan en el PR de docs.

## PRs abiertos esta noche (sin fusionar)
#972 plan y épica · #973 esquema · #976 logo · #978 `brand_still` (después de #973) · #979 precio.
Ampliado después: #981 «Usar mi foto» · #982 tablas · #983 cambiar texto. Los ocho fusionados en
orden, en local, pasan las pruebas (con y sin base de datos), las migraciones de ida y vuelta y el
render; solo fallan las 2 de video que ya fallan en `main`.

## Preguntas para el fundador (mañana)
- m-25192165 (#982): confirmar la enmienda del ADR 52 §2.4 (sin conciliador, disparador en vez de
  RESTRICT) y el texto «Escríbenos y te ayudamos a cambiarla.»
- Orden para fusionar: #972 → #979 → #981 → #973 → #982 → #978 → #983 → #976 (simulado sin
  conflictos de texto; cada fusión despliega a producción).
- m-25017288 (#983): el precio no se puede corregir desde «Cambiar textos»; ¿republicar una
  publicación editada gasta creación?
- m-25017286 (#981): confirmar que «Usar mi foto» no gasta creaciones (ADR 49 #12; el ticket pedía
  avisarte), decidir un tope diario por negocio y aceptar CASCADE en vez de RESTRICT.
- m-25042541: si no queda ninguna diapositiva por hacer, el botón sigue diciendo «Crear las que
  faltan» (falta texto); un precio que no se entiende («2x1») no se imprime y el aviso no lo dice;
  un carrusel cuyo único cuadro generado es el último sale sin precio.
- m-25042547: **las fuentes no están empaquetadas** (44 familias, 197 pesos, ~6–10 MB). Hay que
  elegir origen y autorizar la descarga: repo `google/fonts` + conversor, o paquetes
  `@fontsource/*` (dependencias nuevas). Sin eso `brand_still` no dibuja en producción.
- m-25042541 (decidido por nosotros, confirmar): si el dueño cambia «Precio» al crear, la imagen
  imprime ese precio nuevo, el mismo del texto.
- m-25042541: un carrusel solo con fotos propias o videos sale sin precio en la imagen. ¿Vale?
- m-25042544: una etiqueta con parte del nombre («Espiga Dorada» para «Panadería La Espiga
  Dorada») hoy se acepta. ¿Se rechaza también?
- **El estilo actual de Bianki no pasa el validador de contraste** (antes de m-25042546): acento
  sobre rojo 3,39 (pide 4,5), crema sobre el tono claro 3,65 (4,5), titular de acento 2,67 (3).
  Opciones: eximir los estilos portados, cambiar sus colores o contar menos pares. Hoy: regla
  estricta.
- m-25195038: el ticket dice que una foto que no es logo «se puede usar para colores si el dueño
  acepta»; contradice tu decisión de no sacar colores de ella. Se construye según tu decisión;
  falta borrar esa frase del ticket.
- m-25195038: ¿un chequeo automático de «parece un logo»? (pediría medirlo con 20 perfiles). Se
  construye sin él: decide el «Sí, es mi logo» del dueño.
- m-25195038: cambia lo que hoy hace la app (hoy da la foto por aceptada). Mirarlo al aprobar.
- ¿El Bianki portado es «publicable»?
- ¿Logo, fotos, fuentes y `system.json` de Bianki pueden entrar al repo público? (recomendación: no)
