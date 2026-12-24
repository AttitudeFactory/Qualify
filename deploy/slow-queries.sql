-- m-25398457: the 20 queries that took most time, from pg_stat_statements. Reads only; run
-- with `just deploy-slow-queries <target>` (docs/despliegue-hetzner.md §7.8).
\set ON_ERROR_STOP on
BEGIN TRANSACTION READ ONLY;

SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'pg_stat_statements')
       AND current_setting('shared_preload_libraries') LIKE '%pg_stat_statements%' AS ready
\gset

\if :ready
\echo 'Las 20 consultas que más tiempo sumaron desde la fecha de abajo (hora UTC). Tiempos en ms.'
\echo 'Cómo leerlo: docs/despliegue-hetzner.md §7.8.'
SELECT to_char(stats_reset AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI') AS desde_utc
  FROM pg_stat_statements_info;

SELECT calls AS llamadas,
       round(total_exec_time::numeric, 1) AS total_ms,
       round(mean_exec_time::numeric, 1) AS media_ms,
       round(max_exec_time::numeric, 1) AS max_ms,
       rows AS filas,
       round((100 * total_exec_time / NULLIF(sum(total_exec_time) OVER (), 0))::numeric, 1)
           AS pct_del_total,
       left(regexp_replace(query, '\s+', ' ', 'g'), 200) AS consulta
  FROM pg_stat_statements
 WHERE dbid = (SELECT oid FROM pg_database WHERE datname = current_database())
 ORDER BY total_exec_time DESC
 LIMIT 20;
\else
\echo 'Las estadísticas de consultas todavía no están activas en esta base de datos.'
\echo 'Falta activarlas: docs/despliegue-hetzner.md §7.8, «Ventana para activar».'
\endif

ROLLBACK;
