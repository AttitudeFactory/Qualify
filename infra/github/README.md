# Reglas de `main` en GitHub

**Objetivo (fundador, 2026-10-05):** nadie mergea a `main` con el CI en rojo; solo un
administrador del repo puede saltarse la regla, y a propósito.

**Estado:** la regla está **activa** (`enforcement: active`, verificado 2026-12-20 contra la API):
el repo es público, y por eso GitHub permite los rulesets en el plan Free. Si el repo volviera a
ser privado en ese plan, GitHub devolvería `403 Upgrade to GitHub Pro or make this repository
public` y la regla dejaría de aplicarse.

## La regla

`ruleset-main.json` es la regla aplicada: exige PR y exige en verde el job `test` de
`.github/workflows/ci.yml`, el último del workflow: solo queda verde si pasaron los demás (lint,
tests offline en 8 partes; migraciones y tests con base de datos en 3 partes). Corre solo en PRs, y solo los PRs que no son borrador publican el nombre `test` (`test (draft)` y `test (manual)` no cuentan). Los checks de
`images.yml` (`docker-deploy`) y `render.yml` (`node-render`, `docker-render`, `brand-still-layout`) **no** van en la
regla: esos workflows tienen filtro por rutas, y un check requerido que nunca se reporta deja el PR
bloqueado para siempre. `just merge` los exige solo cuando se reportaron. `cache-prune.yml` (borra de la caché de Actions las bases de datos antiguas de CodeQL) corre en `main`, no en PRs, y tampoco va en la regla. También prohíbe borrar o
reescribir `main`, y da bypass **solo** al rol *Admin* del repositorio (`actor_id: 5`,
`RepositoryRole`). Aplicarla es un comando:

```bash
just protect-main
```

(`gh api -X POST repos/AttitudeFactory/Qualify/rulesets --input infra/github/ruleset-main.json`.)
Actualizarla después: `gh api -X PUT repos/AttitudeFactory/Qualify/rulesets/<id> --input ...`.

Si el repo se vuelve privado, hará falta el plan Team. Costo: USD 4 por usuario al mes (la org tiene 7 asientos ocupados; bajar
asientos baja el costo). Decisión D3 de `docs/plan-cicd-staging.md`.

## Además: la puerta es `just merge`

La regla bloquea el botón «Merge» sin `test` en verde, pero no cubre `docker-deploy`,
`node-render`, `docker-render`, `brand-still-layout` ni la guarda de migraciones. El acuerdo del equipo es **mergear solo
con `just merge <pr>`**, que se niega si falta algún check requerido o alguno falló; un
administrador puede forzarlo a propósito con `just merge <pr> --admin`, que deja constancia
en el comentario del PR. Los agentes de Claude Code mergean por la misma receta.

También se niega si un PR que cambia una pantalla (`Qualify/`, `assets/`) no trae la sección
«## Pantalla» en su descripción (`dev/screen_pr.py`, m-25456134; formato en la skill `qualify-pr`);
con `--admin` avisa, sigue y lo anota en el comentario del PR.

Antes del merge, `just merge` corre además `just migration-guard <pr>` (m-24971869), que
`--admin` **no** salta: si el PR agrega una migración cuyo número ya existe en `main`, o cuya
primera `down_revision` no es la cabeza de `main` (main avanzó desde que corrió el CI), o si
edita o borra una migración que ya está en `main`, se niega — hay que mergear main en la rama
y renumerar, o escribir una migración nueva. Un PR sin migraciones no cambia.
Después corre `just architecture-guard <pr>` (m-25397998): como el CI no corre sobre `main`, ejecuta
las pruebas de ciclos de importación, de pantallas sin base y de topes de deuda de las pantallas sobre el PR combinado con el `main`
de ese momento, solo si el PR cambia algún `.py`. Si fallan, o si no puede correr (sin red,
conflicto, git anterior a 2.38), se niega; con `--admin` avisa, sigue adelante y lo anota en el comentario del PR.
No corre el código de un PR que venga de un fork: alguien del equipo lo revisa y lo sube a una
rama del repositorio.

`just merge <pr> --check-only` corre toda la puerta sin mergear.
