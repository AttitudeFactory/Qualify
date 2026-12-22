# Estado: sistema visual de la marca hasta encenderlo (desde 2026-12-22)

Autorizado por el fundador (vía /loop, 2026-12-22): ramas, PRs, tickets, **fusionar sin preguntar uno
por uno** (cada fusión despliega), mediciones pagadas, cargar el estilo de Bianki en producción y
encender `QUALIFY_BRAND_STYLE` (la única variable del servidor que se puede tocar).
**Prohibido:** rollback u otro cambio en el servidor, escribir o borrar en R2 desde el Mac fuera de la
carga de Bianki, publicar o aprobar piezas, `--admin`.

Fusionar: `just merge`, CI verde, revisión de código y de UX corregidas, probado en local si lo ve el
cliente, ticket al día antes y en Done después, disco revisado, despliegue terminado bien antes de la
siguiente. Si uno falla: parar y avisar.

Cargar Bianki solo si el lado a lado no muestra diferencias visibles aparte del precio.
Encender solo con m-25192166, m-25042557, m-25195547 y m-25042560 en producción y el recorrido
completo probado en local a ancho de teléfono.

## Gasto en modelos (tope US$15 en total, con la primera ronda del encendido)
| Fecha | Qué | US$ | Acumulado |
|---|---|---|---|

## Historias
| Paso | Ticket | Quién (modelo) | Estado |
|---|---|---|---|
| 1 | Probar en local #979 #981 #983 #976 | general-purpose (sonnet) | en curso |
| 2 | m-25042546 comando de carga y excepción de contraste | programador (sonnet) | en curso |
| 2 | m-25042547 (c) comparación de Bianki y memoria | creative-engineer (opus) | en curso |
| 2 | m-25042545 volver a un estilo anterior | ux-designer (opus) → programador | UX lista (`eval-out/specs/`, local); espera cupo de constructor y el interruptor de m-25042551 |
| 2 | Cargar Bianki | hilo principal | espera la comparación |
| 3 | m-25042551, m-25192168, m-25042550, m-25042555, m-25195545 | ver plan | pendiente |
| 4 | m-25192166, m-25042552, m-25017300 | ver plan | pendiente |
| 5 | m-25042557, m-25042561, m-25195547, m-25042560 | ver plan | pendiente |
| 6 | Encender | hilo principal | pendiente |

## Preguntas para el fundador
- m-25042545: al volver a otro estilo, ¿lo ya aprobado y programado conserva el estilo con que se hizo? (ADR 52, pregunta 6). Recomendación: sí; se construye así y el aviso lo dice.
