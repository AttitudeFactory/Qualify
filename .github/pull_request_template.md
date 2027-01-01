<!--
El ticket de Meegle va como m-<número> (el número de la URL del ticket):
  rama:    feat/m-24789646-dm-propuesto
  título:  feat(conversations): borradores de DM desde comentarios (m-24789646)
  aquí:    Resolves m-24789646
Abrir el PR pasa el ticket a revisión y el merge lo pasa a Done. Sin «m-» no se enlaza.
-->

## Ticket de Meegle

Resolves m-<número>

## Qué trae

<!-- Una o dos frases: qué cambia y por qué. Enlaza el issue / doc / ADR si aplica. -->

<!--
Si el PR toca Qualify/ o assets/, añade esta sección fuera del comentario (skill qualify-pr):

## Pantalla
- Vista a 360 px: sí — <estados vistos>
- Escrito por: <agente o persona>
- Componentes: <los usados>; del kit habría servido mejor: <cuál, o «ninguno»>
-->

## Verificación

- [ ] Rama, título y descripción llevan `m-<número>` del ticket de Meegle
- [ ] `just ci-lint` y las pruebas del cambio en verde en local; la suite completa, en el run de `ci` de este PR
- [ ] Si toca `migrations/postgres/`: el job `db` del CI comprueba que se puede revertir (en local, solo desde una base `*_test` desechable: skill `qualify-migration`)
- [ ] Si toca `packages/render/`: `npm run typecheck` pasa
- [ ] Docs / `CLAUDE.md` actualizados cuando cambia un comando, una tabla o una decisión

## Fuera de alcance

<!-- Lo que este PR deliberadamente NO hace, para que nadie lo busque aquí. -->
